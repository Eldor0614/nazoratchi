"""The promo video, the plans, Payme and Click payments, and protection only for paying users."""
import asyncio
import base64
import hashlib
import struct
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from aiohttp.test_utils import TestClient, TestServer

from bot import texts, web
from bot.db import repo
from bot.db.models import (
    ORDER_CANCELLED,
    ORDER_PAID,
    ORDER_PENDING,
    ORDER_REFUNDED,
    MediaCache,
    Order,
    utcnow,
)
from bot.services import billing, click, payme, promo, subscriptions
from bot.texts import t
from tests.conftest import CONN_ID, CONTACT_ID, OWNER_ID
from tests.test_dispatch import (
    DP,
    button_press,
    buttons,
    card,
    choose_lang,
    setup,
    start_command,
)
from bot import keyboards

PAY = dict(payme_merchant_id="cashbox-1", payme_key="payme-secret", click_service_id="111",
           click_merchant_id="222", click_secret_key="click-secret")
AUTH = "Basic " + base64.b64encode(b"Paycom:payme-secret").decode()


@pytest.fixture(autouse=True)
def no_timers_left():
    yield
    for user_id in list(promo._timers):
        promo.cancel(user_id)


async def order_for(sessionmaker, kw, plan="m3"):
    async with sessionmaker() as s:
        order = await billing.new_order(s, OWNER_ID, plan, kw["settings"])
        await s.commit()
    return order


async def get_order(sessionmaker, order_id):
    async with sessionmaker() as s:
        return await s.get(Order, order_id)


async def owner(sessionmaker):
    async with sessionmaker() as s:
        return await repo.get_user(s, OWNER_ID)


# ---- the video ---------------------------------------------------------------------------------


def fake_mp4(seconds: int) -> bytes:
    """Just enough of an MP4 for its length to be read (an "mvhd" box, version 0, 1000 units a second)."""
    box = b"mvhd" + bytes(4) + struct.pack(">IIII", 0, 0, 1000, seconds * 1000) + bytes(80)
    return struct.pack(">I", len(box) + 4) + box


@pytest.fixture
def videos(monkeypatch, tmp_path):
    def put(lang="uz", seconds=56):
        (tmp_path / f"promo_{lang}.mp4").write_bytes(fake_mp4(seconds))
        (tmp_path / f"promo_{lang}_cover.jpg").write_bytes(b"jpg")
        return tmp_path / f"promo_{lang}.mp4"
    monkeypatch.setattr(promo, "ASSETS", tmp_path)
    return put


def test_video_length_is_read_from_the_file(tmp_path):
    (tmp_path / "a.mp4").write_bytes(b"ftyp...." + fake_mp4(61))
    assert promo.mp4_seconds(tmp_path / "a.mp4") == 61
    (tmp_path / "b.mp4").write_bytes(b"not a video")
    assert promo.mp4_seconds(tmp_path / "b.mp4") == 0


async def test_video_is_uploaded_once_then_sent_by_file_id(sessionmaker, videos):
    session, tg, kw = setup(sessionmaker)
    path = videos("uz", 56)
    assert await promo.send_video(tg, sessionmaker, OWNER_ID, "uz") == 56
    async with sessionmaker() as s:
        cached = await s.get(MediaCache, f"promo_uz_{path.stat().st_size}")
    assert (cached.file_id, cached.cover_file_id) == ("video-" + t("uz", "PROMO_CAPTION")[:6], "cover-1")
    assert await promo.send_video(tg, sessionmaker, OWNER_ID, "uz") == 56
    first, second = session.of("SendVideo")
    assert first.video.path.name == "promo_uz.mp4" and first.cover.path.name == "promo_uz_cover.jpg"
    assert second.video == cached.file_id and second.cover == "cover-1"
    assert (second.width, second.height, second.duration) == (1080, 1920, 56)
    # A new video (another size) is uploaded again.
    path.write_bytes(fake_mp4(40) + b"new")
    await promo.send_video(tg, sessionmaker, OWNER_ID, "uz")
    assert session.of("SendVideo")[-1].video.path.name == "promo_uz.mp4"


