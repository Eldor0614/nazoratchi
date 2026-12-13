"""The connect guide mini app: the button, the page, its videos and what it reports back."""
import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

from aiohttp.test_utils import TestClient, TestServer

from bot import guide, web
from bot.db import repo
from bot.texts import t
from tests.conftest import OWNER_ID
from bot import keyboards
from tests.test_dispatch import DP, button_press, buttons, choose_lang, disconnect, set_platform, setup

DOMAIN = dict(public_domain="bot.example.com")
TOKEN = "42:TEST"  # the test bot's token (tests/test_dispatch.setup)


def signed_init_data(user_id=OWNER_ID, auth_date=None, token=TOKEN):
    """initData as Telegram signs it for a mini app."""
    fields = {"auth_date": str(int(auth_date or time.time())), "query_id": "AAH",
              "user": json.dumps({"id": user_id, "first_name": "Aziz", "language_code": "ru"})}
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


async def test_connect_panel_opens_the_mini_app_when_there_is_a_domain(sessionmaker):
    session, tg, kw = setup(sessionmaker, **DOMAIN)
    await choose_lang(sessionmaker, "ru")
    await disconnect(sessionmaker)
    await DP.feed_update(tg, button_press(1, keyboards.AUTO_ON), **kw)
    [shown] = session.sends_to(OWNER_ID)
    assert t("ru", "NEXT_CONNECT_APP") in shown.text
    first = buttons(shown.reply_markup)[0]
    assert first.text == t("ru", "BTN_HOW_TO")
    assert first.web_app.url == "https://bot.example.com/app/connect?lang=ru"
    assert not any((b.callback_data or "").startswith("dev:") for b in buttons(shown.reply_markup))
    # once the device is known, the steps come with the mini app button on top
    await set_platform(sessionmaker, "ios")
    await DP.feed_update(tg, button_press(2, keyboards.AUTO_ON), **kw)
    steps = session.sends_to(OWNER_ID)[-1]
    assert "(🍏 iPhone)" in steps.text and buttons(steps.reply_markup)[0].web_app is not None


async def client_for(tg, sessionmaker, settings):
    client = TestClient(TestServer(web.make_app(tg, sessionmaker, settings)))
    await client.start_server()
    return client


async def test_page_media_and_report(sessionmaker, monkeypatch, tmp_path):
    session, tg, kw = setup(sessionmaker, **DOMAIN)
    monkeypatch.setattr(guide, "ASSETS", tmp_path)
    (tmp_path / "connect_android_ru.mp4").write_bytes(b"0123456789")
    (tmp_path / "secret.txt").write_text("no")
    await choose_lang(sessionmaker, "ru")
    client = await client_for(tg, sessionmaker, kw["settings"])
    try:
        page = await (await client.get("/app/connect?lang=ru")).text()
        assert '/*CONFIG*/{"lang": "ru", "bot": "nazoratchi_bot", "videos": {"android": ' \
               '"/app/media/connect_android_ru.mp4"}, "api": "/app/api/device"};' in page
        assert "telegram-web-app.js" in page
        media = await client.get("/app/media/connect_android_ru.mp4", headers={"Range": "bytes=2-4"})
        assert media.status == 206 and await media.read() == b"234"
        assert (await client.get("/app/media/secret.txt")).status == 404
        assert (await client.get("/app/media/connect_ios_ru.mp4")).status == 404
        (tmp_path / "connect_ios.mp4").write_bytes(b"both")  # one video for both languages
        assert '"ios": "/app/media/connect_ios.mp4"' in await (await client.get("/app/connect?lang=uz")).text()
        assert await (await client.get("/app/media/connect_ios.mp4")).read() == b"both"

        body = {"init_data": signed_init_data(), "platform": "android", "version": "9.1", "device": "android"}
        assert (await client.post("/app/api/device", json=body)).status == 200
        async with sessionmaker() as s:
            user = await repo.get_user(s, OWNER_ID)
        assert (user.platform, user.tg_platform, user.tg_version) == ("android", "android", "9.1")

        mac = {**body, "platform": "macos", "device": "macos"}
        assert (await client.post("/app/api/device", json=mac)).status == 200
        async with sessionmaker() as s:
            assert (await repo.get_user(s, OWNER_ID)).platform == "desktop"

        forged = {**body, "init_data": signed_init_data(token="1:OTHER"), "device": "ios"}
        stale = {**body, "init_data": signed_init_data(auth_date=time.time() - 3 * 86400), "device": "ios"}
        for bad in (forged, stale, {"device": "ios"}):
            assert (await client.post("/app/api/device", json=bad)).status == 403
        assert (await client.post("/app/api/device", data="not json")).status == 403
        async with sessionmaker() as s:
            assert (await repo.get_user(s, OWNER_ID)).platform == "desktop"
    finally:
        await client.close()


def test_page_config_is_safe_inside_the_script():
    html = guide.page_html("uz", "evil</script><script>alert(1)")
    assert "</script><script>alert(1)" not in html
    assert guide.page_html("en", "x").count('"lang": "uz"') == 1  # unknown language falls back to Uzbek
