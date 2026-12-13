"""What counts as a harmful file or link. Nothing here downloads anything."""
import pytest

from bot.services import threats
from bot.services.threats import (
    APK,
    APP_LINK,
    DISGUISED,
    HIDDEN_LINK,
    IP_LINK,
    LOOKALIKE,
    PROGRAM,
    VOTE_SCAM,
    WEBPAGE,
    Threat,
    check_file,
    check_link,
    scan,
)
from tests.conftest import make_message

RLO = "\u202e"


def url_entities(text):
    """The url entities Telegram adds for every link in a text (offsets in UTF-16 units)."""
    out = []
    for match in threats.URL_IN_TEXT.finditer(text):
        offset = len(text[: match.start()].encode("utf-16-le")) // 2
        out.append({"type": "url", "offset": offset, "length": len(match.group().encode("utf-16-le")) // 2})
    return out


def text_message(text, **fields):
    return make_message(1, text=text, entities=url_entities(text), **fields)


def document(name, mime=None, **fields):
    doc = {"file_id": "f", "file_unique_id": "u", "file_name": name}
    if mime:
        doc["mime_type"] = mime
    return make_message(1, document=doc, **fields)


# ---- files ------------------------------------------------------------------------------


@pytest.mark.parametrize("name, mime, kind", [
    ("Rasmlar.apk", "application/vnd.android.package-archive", APK),
    ("Bu sizning rasmingizmi.APK", None, APK),
    ("Toyga taklifnoma.xapk", None, APK),
    ("ilova", "application/vnd.android.package-archive", APK),
    ("photo.jpg.apk", None, DISGUISED),
    ("hisobot.pdf      .exe", None, DISGUISED),
    (f"rasm{RLO}gpj.apk", None, DISGUISED),  # shown by Telegram as "rasmkpa.jpg"
    (f"invoice{RLO}fdp.exe", None, DISGUISED),
    ("photo.jpg", "application/x-msdownload", DISGUISED),
    ("setup.exe", None, PROGRAM),
    ("scan.bat", None, PROGRAM),
    ("hujjat.docm", None, PROGRAM),
    ("Telegram login.html", "text/html", WEBPAGE),
    ("sahifa.svg", None, WEBPAGE),
])
def test_harmful_files(name, mime, kind):
    threat = check_file(name, mime or "")
    assert threat is not None and threat.kind == kind
    assert RLO not in threat.detail  # the owner sees the real name, with the real extension


@pytest.mark.parametrize("name, mime", [
    ("rasm.jpg", "image/jpeg"), ("hisobot.pdf", "application/pdf"), ("arxiv.zip", "application/zip"),
    ("qo'shiq.mp3", "audio/mpeg"), ("v1.2.txt", "text/plain"), ("", ""), ("تقرير\u200f.pdf", ""),
])
def test_ordinary_files(name, mime):
    assert check_file(name, mime) is None


def test_file_name_is_shown_in_true_order():
    assert check_file(f"rasm{RLO}gpj.apk").detail == "rasmgpj.apk"
    assert len(check_file("a" * 300 + ".apk").detail) == threats.DETAIL_LIMIT


def test_files_are_withheld_links_are_not():
    assert threats.withholds_file(APK) and threats.withholds_file(WEBPAGE)
    assert not threats.withholds_file(LOOKALIKE) and not threats.withholds_file(None)
    assert Threat(APK, "x").withheld and not Threat(VOTE_SCAM, "x").withheld


def test_scan_finds_files_in_documents_videos_and_captions():
    assert scan(document("rasmlar.apk")).kind == APK
    video = {"file_id": "v", "file_unique_id": "v", "width": 1, "height": 1, "duration": 1,
             "file_name": "video.mp4.exe"}
    assert scan(make_message(1, video=video)).kind == DISGUISED
    assert scan(document("hisobot.pdf", "application/pdf")) is None
    assert scan(make_message(1, text="salom, qalaysan?")) is None


# ---- links ------------------------------------------------------------------------------


@pytest.mark.parametrize("url", [
    "https://web-telegram.ru/login", "http://telegrarn.com", "https://teIegram.org.uz", "https://telegran.net",
    "https://t.me.verify-account.com/x", "https://tme.su/durov", "https://xn--telegrm-7fg.org",  # Cyrillic а
    "https://telegram-premium.uz", "https://telegram.org@evil.com/login", "https://t.me@evil.com",
    "https://telegra.ph.com/a", "https://te1egram.site", "https://xn--telegrm-6fg.org",
])
def test_lookalike_sites(url):
    threat = check_link(url)
    assert threat is not None and threat.kind == LOOKALIKE, url


@pytest.mark.parametrize("url", [
    "https://t.me/durov", "https://telegram.org/faq", "https://web.telegram.org/k/", "https://telegra.ph/abc",
    "https://fragment.com/username/x", "https://kun.uz/news/1", "https://www.google.com/search?q=telegram",
    "https://telemetr.io/uz", "https://tgstat.ru", "https://www.telegraph.co.uk/news", "https://openbudget.uz",
    "https://example.com/index.html", "tg://resolve?domain=durov", "mailto:a@b.uz", "tel:+998901234567",
    "javascript:alert(1)", "https://evil.com@t.me/x", "kun.uz/news", "localhost:8080",
    "https://telegram.org/dl/android/apk",
])
def test_ordinary_links(url):
    assert check_link(url) is None, url


def test_lookalike_letters_are_shown_as_they_really_are():
    assert check_link("https://telegr\u0430m.org/login") == Threat(LOOKALIKE, "xn--telegrm-7fg.org")  # Cyrillic а
    assert check_link("https://xn--telegrm-7fg.org") == Threat(LOOKALIKE, "xn--telegrm-7fg.org")


def test_links_that_download_apps():
    assert check_link("https://files.example.com/Rasmlar.apk") == Threat(APP_LINK, "files.example.com/Rasmlar.apk")
    assert check_link("https://x.uz/dl/2026/to%27y.exe?id=1") == Threat(APP_LINK, "x.uz/…/to'y.exe")
    assert check_link("https://web.archive.org/web/2020/https://example.com") is None
    assert check_link("https://cdn.example.com/react.js") is None


def test_hidden_and_ip_links():
    assert check_link("https://evil.com/x", shown="https://kun.uz/news") == Threat(HIDDEN_LINK, "evil.com")
    assert check_link("https://evil.com/x", shown="t.me/durov") == Threat(HIDDEN_LINK, "evil.com")
    assert check_link("https://www.kun.uz/news/1", shown="kun.uz/news") is None
    assert check_link("https://kun.uz/news/1", shown="Batafsil o'qish") is None
    assert check_link("http://185.12.4.9/login") == Threat(IP_LINK, "185.12.4.9")


def test_hidden_link_in_text_link_entity():
    text = "Rasmlarni ko'ring: t.me/durov"
    shown_at = text.index("t.me")
    message = make_message(1, text=text, entities=[
        {"type": "text_link", "offset": shown_at, "length": len("t.me/durov"), "url": "https://evil.example/r"},
    ])
    assert scan(message) == Threat(HIDDEN_LINK, "evil.example")


@pytest.mark.parametrize("text", [
    "Iltimos, ovoz bering! https://eng-yaxshi-ona.site/vote",
    "Jiyanim tanlovda qatnashyapti, ovozingizni bering https://konkurs2026.uz/v/12",
    "Овоз беринглар илтимос https://konkurs.site",
    "Проголосуйте за мою племянницу https://golos-konkurs.ru/1",
    "Ovoz berib yuboring, iltimos: https://bit.ly/3xyz",
])
def test_vote_requests_with_outside_links(text):
    assert scan(text_message(text)).kind == VOTE_SCAM


@pytest.mark.parametrize("text", [
    "Ochiq budjetda maktabimizga ovoz bering: https://openbudget.uz/boards/initiatives/initiative/52/abc",
    "Ovoz bering: https://t.me/ochiqbudjetbot?start=052",
    "Saylovda ovoz berish tartibi: https://kun.uz/news/2026/01/01/saylov",
    "Ovozli xabar yubordim, eshitib ko'r https://drive.google.com/file/d/1",
    "Голосовое сообщение тут https://example.com/a",
])
def test_ordinary_messages_about_voting(text):
    assert scan(text_message(text)) is None


def test_vote_button_from_an_inline_bot():
    markup = {"inline_keyboard": [[{"text": "Ovoz bering", "url": "https://vote-ona.site/1"}]]}
    message = make_message(1, text="Eng yaxshi ona tanlovi", reply_markup=markup)
    assert scan(message) == Threat(VOTE_SCAM, "vote-ona.site")


def test_most_serious_threat_wins():
    text = "ovoz bering https://telegram-vote.site va http://10.0.0.1"
    assert scan(text_message(text)).kind == LOOKALIKE
    caption = "Rasmlar shu yerda: https://telegram-vote.site"
    assert scan(document("Rasmlar.apk", caption=caption, caption_entities=url_entities(caption))).kind == APK


def test_link_without_entities_is_still_checked():
    assert scan(make_message(1, text="Mana: https://web-telegram.ru/login")).kind == LOOKALIKE


def test_program_names_are_never_links():
    assert threats.APPS <= threats.RUNNABLE
    assert PROGRAM in threats.WITHHELD and APP_LINK not in threats.WITHHELD