async def test_welcome_follows_by_itself_when_the_video_ends(sessionmaker, videos, monkeypatch):
    session, tg, kw = setup(sessionmaker)
    videos("uz", 0)
    monkeypatch.setattr(promo, "AFTER_VIDEO", 0.01)
    await DP.feed_update(tg, start_command(1), **kw)
    await DP.feed_update(tg, button_press(2, "lang:uz"), **kw)
    [video] = session.of("SendVideo")
    assert video.caption == t("uz", "PROMO_CAPTION") and video.supports_streaming
    assert [b.callback_data for b in buttons(video.reply_markup)] == [promo.CONTINUE]
    await asyncio.sleep(0.2)
    assert session.texts_to(OWNER_ID)[-2:] == [t("uz", "PRIVACY"), t("uz", "ASK_AGE")]
    # Pressing "Continue" afterwards does not repeat the video or the welcome.
    await DP.feed_update(tg, button_press(3, promo.CONTINUE), **kw)
    assert len(session.of("SendVideo")) == 1 and session.texts_to(OWNER_ID).count(t("uz", "PRIVACY")) == 1


async def test_continue_or_text_during_the_video_brings_the_welcome_once(sessionmaker, videos, monkeypatch):
    session, tg, kw = setup(sessionmaker)
    videos("ru", 0)
    monkeypatch.setattr(promo, "AFTER_VIDEO", 0.2)
    await DP.feed_update(tg, start_command(1), **kw)
    await DP.feed_update(tg, button_press(2, "lang:ru"), **kw)
    await DP.feed_update(tg, start_command(3), **kw)  # impatient: /start again while the video plays
    assert session.texts_to(OWNER_ID)[-2:] == [t("ru", "PRIVACY"), t("ru", "ASK_AGE")]
    await asyncio.sleep(0.4)  # would the timer still send it? no: the welcome was already shown
    assert session.texts_to(OWNER_ID).count(t("ru", "PRIVACY")) == 1


# ---- the plans and orders --------------------------------------------------------------------


def test_plans_text_numbers():
    from bot.config import Settings

    settings = Settings(bot_token="x", database_url="x")
    text = billing.plans_text("uz", settings)
    assert "11 990 so'm" in text and "20 990 so'm" in text
    assert "~4 000" in text and "~3 500" in text and "2 990 so'm tejaysiz" in text


async def test_picking_a_plan_gives_payme_and_click_links(sessionmaker):
    session, tg, kw = setup(sessionmaker, **PAY)
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, button_press(1, keyboards.AUTO_ON), **kw)  # no subscription: the plans, no free way on
    offer = session.sends_to(OWNER_ID)[-1]
    assert [b.callback_data for b in buttons(offer.reply_markup)] == ["plan:m3", "plan:m6"]
    await DP.feed_update(tg, button_press(2, "plan:m6"), **kw)
    message = session.sends_to(OWNER_ID)[-1]
    assert message.text == t("uz", "ORDER", months=6, price="20 990") + "\n\n" + t("uz", "ORDER_NO_APP")
    payme_button, click_button = buttons(message.reply_markup)
    async with sessionmaker() as s:
        [order] = (await s.execute(Order.__table__.select())).all()
    assert (order.plan, order.amount, order.days, order.status) == ("m6", 20990, 180, "new")
    encoded = payme_button.url.removeprefix("https://checkout.paycom.uz/")
    assert base64.b64decode(encoded).decode() == (
        f"m=cashbox-1;ac.order_id={order.id};a=2099000;c=https://t.me/nazoratchi_bot")
    query = parse_qs(urlparse(click_button.url).query)
    assert query["service_id"] == ["111"] and query["merchant_id"] == ["222"]
    assert query["amount"] == ["20990.00"] and query["transaction_param"] == [str(order.id)]


