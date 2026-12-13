"""Checking files and links (ClamAV is faked here; see test_real_clamav for the real one)."""
import io
import os
import zipfile
from datetime import timedelta

import pytest
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import GetFile
from sqlalchemy import select, update

from bot.db import repo
from bot.db.models import FileCheck, utcnow
from bot.services import threats
from bot.services.antivirus import Clamd, ClamdError
from bot.services.inspector import Inspector, has_file_or_link
from tests.conftest import make_message

METHOD = GetFile(file_id="x")


def document(file_id, name, size=1000, unique=None, **fields):
    doc = {"file_id": file_id, "file_unique_id": unique or f"u-{file_id}", "file_name": name, "file_size": size}
    return make_message(fields.pop("message_id", 1), document=doc, **fields)


def zip_bytes(*names, marker=b"data"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as packed:
        for name in names:
            packed.writestr(name, marker)
    return buffer.getvalue()


def link_message(url, text=None):
    text = text or f"qarang {url}"
    return make_message(1, text=text, entities=[{"type": "url", "offset": text.index(url), "length": len(url)}])


async def verdicts(sessionmaker):
    async with sessionmaker() as s:
        return {c.file_unique_id: (c.kind, c.note) for c in (await s.execute(select(FileCheck))).scalars()}


# ---- documents -----------------------------------------------------------------------------


async def test_clean_document_is_scanned_once_then_remembered(inspector, bot, sessionmaker, clamd_server):
    bot.files["doc"] = b"%PDF-1.7 an ordinary report"
    verdict = await inspector.inspect(document("doc", "hisobot.pdf"))
    assert verdict.threat is None and verdict.scanned and verdict.file_name == "hisobot.pdf"
    assert clamd_server.scanned == [b"%PDF-1.7 an ordinary report"]
    assert await verdicts(sessionmaker) == {"u-doc": (None, None)}
    # The same file forwarded again (another file_id, same content id) is not downloaded again.
    again = await inspector.inspect(document("doc-2", "boshqa.pdf", unique="u-doc"))
    assert again.scanned and again.threat is None
    assert bot.downloads == ["doc"]


async def test_clean_verdicts_expire_after_a_day(inspector, bot, sessionmaker):
    await inspector.inspect(document("doc", "a.pdf"))
    async with sessionmaker() as s:
        await s.execute(update(FileCheck).values(checked_at=utcnow() - timedelta(days=2)))
        await s.commit()
    await inspector.inspect(document("doc", "a.pdf"))
    assert bot.downloads == ["doc", "doc"]


async def test_virus_is_found_and_remembered_without_the_file_name(inspector, bot, sessionmaker):
    bot.files["bad"] = b"...VIRUS..."
    verdict = await inspector.inspect(document("bad", "hisob.pdf"))
    assert verdict.threat == threats.Threat("virus", "hisob.pdf (Test.Virus)")
    assert await verdicts(sessionmaker) == {"u-bad": ("virus", "Test.Virus.UNOFFICIAL")}
    # Someone else gets the same file under another name: their name is shown, nobody else's.
    again = await inspector.inspect(document("bad-2", "rasm.pdf", unique="u-bad"))
    assert again.threat == threats.Threat("virus", "rasm.pdf (Test.Virus)")
    assert bot.downloads == ["bad"]


async def test_harmful_names_are_not_downloaded(inspector, bot):
    verdict = await inspector.inspect(document("apk", "Rasmlar.apk"))
    assert verdict.threat.kind == "apk" and not verdict.scanned
    assert bot.downloads == []


async def test_big_files_are_checked_by_name_only(inspector, bot):
    verdict = await inspector.inspect(document("big", "kino.zip", size=50 * 1024 * 1024))
    assert verdict.too_big and verdict.threat is None and bot.downloads == []


async def test_telegram_refusing_a_file(inspector, bot):
    bot.fail["huge"] = TelegramBadRequest(method=METHOD, message="Bad Request: file is too big")
    bot.fail["gone"] = TelegramBadRequest(method=METHOD, message="Bad Request: wrong file_id")
    assert (await inspector.inspect(document("huge", "a.pdf", size=None))).too_big
    gone = await inspector.inspect(document("gone", "b.pdf"))
    assert gone.failed and not gone.too_big


async def test_app_packed_in_a_zip(inspector, bot, sessionmaker, clamd_server):
    bot.files["zip"] = zip_bytes("rasmlar/rasm.apk", "readme.txt")
    verdict = await inspector.inspect(document("zip", "Rasmlar.zip"))
    assert verdict.threat == threats.Threat("apk", "Rasmlar.zip → rasm.apk")
    assert clamd_server.scanned == []  # the list of names was enough
    assert await verdicts(sessionmaker) == {"u-zip": ("apk", "rasm.apk")}


async def test_password_protected_archive_is_suspicious(inspector, bot):
    bot.files["locked"] = zip_bytes("hujjat.docx", marker=b"LOCKED")
    verdict = await inspector.inspect(document("locked", "hujjatlar.zip"))
    assert verdict.threat == threats.Threat("locked", "hujjatlar.zip")


async def test_virus_beats_a_suspicious_link_in_the_caption(inspector, bot):
    bot.files["bad"] = b"VIRUS"
    caption = "mana http://1.2.3.4/x"
    message = document("bad", "a.pdf", caption=caption,
                       caption_entities=[{"type": "url", "offset": 5, "length": len("http://1.2.3.4/x")}])
    verdict = await inspector.inspect(message)
    assert verdict.threat.kind == "virus" and verdict.sites == ("1.2.3.4",)


async def test_antivirus_down_tries_again_then_gives_up(bot, sessionmaker):
    inspector = Inspector(bot, sessionmaker, Clamd("127.0.0.1", 9, timeout=1), download=bot.fetch,
                          quick=(0,), patient=(0, 0, 0))
    quick = await inspector.inspect(document("doc", "a.pdf"))
    assert quick.failed and quick.threat is None and bot.downloads == ["doc", "doc"]
    await inspector.inspect(document("doc", "a.pdf"), patient=True)
    assert len(bot.downloads) == 2 + 4
    assert await verdicts(sessionmaker) == {}  # nothing remembered about an unchecked file


async def test_antivirus_turned_off(rules_only, bot):
    verdict = await rules_only.inspect(document("doc", "a.pdf"))
    assert verdict.failed and not verdict.scanned and bot.downloads == []
    assert (await rules_only.inspect(document("apk", "a.apk"))).threat.kind == "apk"


async def test_old_verdicts_are_forgotten(inspector, bot, sessionmaker):
    bot.files["bad"] = b"VIRUS"
    await inspector.inspect(document("ok", "a.pdf"))
    await inspector.inspect(document("bad", "b.pdf"))
    now = utcnow()
    async with sessionmaker() as s:
        await s.execute(update(FileCheck).values(checked_at=now - timedelta(days=3)))
        assert await repo.purge_file_checks(s, now - timedelta(days=1), now - timedelta(days=30)) == 1
        await s.commit()
    assert set(await verdicts(sessionmaker)) == {"u-bad"}


# ---- links and other messages ---------------------------------------------------------------


async def test_links(inspector):
    clean = await inspector.inspect(link_message("https://kun.uz/news/1"))
    assert clean.threat is None and clean.sites == ("kun.uz",) and clean.file_name is None
    fake = await inspector.inspect(link_message("https://telegrarn-login.com/a"))
    assert fake.threat.kind == "lookalike"


def test_what_is_worth_checking():
    assert has_file_or_link(link_message("https://kun.uz"))
    assert has_file_or_link(document("d", "a.pdf"))
    assert not has_file_or_link(make_message(1, text="salom"))
    photo = [{"file_id": "p", "file_unique_id": "p", "width": 10, "height": 10}]
    assert not has_file_or_link(make_message(1, photo=photo))


# ---- the clamd client ------------------------------------------------------------------------


async def test_clamd_client(clamd_server):
    clamd = Clamd("127.0.0.1", clamd_server.port, timeout=5)
    assert await clamd.ping()
    assert await clamd.scan(b"hello") is None
    assert await clamd.scan(b"x" * 200_000 + b"VIRUS") == "Test.Virus.UNOFFICIAL"
    assert clamd_server.scanned[-1] == b"x" * 200_000 + b"VIRUS"  # streamed in chunks, arrives whole
    down = Clamd("127.0.0.1", 9, timeout=1)
    assert not await down.ping()
    with pytest.raises(ClamdError):
        await down.scan(b"x")


@pytest.mark.skipif(not os.environ.get("CLAMD_TEST_ADDRESS"), reason="set CLAMD_TEST_ADDRESS=host:port of a real clamd")
async def test_real_clamav():
    """Against a real clamd (deploy/clamd.conf settings) whose database has the signature
    Nazoratchi.Test.Virus:0:*:<hex of NAZORATCHI-TEST-VIRUS-7f3a>."""
    host, port = os.environ["CLAMD_TEST_ADDRESS"].split(":")
    clamd = Clamd(host, int(port), timeout=30)
    assert await clamd.ping()
    assert await clamd.scan(b"an ordinary file") is None
    assert await clamd.scan(b"..NAZORATCHI-TEST-VIRUS-7f3a..") == "Nazoratchi.Test.Virus.UNOFFICIAL"
    locked = os.environ.get("CLAMD_TEST_LOCKED_ZIP")  # a zip made with: zip -P secret locked.zip file.txt
    if locked:
        found = await clamd.scan(open(locked, "rb").read())
        assert found.startswith("Heuristics.Encrypted.")
    with pytest.raises(ClamdError):
        await clamd.scan(b"A" * (26 * 1024 * 1024))  # over StreamMaxLength