async def test_with_click_only_the_card_buttons_go_to_clicks_card_page(sessionmaker):
    click_only = {k: v for k, v in PAY.items() if k.startswith("click")}
    session, tg, kw = setup(sessionmaker, **click_only)
    await choose_lang(sessionmaker, "ru")
    await DP.feed_update(tg, button_press(1, "plan:m3"), **kw)
    message = session.sends_to(OWNER_ID)[-1]
    rows = message.reply_markup.inline_keyboard
    assert [[b.text for b in row] for row in rows] == [
        [t("ru", "BTN_UZCARD"), t("ru", "BTN_HUMO")], [t("ru", "BTN_CLICK")]]
    card_types = [parse_qs(urlparse(b.url).query).get("card_type") for row in rows for b in row]
    assert card_types == [["uzcard"], ["humo"], None]


async def test_free_mode_plan_button_just_continues(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, button_press(1, "plan:m3"), **kw)
    sent = session.texts_to(OWNER_ID)
    assert sent[:2] == [t("uz", "PAY_NOT_READY"), card("uz")]  # already connected: protection is on
    async with sessionmaker() as s:
        assert (await s.execute(Order.__table__.select())).all() == []


async def test_plans_command_and_panel_button(sessionmaker):
    session, tg, kw = setup(sessionmaker, **PAY)
    await choose_lang(sessionmaker, "ru")
    async with sessionmaker() as s:
        until = await billing.extend(s, OWNER_ID, 90)
        await s.commit()
    await DP.feed_update(tg, start_command(1), **kw)
    panel = session.sends_to(OWNER_ID)[-1]
    date = texts.fmt_date(until, "Asia/Tashkent")
    assert panel.text == card("ru") + "\n\n" + t("ru", "ACCESS_LINE", date=date)
    assert "panel:plans" in [b.callback_data for b in buttons(panel.reply_markup)]
    await DP.feed_update(tg, button_press(2, "panel:plans"), **kw)
    assert session.texts_to(OWNER_ID)[-1].startswith(t("ru", "EXTEND_HEAD", date=date))
    from tests.test_dispatch import command
    await DP.feed_update(tg, command(4, "/plans"), **kw)
    assert session.texts_to(OWNER_ID)[-1].startswith(t("ru", "EXTEND_HEAD", date=date))


async def test_support_command(sessionmaker):
    from tests.test_dispatch import command

    session, tg, kw = setup(sessionmaker, support_username="@eldor_help")
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, command(1, "/support"), **kw)
    assert session.texts_to(OWNER_ID) == [t("uz", "SUPPORT", contact="@eldor_help")]


async def test_support_account_by_default(sessionmaker):
    from tests.test_dispatch import command

    session, tg, kw = setup(sessionmaker)  # SUPPORT_USERNAME not in .env
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, command(1, "/support"), **kw)
    assert session.texts_to(OWNER_ID) == [t("uz", "SUPPORT", contact="@nazoratchi_support")]
    session.requests.clear()
    await DP.feed_update(tg, command(2, "/help"), **kw)
    assert "@nazoratchi_support" in session.texts_to(OWNER_ID)[-1]


# ---- protection only with a subscription ---------------------------------------------------------


async def test_reminder_before_the_end_and_notice_at_the_end_once(sessionmaker):
    session, tg, kw = setup(sessionmaker, **PAY)
    await choose_lang(sessionmaker, "uz")
    async with sessionmaker() as s:
        user = await repo.get_user(s, OWNER_ID)
        user.paid_until = utcnow() + timedelta(days=1)
        await s.commit()
    settings = kw["settings"]
    assert await subscriptions.check_once(tg, sessionmaker, settings) == 1
    assert await subscriptions.check_once(tg, sessionmaker, settings) == 0
    date = texts.fmt_date(user.paid_until, "Asia/Tashkent")
    assert session.texts_to(OWNER_ID)[-1].startswith(t("uz", "REMIND_HEAD", date=date))
    assert await subscriptions.check_once(tg, sessionmaker, settings, now=utcnow() + timedelta(days=2)) == 1
    assert session.texts_to(OWNER_ID)[-1].startswith(t("uz", "ENDED_HEAD"))
    assert await subscriptions.check_once(tg, sessionmaker, settings, now=utcnow() + timedelta(days=3)) == 0


# ---- Payme -----------------------------------------------------------------------------------------


def rpc(method, req_id=1, **params):
    return {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params}


async def call_payme(sessionmaker, kw, method, auth=AUTH, **params):
    return await payme.handle(sessionmaker, kw["settings"], auth, rpc(method, **params))


async def test_payme_full_payment(sessionmaker):
    session, tg, kw = setup(sessionmaker, **PAY)
    order = await order_for(sessionmaker, kw)
    account = {"order_id": str(order.id)}
    out = await call_payme(sessionmaker, kw, "CheckPerformTransaction", amount=1199000, account=account)
    assert out.response["result"] == {"allow": True}

    out = await call_payme(sessionmaker, kw, "CreateTransaction", id="tx1", time=1_700_000_000_000,
                           amount=1199000, account=account)
    result = out.response["result"]
    assert result["state"] == 1 and result["transaction"] == str(order.id) and result["create_time"] > 0
    again = await call_payme(sessionmaker, kw, "CreateTransaction", id="tx1", time=1_700_000_000_000,
                             amount=1199000, account=account)
    assert again.response["result"] == result  # Payme repeats calls: same answer
    other = await call_payme(sessionmaker, kw, "CreateTransaction", id="tx2", time=1_700_000_000_001,
                             amount=1199000, account=account)
    assert other.response["error"]["code"] == -31052  # this order is already being paid

    out = await call_payme(sessionmaker, kw, "PerformTransaction", id="tx1")
    assert out.response["result"]["state"] == 2 and out.paid == [order.id]
    assert (await get_order(sessionmaker, order.id)).status == ORDER_PAID
    until = billing.aware((await owner(sessionmaker)).paid_until)
    assert timedelta(days=89) < until - utcnow() <= timedelta(days=90)
    out = await call_payme(sessionmaker, kw, "PerformTransaction", id="tx1")
    assert out.response["result"]["state"] == 2 and out.paid == []  # repeated: paid only once

    check = await call_payme(sessionmaker, kw, "CheckTransaction", id="tx1")
    assert check.response["result"]["state"] == 2 and check.response["result"]["perform_time"] > 0
    statement = await call_payme(sessionmaker, kw, "GetStatement", **{"from": 1_600_000_000_000, "to": 1_800_000_000_000})
    [tx] = statement.response["result"]["transactions"]
    assert tx["id"] == "tx1" and tx["amount"] == 1199000 and tx["account"] == account and tx["state"] == 2

    # Refund from the Payme cabinet: the 90 days are taken back.
    out = await call_payme(sessionmaker, kw, "CancelTransaction", id="tx1", reason=5)
    assert out.response["result"]["state"] == -2 and out.refunded == [order.id]
    assert (await get_order(sessionmaker, order.id)).status == ORDER_REFUNDED
    assert billing.aware((await owner(sessionmaker)).paid_until) <= utcnow() + timedelta(seconds=5)
    paid_again = await call_payme(sessionmaker, kw, "CheckPerformTransaction", amount=1199000, account=account)
    assert paid_again.response["error"]["code"] == -31053


async def test_payme_errors(sessionmaker):
    session, tg, kw = setup(sessionmaker, **PAY)
    order = await order_for(sessionmaker, kw)
    account = {"order_id": str(order.id)}
    bad_auth = await call_payme(sessionmaker, kw, "CheckPerformTransaction", auth="Basic " + base64.b64encode(
        b"Paycom:wrong").decode(), amount=1199000, account=account)
    assert bad_auth.response["error"]["code"] == -32504
    wrong_amount = await call_payme(sessionmaker, kw, "CheckPerformTransaction", amount=100, account=account)
    assert wrong_amount.response["error"]["code"] == -31001
    unknown = await call_payme(sessionmaker, kw, "CheckPerformTransaction", amount=1199000, account={"order_id": "999"})
    assert unknown.response["error"]["code"] == -31050
    assert unknown.response["error"]["message"]["uz"] and unknown.response["error"]["data"] == "order_id"
    missing = await call_payme(sessionmaker, kw, "PerformTransaction", id="nope")
    assert missing.response["error"]["code"] == -31003
    no_method = await call_payme(sessionmaker, kw, "ChangePassword", password="x")
    assert no_method.response["error"]["code"] == -32601


async def test_payme_cancel_before_payment_and_timeout(sessionmaker):
    session, tg, kw = setup(sessionmaker, **PAY)
    order = await order_for(sessionmaker, kw)
    account = {"order_id": str(order.id)}
    await call_payme(sessionmaker, kw, "CreateTransaction", id="tx1", time=1, amount=1199000, account=account)
    out = await call_payme(sessionmaker, kw, "CancelTransaction", id="tx1", reason=3)
    assert out.response["result"]["state"] == -1 and out.refunded == []
    assert (await get_order(sessionmaker, order.id)).status == ORDER_CANCELLED
    assert (await call_payme(sessionmaker, kw, "PerformTransaction", id="tx1")).response["error"]["code"] == -31008

    late = await order_for(sessionmaker, kw)
    await call_payme(sessionmaker, kw, "CreateTransaction", id="tx9", time=2, amount=1199000,
                     account={"order_id": str(late.id)})
    async with sessionmaker() as s:
        row = await s.get(Order, late.id)
        row.started_at = utcnow() - timedelta(hours=13)
        await s.commit()
    out = await call_payme(sessionmaker, kw, "PerformTransaction", id="tx9")
    assert out.response["error"]["code"] == -31008
    row = await get_order(sessionmaker, late.id)
    assert row.status == ORDER_CANCELLED and row.cancel_reason == 4
    assert (await owner(sessionmaker)).paid_until is None


# ---- Click -------------------------------------------------------------------------------------------


def click_form(order_id, action, amount="11990.00", trans="5551", prepare_id=None, error="0", secret="click-secret"):
    form = {"click_trans_id": trans, "service_id": "111", "click_paydoc_id": "777", "merchant_trans_id": str(order_id),
            "amount": amount, "action": str(action), "error": error, "error_note": "Success",
            "sign_time": "2026-12-08 12:00:00"}
    if prepare_id is not None:
        form["merchant_prepare_id"] = str(prepare_id)
    raw = (f"{trans}111{secret}{order_id}{prepare_id if action == 1 else ''}{amount}{action}{form['sign_time']}")
    form["sign_string"] = hashlib.md5(raw.encode()).hexdigest()
    return form


async def test_click_full_payment(sessionmaker):
    session, tg, kw = setup(sessionmaker, **PAY)
    order = await order_for(sessionmaker, kw)
    out = await click.handle(sessionmaker, kw["settings"], click_form(order.id, 0))
    assert out.response["error"] == 0 and out.response["merchant_prepare_id"] == order.id
    assert (await get_order(sessionmaker, order.id)).status == ORDER_PENDING
    out = await click.handle(sessionmaker, kw["settings"], click_form(order.id, 1, prepare_id=order.id))
    assert out.response["error"] == 0 and out.response["merchant_confirm_id"] == order.id and out.paid == [order.id]
    assert (await get_order(sessionmaker, order.id)).status == ORDER_PAID
    again = await click.handle(sessionmaker, kw["settings"], click_form(order.id, 1, prepare_id=order.id))
    assert again.response["error"] == -4 and again.paid == []
    assert (await owner(sessionmaker)).paid_until is not None


async def test_click_errors(sessionmaker):
    session, tg, kw = setup(sessionmaker, **PAY)
    order = await order_for(sessionmaker, kw)
    settings = kw["settings"]
    assert (await click.handle(sessionmaker, settings, click_form(order.id, 0, secret="forged"))).response["error"] == -1
    assert (await click.handle(sessionmaker, settings, click_form(order.id, 0, amount="1000.00"))).response["error"] == -2
    assert (await click.handle(sessionmaker, settings, click_form(9999, 0))).response["error"] == -5
    assert (await click.handle(sessionmaker, settings, {"action": "0"})).response["error"] == -8
    await click.handle(sessionmaker, settings, click_form(order.id, 0))
    wrong_prepare = await click.handle(sessionmaker, settings, click_form(order.id, 1, prepare_id=12345))
    assert wrong_prepare.response["error"] == -6
    # Click could not take the money: the order is closed and nothing is added.
    failed = await click.handle(sessionmaker, settings, click_form(order.id, 1, prepare_id=order.id, error="-5017"))
    assert failed.response["error"] == -9 and failed.paid == []
    assert (await get_order(sessionmaker, order.id)).status == ORDER_CANCELLED
    assert (await owner(sessionmaker)).paid_until is None


# ---- the web endpoint ----------------------------------------------------------------------------------


async def test_web_endpoint_pays_and_tells_the_user(sessionmaker):
    session, tg, kw = setup(sessionmaker, **PAY)
    await choose_lang(sessionmaker, "uz")
    order = await order_for(sessionmaker, kw)
    client = TestClient(TestServer(web.make_app(tg, sessionmaker, kw["settings"])))
    await client.start_server()
    try:
        account = {"order_id": str(order.id)}
        for body in (rpc("CreateTransaction", id="tx1", time=1, amount=1199000, account=account),
                     rpc("PerformTransaction", id="tx1")):
            response = await client.post("/pay/payme", json=body, headers={"Authorization": AUTH})
            assert response.status == 200 and "result" in await response.json()
        response = await client.post("/pay/payme", data="not json", headers={"Authorization": AUTH})
        assert (await response.json())["error"]["code"] == -32700
        response = await client.post("/pay/click", data=click_form(order.id, 0))
        assert (await response.json())["error"] == -4  # already paid through Payme
        assert (await client.get("/pay/health")).status == 200
    finally:
        await client.close()
    until = texts.fmt_date(billing.aware((await owner(sessionmaker)).paid_until), "Asia/Tashkent")
    sent = session.texts_to(OWNER_ID)
    assert sent[0] == t("uz", "PAID", date=until)
    assert sent[1] == card("uz") + "\n\n" + t("uz", "ACCESS_LINE", date=until)  # already connected
    assert sent[2].startswith("📌")  # automatic protection starts: pin the chat


async def test_web_endpoint_off_without_settings(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    client = TestClient(TestServer(web.make_app(tg, sessionmaker, kw["settings"])))
    await client.start_server()
    try:
        assert (await client.post("/pay/payme", json={})).status == 404
        assert (await client.post("/pay/click", data={})).status == 404
    finally:
        await client.close()


assert CONN_ID and CONTACT_ID  # the conftest owner is connected


# ---- card-to-card transfer with a receipt ------------------------------------------------------------

ADMIN_ID = 555
CARD = dict(card_number="8600 1234 5678 9012", card_holder="Aziz K.", admin_user_ids=str(ADMIN_ID))


def receipt_photo(update_id):
    from tests.test_dispatch import private_message

    return private_message(update_id, photo=[{"file_id": "receipt", "file_unique_id": "r", "width": 600, "height": 900}])


def admin_press(update_id, data):
    from tests.test_dispatch import BOT_USER, NOW
    from aiogram.types import Update

    return Update.model_validate({"update_id": update_id, "callback_query": {
        "id": str(update_id), "from": {"id": ADMIN_ID, "is_bot": False, "first_name": "Admin"},
        "chat_instance": "ci", "data": data, "message": {
            "message_id": 700, "date": NOW, "from": BOT_USER, "chat": {"id": ADMIN_ID, "type": "private"},
            "photo": [{"file_id": "receipt", "file_unique_id": "r", "width": 600, "height": 900}],
            "caption": "receipt"}}})


async def pick_transfer(session, tg, kw, sessionmaker):
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, button_press(1, "plan:m3"), **kw)
    order_message = session.sends_to(OWNER_ID)[-1]
    assert order_message.text == t("uz", "ORDER", months=3, price="11 990")  # no "pay without the app" line
    [transfer] = buttons(order_message.reply_markup)
    assert transfer.text == t("uz", "BTN_TRANSFER")
    await DP.feed_update(tg, button_press(2, transfer.callback_data), **kw)
    return int(transfer.callback_data.removeprefix(billing.TRANSFER_PREFIX))


async def test_card_alone_turns_the_paywall_on_and_admins_never_pay():
    from bot.config import Settings

    settings = Settings(bot_token="x", database_url="x", **CARD)
    assert settings.card_on and settings.paywall and ADMIN_ID in settings.free_ids
    assert not Settings(bot_token="x", database_url="x", card_number="8600").paywall
    # .env files of the earlier version still work: settings that are gone are ignored.
    assert Settings(bot_token="x", database_url="x", encryption_key="old", retention_days="15").free_checks == 3


async def test_transfer_receipt_goes_to_the_admin_and_approval_turns_protection_on(sessionmaker):
    session, tg, kw = setup(sessionmaker, **CARD)
    session.responses["CopyMessage"] = True
    session.responses["EditMessageCaption"] = True
    order_id = await pick_transfer(session, tg, kw, sessionmaker)
    assert session.texts_to(OWNER_ID)[-1] == t(
        "uz", "TRANSFER", price="11 990", card="8600 1234 5678 9012",
        holder=t("uz", "TRANSFER_HOLDER", name="Aziz K."))

    await DP.feed_update(tg, receipt_photo(3), **kw)
    [copy] = session.of("CopyMessage")
    assert (copy.chat_id, copy.from_chat_id, copy.message_id) == (ADMIN_ID, OWNER_ID, 3)
    assert f"#{order_id}" in copy.caption and "11 990" in copy.caption
    assert [b.callback_data for b in buttons(copy.reply_markup)] == [f"p2pok:{order_id}", f"p2pno:{order_id}"]
    assert session.texts_to(OWNER_ID)[-1] == t("uz", "RECEIPT_GOT")

    # Someone else pressing the button changes nothing
    await DP.feed_update(tg, button_press(4, f"p2pok:{order_id}"), **kw)
    async with sessionmaker() as s:
        assert (await s.get(Order, order_id)).status == "pending"

    await DP.feed_update(tg, admin_press(5, f"p2pok:{order_id}"), **kw)
    async with sessionmaker() as s:
        order = await s.get(Order, order_id)
        user = await repo.get_user(s, OWNER_ID)
    assert order.status == "paid" and billing.has_access(user, kw["settings"])
    date = texts.fmt_date(billing.aware(user.paid_until), "Asia/Tashkent")
    assert t("uz", "PAID", date=date) in session.texts_to(OWNER_ID)
    [edit] = session.of("EditMessageCaption")
    assert edit.caption.endswith(t("uz", "ADMIN_APPROVED", date=date)) and edit.reply_markup is None

    # A second press (or a second admin) does not add the days twice
    await DP.feed_update(tg, admin_press(6, f"p2pok:{order_id}"), **kw)
    async with sessionmaker() as s:
        assert (await repo.get_user(s, OWNER_ID)).paid_until == user.paid_until
    assert session.of("AnswerCallbackQuery")[-1].text == t("uz", "ADMIN_DONE_BEFORE")


async def test_rejected_receipt_tells_the_user(sessionmaker):
    session, tg, kw = setup(sessionmaker, **CARD)
    session.responses["CopyMessage"] = True
    session.responses["EditMessageCaption"] = True
    order_id = await pick_transfer(session, tg, kw, sessionmaker)
    await DP.feed_update(tg, receipt_photo(3), **kw)
    await DP.feed_update(tg, admin_press(4, f"p2pno:{order_id}"), **kw)
    async with sessionmaker() as s:
        assert (await s.get(Order, order_id)).status == "cancelled"
        assert (await repo.get_user(s, OWNER_ID)).paid_until is None
    assert session.texts_to(OWNER_ID)[-1] == t("uz", "RECEIPT_REJECTED")


async def test_a_photo_without_a_transfer_is_not_a_receipt(sessionmaker):
    session, tg, kw = setup(sessionmaker, **CARD)
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, receipt_photo(1), **kw)
    assert session.of("CopyMessage") == []
    assert session.texts_to(OWNER_ID) == [t("uz", "CHECK_PHOTO")]  # just a photo sent to check


# ---- /free for family and friends -----------------------------------------------------------------------


def admin_command(update_id, text):
    from tests.test_dispatch import NOW
    from aiogram.types import Update

    name = text.split()[0]
    return Update.model_validate({"update_id": update_id, "message": {
        "message_id": update_id, "date": NOW, "from": {"id": ADMIN_ID, "is_bot": False, "first_name": "Admin"},
        "chat": {"id": ADMIN_ID, "type": "private"}, "text": text,
        "entities": [{"type": "bot_command", "offset": 0, "length": len(name)}]}})


async def test_admin_gives_and_takes_back_free_use(sessionmaker):
    session, tg, kw = setup(sessionmaker, **CARD, free_user_ids="777")
    await choose_lang(sessionmaker, "uz")
    async with sessionmaker() as s:
        assert not billing.has_access(await repo.get_user(s, OWNER_ID), kw["settings"])

    await DP.feed_update(tg, admin_command(1, "/free"), **kw)
    assert session.texts_to(ADMIN_ID)[-1] == t("uz", "FREE_USAGE")
    await DP.feed_update(tg, admin_command(2, f"/free {OWNER_ID}"), **kw)
    async with sessionmaker() as s:
        user = await repo.get_user(s, OWNER_ID)
    assert user.free and billing.has_access(user, kw["settings"])
    assert t("uz", "FREE_GIFT") in session.texts_to(OWNER_ID)
    assert session.texts_to(ADMIN_ID)[-1].startswith("✅")

    # Free users never see the plans: protection is on (the owner is connected), and the chat is to be pinned
    assert session.texts_to(OWNER_ID)[-2:][0] == card("uz") and session.texts_to(OWNER_ID)[-1].startswith("📌")
    sent = len(session.texts_to(OWNER_ID))
    await DP.feed_update(tg, button_press(3, keyboards.AUTO_ON), **kw)
    assert session.texts_to(OWNER_ID)[sent:] == [card("uz")]

    # Someone not in the bot yet: on the list, free once they come
    await DP.feed_update(tg, admin_command(4, "/free 999"), **kw)
    assert session.texts_to(ADMIN_ID)[-1] == t("uz", "FREE_ADDED_LATER", who="<code>999</code>")
    await DP.feed_update(tg, admin_command(5, "/freelist"), **kw)
    listing = session.texts_to(ADMIN_ID)[-1]
    assert "(3)" in listing and str(OWNER_ID) in listing and "999" in listing and "777</code> (.env)" in listing

    await DP.feed_update(tg, admin_command(6, f"/unfree {OWNER_ID}"), **kw)
    async with sessionmaker() as s:
        assert not billing.has_access(await repo.get_user(s, OWNER_ID), kw["settings"])
    await DP.feed_update(tg, admin_command(7, "/unfree 12345"), **kw)
    assert session.texts_to(ADMIN_ID)[-1] == t("uz", "FREE_NOT_FOUND", who="<code>12345</code>")


async def test_free_commands_do_nothing_for_others(sessionmaker):
    from tests.test_dispatch import command

    session, tg, kw = setup(sessionmaker, **CARD)
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, command(1, f"/free {OWNER_ID}"), **kw)
    async with sessionmaker() as s:
        assert not (await repo.get_user(s, OWNER_ID)).free
    assert t("uz", "FREE_USAGE") not in session.texts_to(OWNER_ID)


def test_shipped_promo_videos_can_be_read():
    """The promo videos in bot/assets: their length comes from the file, and each has a cover."""
    from pathlib import Path

    assets = Path(promo.__file__).resolve().parents[1] / "assets"
    for video, cover in promo.VIDEOS.values():
        if (assets / video).exists():
            assert 30 <= promo.mp4_seconds(assets / video) <= 90
            assert (assets / cover).exists()


def test_shipped_guide_video_can_be_read():
    """The Android how-to video in bot/assets serves both languages; its size and length come from the file."""
    from pathlib import Path

    from bot import guide

    assets = Path(guide.__file__).resolve().parent / "assets"
    for promo_video, _ in promo.VIDEOS.values():
        assert promo.mp4_size(assets / promo_video) in (None, (promo.WIDTH, promo.HEIGHT))
    video = assets / "connect_android.mp4"
    if video.exists():
        width, height = promo.mp4_size(video)
        assert height > width > 0
        assert 20 <= promo.mp4_seconds(video) <= 120
        assert guide.VIDEO_NAME.match(video.name)
