"""End-to-end: feed raw Telegram updates through the real dispatcher and handlers."""
from datetime import datetime, timezone

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BotDescription, BotFullInfo, BotShortDescription, ChatFullInfo, Message, Update

from bot import keyboards, texts
from bot.__main__ import setup_bot_profile
from bot.config import Settings
from bot.db import repo
from bot.db.models import utcnow
from bot.handlers import build_router
from bot.services import billing, guard, promo
from bot.services.connections import ConnectionCache
from bot.services.inspector import Inspector
from bot.texts import t
from tests.conftest import CONN_ID, CONTACT_ID, OWNER_CHAT, OWNER_ID

# Routers are module-level singletons, so they can only be attached once per process.
DP = Dispatcher()
DP.include_router(build_router())
NOW = int(datetime(2026, 12, 6, tzinfo=timezone.utc).timestamp())
OWNER = {"id": OWNER_ID, "is_bot": False, "first_name": "Aziz"}
PREMIUM_OWNER = {**OWNER, "is_premium": True, "last_name": "R"}
BOT_USER = {"id": 42, "is_bot": True, "first_name": "Nazoratchi", "username": "nazoratchi_bot"}
# What getMe answers (Bot API 10.5: the bot's full info).
ME = BotFullInfo.model_validate({**BOT_USER, **dict.fromkeys((
    "can_join_groups", "can_read_all_group_messages", "supports_guest_queries", "supports_inline_queries",
    "needs_inline_query_location", "can_connect_to_business", "has_main_web_app", "has_topics_enabled",
    "allows_users_to_create_topics", "has_topic_sidebar", "can_manage_bots", "supports_join_request_queries"), False)})
# The same bot with group privacy turned off in @BotFather: it sees every group message without being an admin.
ME_NO_PRIVACY = ME.model_copy(update={"can_read_all_group_messages": True})
GROUP_URL = "https://t.me/nazoratchi_bot?startgroup=protect"
CARD = dict(card_number="8600 1234 5678 9012", admin_user_ids="999")  # turns the paywall on


class RecordingSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.requests = []
        self._next_id = 700
        # API method name -> result, exception, or callable(method) returning either.
        self.responses = {"GetMe": ME, "SendMessage": self.sent}

    def sent(self, method):
        """What Telegram answers to sendMessage: the new message."""
        self._next_id += 1
        return Message.model_validate({"message_id": self._next_id, "date": NOW, "text": method.text,
                                       "chat": {"id": method.chat_id, "type": "private"}})

    async def make_request(self, bot, method, timeout=None):
        self.requests.append(method)
        result = self.responses.get(type(method).__name__)
        if callable(result):
            result = result(method)
        if isinstance(result, Exception):
            raise result
        return result

    async def stream_content(self, *a, **k):  # pragma: no cover
        yield b""

    async def close(self):
        pass

    def of(self, name):
        return [r for r in self.requests if type(r).__name__ == name]

    def sends_to(self, chat_id):
        return [r for r in self.of("SendMessage") if r.chat_id == chat_id]

    def texts_to(self, chat_id):
        return [r.text for r in self.sends_to(chat_id)]


def video_sent(method):
    """What Telegram answers to sendVideo: the message with the video's file id (and its cover)."""
    return Message.model_validate({
        "message_id": 900, "date": NOW, "chat": {"id": method.chat_id, "type": "private"},
        "video": {"file_id": f"video-{(method.caption or '')[:6]}", "file_unique_id": "v", "width": 1080, "height": 1920,
                  "duration": 56, "cover": [{"file_id": "cover-1", "file_unique_id": "c", "width": 720, "height": 1280}]},
    })


def setup(sessionmaker, inspector=None, **settings):
    session = RecordingSession()
    session.responses["GetChat"] = profile()  # a profile with a hidden birthday
    session.responses["SendVideo"] = video_sent
    tg = Bot("42:TEST", session=session)
    kw = dict(
        sessionmaker=sessionmaker, connections=ConnectionCache(),
        inspector=inspector or Inspector(tg, sessionmaker, None),
        settings=Settings(bot_token="x", database_url="x", **settings),
    )
    return session, tg, kw


# ---- updates and states -----------------------------------------------------------


def private_message(update_id, sender=OWNER, **fields):
    msg = {"message_id": update_id, "date": NOW, "from": sender,
           "chat": {"id": OWNER_ID, "type": "private", "first_name": "Aziz"}}
    msg.update(fields)
    return Update.model_validate({"update_id": update_id, "message": msg})


def command(update_id, text, sender=OWNER):
    name = text.split()[0]
    return private_message(
        update_id, sender=sender, text=text, entities=[{"type": "bot_command", "offset": 0, "length": len(name)}]
    )


def start_command(update_id, payload=None, sender=OWNER):
    return command(update_id, "/start" + (f" {payload}" if payload else ""), sender)


def button_press(update_id, data, sender=OWNER, inaccessible=False):
    chat = {"id": OWNER_ID, "type": "private", "first_name": "Aziz"}
    message = {"message_id": 500, "date": NOW, "from": BOT_USER, "text": "panel", "chat": chat}
    if inaccessible:  # Telegram sends date 0 and no content when the old message is gone
        message = {"message_id": 500, "date": 0, "chat": chat}
    return Update.model_validate({"update_id": update_id, "callback_query": {
        "id": str(update_id), "from": sender, "chat_instance": "ci", "data": data, "message": message}})


def business_message(update_id, message_id, sender_id=CONTACT_ID, **fields):
    message = {"message_id": message_id, "date": NOW, "business_connection_id": CONN_ID,
               "chat": {"id": CONTACT_ID, "type": "private", "first_name": "Ali"},
               "from": {"id": sender_id, "is_bot": False, "first_name": "Ali"}}
    message.update(fields)
    return Update.model_validate({"update_id": update_id, "business_message": message})


def business_connection(update_id, conn_id, enabled):
    return Update.model_validate({"update_id": update_id, "business_connection": {
        "id": conn_id, "user": OWNER, "user_chat_id": OWNER_CHAT, "date": NOW, "is_enabled": enabled,
        "can_reply": True}})


def profile(birthdate=None):
    data = {"id": OWNER_ID, "type": "private", "first_name": "Aziz", "accent_color_id": 0,
            "max_reaction_count": 11, "accepted_gift_types": {
                "unlimited_gifts": True, "limited_gifts": True, "unique_gifts": True,
                "premium_subscription": True, "gifts_from_channels": True}}
    if birthdate:
        data["birthdate"] = birthdate
    return ChatFullInfo.model_validate(data)


def link_text(url, before="qarang "):
    text = before + url
    return dict(text=text, entities=[{"type": "url", "offset": len(before), "length": len(url)}])


async def choose_lang(sessionmaker, lang, welcomed=True):
    """The owner chose a language (and, by default, saw the one-time welcome)."""
    async with sessionmaker() as s:
        await repo.set_lang(s, OWNER_ID, lang)
        user = await repo.get_user(s, OWNER_ID)
        user.promo_sent_at = utcnow()
        if welcomed:
            await repo.mark_onboarded(s, OWNER_ID)
        await s.commit()


async def disconnect(sessionmaker):
    async with sessionmaker() as s:
        await repo.upsert_connection(s, CONN_ID, OWNER_ID, OWNER_CHAT, False, True)
        await s.commit()


async def set_platform(sessionmaker, platform):
    async with sessionmaker() as s:
        (await repo.get_user(s, OWNER_ID)).platform = platform
        await s.commit()


def card(lang, checked=0, warned=0):
    return t(lang, "PANEL_READY", checked=checked, warned=warned)


def buttons(markup):
    return [b for row in markup.inline_keyboard for b in row]


def targets(markup):
    return [b.callback_data or b.url or (b.web_app.url if b.web_app else None) for b in buttons(markup)]


READY_BUTTONS = [keyboards.PANEL_REFRESH, GROUP_URL, keyboards.PANEL_PRIVACY, keyboards.PANEL_HELP, keyboards.PANEL_LANG]
HOME_BUTTONS = [keyboards.AUTO_ON, GROUP_URL, keyboards.PANEL_PRIVACY, keyboards.PANEL_HELP, keyboards.PANEL_LANG]


@pytest.fixture(autouse=True)
def fresh_state():
    guard._recent.clear()
    yield
    for user_id in list(promo._timers):  # the timers of videos sent in a test
        promo.cancel(user_id)


def test_used_update_types():
    used = set(DP.resolve_used_update_types())
    assert used == {"business_connection", "business_message", "edited_business_message", "message",
                    "my_chat_member", "callback_query"}  # deleted messages are no longer asked for


# ---- language and the one-time welcome ---------------------------------------------------


async def test_language_is_asked_once(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await disconnect(sessionmaker)
    await DP.feed_update(tg, start_command(1), **kw)
    [ask] = session.sends_to(OWNER_ID)
    assert ask.text == texts.CHOOSE_LANG
    assert [b.callback_data for b in buttons(ask.reply_markup)] == ["lang:uz", "lang:ru"]

    await DP.feed_update(tg, button_press(2, "lang:ru"), **kw)
    async with sessionmaker() as s:
        assert (await repo.get_user(s, OWNER_ID)).lang == "ru"
    [edit] = session.of("EditMessageText")
    assert edit.text == t("ru", "LANG_SET")
    [commands] = session.of("SetMyCommands")
    assert commands.scope.chat_id == OWNER_ID and commands.commands[0].description == t("ru", "CMD_START")
    # No promo video in bot/assets: once, how their data is kept, and one optional question.
    assert session.of("SendVideo") == []
    privacy, age = session.sends_to(OWNER_ID)[-2:]
    assert privacy.text == t("ru", "PRIVACY")
    assert age.text == t("ru", "ASK_AGE")
    assert [b.callback_data for b in buttons(age.reply_markup)] == [
        "age:u18", "age:18-24", "age:25-34", "age:35-44", "age:45+", "age:skip",
    ]
    assert buttons(age.reply_markup)[0].text == "до 18"

    await DP.feed_update(tg, button_press(3, "age:25-34"), **kw)
    assert session.of("EditMessageText")[-1].text == t("ru", "AGE_SAVED")
    async with sessionmaker() as s:
        user = await repo.get_user(s, OWNER_ID)
    assert user.age_range == "25-34" and user.onboarded_at is not None
    # Then the home card: send me a file, or turn on automatic protection, or protect a group.
    home = session.sends_to(OWNER_ID)[-1]
    assert home.text == t("ru", "HOME")
    assert targets(home.reply_markup) == HOME_BUTTONS

    # From now on /start goes straight to the panel, without any question again.
    before = len(session.sends_to(OWNER_ID))
    await DP.feed_update(tg, start_command(4), **kw)
    [again] = session.sends_to(OWNER_ID)[before:]
    assert again.text == home.text


async def test_age_can_be_skipped_and_is_never_asked_again(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "uz", welcomed=False)
    await DP.feed_update(tg, start_command(1), **kw)
    assert session.texts_to(OWNER_ID) == [t("uz", "PRIVACY"), t("uz", "ASK_AGE")]
    await DP.feed_update(tg, button_press(2, "age:99"), **kw)  # forged data changes nothing
    await DP.feed_update(tg, button_press(3, "age:skip"), **kw)
    assert session.of("EditMessageText")[-1].text == t("uz", "AGE_SKIPPED")
    await DP.feed_update(tg, start_command(4), **kw)  # ignored the question? never asked again either
    assert session.texts_to(OWNER_ID)[2:] == [card("uz"), card("uz")]
    async with sessionmaker() as s:
        assert (await repo.get_user(s, OWNER_ID)).age_range is None


async def test_public_birthday_or_earlier_answer_means_no_age_question(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    session.responses["GetChat"] = profile({"day": 1, "month": 2, "year": 1990})
    await DP.feed_update(tg, start_command(1), **kw)
    await DP.feed_update(tg, button_press(2, "lang:uz"), **kw)
    assert session.texts_to(OWNER_ID) == [texts.CHOOSE_LANG, t("uz", "PRIVACY"), card("uz")]


async def test_returning_users_start_afresh_but_keep_their_age(sessionmaker):
    """Everyone chooses the language again after the update; an age given before is not asked again."""
    session, tg, kw = setup(sessionmaker)
    async with sessionmaker() as s:
        await repo.set_age_range(s, OWNER_ID, "25-34")
        await s.commit()
    await DP.feed_update(tg, start_command(1), **kw)
    await DP.feed_update(tg, button_press(2, "lang:uz"), **kw)
    assert session.texts_to(OWNER_ID) == [texts.CHOOSE_LANG, t("uz", "PRIVACY"), card("uz")]


async def test_privacy_command_and_button(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "ru")
    await DP.feed_update(tg, command(1, "/privacy"), **kw)
    await DP.feed_update(tg, button_press(2, keyboards.PANEL_PRIVACY), **kw)
    assert session.texts_to(OWNER_ID) == [t("ru", "PRIVACY")] * 2


async def test_language_can_be_changed(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, command(1, "/language"), **kw)
    assert session.texts_to(OWNER_ID)[-1] == texts.CHOOSE_LANG
    await DP.feed_update(tg, button_press(2, keyboards.PANEL_LANG), **kw)
    assert session.texts_to(OWNER_ID)[-1] == texts.CHOOSE_LANG
    await DP.feed_update(tg, button_press(3, "lang:ru"), **kw)
    assert session.texts_to(OWNER_ID)[-1] == card("ru")
    await DP.feed_update(tg, button_press(4, "lang:xx"), **kw)  # forged data changes nothing
    async with sessionmaker() as s:
        assert (await repo.get_user(s, OWNER_ID)).lang == "ru"


async def test_unknown_language_falls_back(sessionmaker):
    """Before a choice, a Russian-language Telegram app gets Russian, everyone else Uzbek."""
    session, tg, kw = setup(sessionmaker)
    await DP.feed_update(tg, command(1, "/help", sender={**OWNER, "language_code": "ru"}), **kw)
    await DP.feed_update(tg, command(2, "/help", sender={**OWNER, "language_code": "en"}), **kw)
    assert session.texts_to(OWNER_ID) == [t("ru", "HELP", free=3, support="@nazoratchi_support"),
                                          t("uz", "HELP", free=3, support="@nazoratchi_support")]


# ---- the panel ------------------------------------------------------------------------


async def test_panel_when_connected(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, start_command(1), **kw)
    [shown] = session.sends_to(OWNER_ID)
    assert shown.text == card("uz")
    assert targets(shown.reply_markup) == READY_BUTTONS


async def test_panel_before_connecting_and_the_free_checks_left(sessionmaker):
    session, tg, kw = setup(sessionmaker, **CARD)
    await choose_lang(sessionmaker, "uz")
    await disconnect(sessionmaker)
    await DP.feed_update(tg, start_command(1), **kw)
    [shown] = session.sends_to(OWNER_ID)
    assert shown.text == t("uz", "HOME") + "\n\n" + t("uz", "CHECKS_LEFT", left=3)
    assert targets(shown.reply_markup) == HOME_BUTTONS


async def test_auto_protection_button_in_free_mode_shows_how_to_connect(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "uz")
    await disconnect(sessionmaker)
    await DP.feed_update(tg, button_press(1, keyboards.AUTO_ON), **kw)
    [guide] = session.sends_to(OWNER_ID)
    assert guide.text.startswith(t("uz", "GUIDE_HEAD")) and t("uz", "NEXT_CONNECT_ASK") in guide.text
    assert guide.text.endswith(t("uz", "GUIDE_FOOT"))
    assert targets(guide.reply_markup)[:3] == ["dev:android", "dev:ios", "dev:desktop"]

    await DP.feed_update(tg, button_press(2, "dev:ios"), **kw)
    steps = session.sends_to(OWNER_ID)[-1]
    assert "(🍏 iPhone)" in steps.text and t("uz", "OPEN_SETTINGS_IOS", settings="Settings") in steps.text
    assert "<b>My Account</b> → <b>Chat Automation</b>" in steps.text
    assert targets(steps.reply_markup)[:3] == ["tg://settings/edit", "connect:nosection", "connect:device"]
    async with sessionmaker() as s:
        assert (await repo.get_user(s, OWNER_ID)).platform == "ios"
    # The button again: the steps for that device straight away.
    await DP.feed_update(tg, button_press(3, keyboards.AUTO_ON), **kw)
    assert session.sends_to(OWNER_ID)[-1].text == steps.text


async def test_auto_protection_button_without_subscription_shows_the_plans(sessionmaker):
    session, tg, kw = setup(sessionmaker, **CARD)
    await choose_lang(sessionmaker, "uz")
    await disconnect(sessionmaker)
    await DP.feed_update(tg, button_press(1, keyboards.AUTO_ON), **kw)
    [offer] = session.sends_to(OWNER_ID)
    assert offer.text == billing.offer_text("uz", kw["settings"])
    assert t("uz", "OFFER_BENEFITS") in offer.text


@pytest.mark.parametrize("premium", [False, True])
async def test_connect_steps_follow_the_telegram_app_language(sessionmaker, premium):
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "uz")
    await disconnect(sessionmaker)
    await set_platform(sessionmaker, "android")
    sender = {**(PREMIUM_OWNER if premium else OWNER), "language_code": "ru"}
    await DP.feed_update(tg, start_command(1, sender=sender), **kw)  # saves the Telegram language and premium
    await DP.feed_update(tg, button_press(2, keyboards.AUTO_ON, sender=sender), **kw)
    shown = session.sends_to(OWNER_ID)[-1]
    # Bot speaks Uzbek, but the user's Telegram is in Russian: menu names as they see them
    assert t("uz", "OPEN_SETTINGS_ANDROID", settings="Настройки") in shown.text
    assert "<b>Мой аккаунт</b> → <b>Автоматизация чатов</b>" in shown.text
    assert (t("uz", "PREMIUM_HINT", **texts.TG_MENU["ru"]) in shown.text) == premium
    assert buttons(shown.reply_markup)[0].url == keyboards.SETTINGS_URL == "tg://settings/edit"


async def test_no_such_section_offers_the_update_for_that_device(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "ru")
    await disconnect(sessionmaker)
    await set_platform(sessionmaker, "android")
    await DP.feed_update(tg, button_press(1, "connect:nosection"), **kw)
    message = session.sends_to(OWNER_ID)[-1]
    assert message.text.startswith("🔄") and t("ru", "NO_SECTION_ANDROID") in message.text
    assert [b.url for b in buttons(message.reply_markup)] == [
        "https://play.google.com/store/apps/details?id=org.telegram.messenger", "https://telegram.org/android"]
    await set_platform(sessionmaker, "ios")
    await DP.feed_update(tg, button_press(2, "connect:nosection"), **kw)
    assert [b.url for b in buttons(session.sends_to(OWNER_ID)[-1].reply_markup)] == [
        "https://apps.apple.com/app/telegram-messenger/id686449936"]


async def test_other_device_asks_again(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "uz")
    await disconnect(sessionmaker)
    await set_platform(sessionmaker, "desktop")
    await DP.feed_update(tg, button_press(1, "connect:device"), **kw)
    assert t("uz", "NEXT_CONNECT_ASK") in session.sends_to(OWNER_ID)[-1].text
    async with sessionmaker() as s:
        assert (await repo.get_user(s, OWNER_ID)).platform is None


async def test_guide_video_is_sent_when_there_is_one(sessionmaker, monkeypatch, tmp_path):
    from bot import guide

    session, tg, kw = setup(sessionmaker)
    monkeypatch.setattr(guide, "ASSETS", tmp_path)
    (tmp_path / "connect_android_uz.mp4").write_bytes(b"video")
    await choose_lang(sessionmaker, "uz")
    await disconnect(sessionmaker)
    await DP.feed_update(tg, button_press(1, "dev:android"), **kw)
    await DP.feed_update(tg, button_press(2, "dev:ios"), **kw)  # no iPhone video yet: only the text
    assert len(session.of("SendVideo")) == 1


async def test_one_guide_video_can_serve_both_languages(sessionmaker, monkeypatch, tmp_path):
    from bot import guide

    session, tg, kw = setup(sessionmaker)
    monkeypatch.setattr(guide, "ASSETS", tmp_path)
    (tmp_path / "connect_android.mp4").write_bytes(b"video")
    assert guide.video_file("android", "uz") == guide.video_file("android", "ru") == tmp_path / "connect_android.mp4"
    (tmp_path / "connect_android_ru.mp4").write_bytes(b"russian")
    assert guide.video_file("android", "ru").name == "connect_android_ru.mp4"
    assert guide.video_file("ios", "uz") is None
    await choose_lang(sessionmaker, "uz")
    await disconnect(sessionmaker)
    await DP.feed_update(tg, button_press(1, "dev:android"), **kw)
    assert len(session.of("SendVideo")) == 1


async def test_refresh_updates_the_card_in_place(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "uz")
    async with sessionmaker() as s:
        await repo.count_check(s, OWNER_ID, warned=True)
        await repo.count_check(s, OWNER_ID, warned=False)
        await s.commit()
    await DP.feed_update(tg, button_press(1, keyboards.PANEL_REFRESH), **kw)
    [answer] = session.of("AnswerCallbackQuery")
    assert answer.text == t("uz", "REFRESHED")
    [edit] = session.of("EditMessageText")
    assert edit.text == card("uz", checked=2, warned=1)
    assert targets(edit.reply_markup) == READY_BUTTONS
    assert session.sends_to(OWNER_ID) == []


async def test_refresh_after_disconnecting_shows_the_home_card(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "uz")
    await disconnect(sessionmaker)
    await DP.feed_update(tg, button_press(1, keyboards.PANEL_REFRESH), **kw)
    assert session.of("EditMessageText") == []
    assert session.texts_to(OWNER_ID)[-1] == t("uz", "HOME")


async def test_help_button_and_command(sessionmaker):
    session, tg, kw = setup(sessionmaker, free_checks=5)
    await choose_lang(sessionmaker, "ru")
    await DP.feed_update(tg, button_press(1, keyboards.PANEL_HELP), **kw)
    await DP.feed_update(tg, command(2, "/help"), **kw)
    assert session.texts_to(OWNER_ID) == [t("ru", "HELP", free=5, support="@nazoratchi_support")] * 2


async def test_any_other_text_gets_an_answer(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await DP.feed_update(tg, private_message(1, text="salom"), **kw)
    assert session.texts_to(OWNER_ID)[-1] == texts.CHOOSE_LANG
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, private_message(2, text="salom"), **kw)
    assert session.texts_to(OWNER_ID)[-1] == card("uz")


async def test_old_buttons_stop_spinning(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    for update_id, data in enumerate(["something:old", "panel:archive"], 1):
        await DP.feed_update(tg, button_press(update_id, data), **kw)
    assert len(session.of("AnswerCallbackQuery")) == 2 and session.sends_to(OWNER_ID) == []


async def test_buttons_on_inaccessible_messages(sessionmaker):
    """Telegram may send a button press without the old message; answer with a fresh panel."""
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "ru")
    for update_id, data in ((1, "lang:uz"), (2, keyboards.PANEL_REFRESH)):
        update = button_press(update_id, data, inaccessible=True)
        assert type(update.callback_query.message).__name__ == "InaccessibleMessage"
        await DP.feed_update(tg, update, **kw)
    assert session.of("EditMessageText") == []
    assert session.texts_to(OWNER_ID) == [card("uz"), card("uz")]


# ---- connecting, and the request to pin the chat --------------------------------------------


async def test_connecting_shows_the_card_and_asks_once_to_pin_the_chat(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "ru")
    await set_platform(sessionmaker, "ios")
    await DP.feed_update(tg, business_connection(1, "conn-2", True), **kw)
    connected, shown, pin = session.sends_to(OWNER_CHAT)
    assert connected.text == t("ru", "CONNECTED") and shown.text == card("ru")
    assert pin.text == t("ru", "PIN_ASK", how=t("ru", "PIN_IOS", pin="Pin"))
    assert targets(pin.reply_markup) == [keyboards.PINNED]

    await DP.feed_update(tg, button_press(2, keyboards.PINNED), **kw)
    assert session.of("EditMessageText")[-1].text == t("ru", "PINNED")

    # Disconnecting and connecting again: no second request.
    await DP.feed_update(tg, business_connection(3, "conn-2", False), **kw)
    assert session.texts_to(OWNER_CHAT)[-1] == t("ru", "DISCONNECTED")
    await DP.feed_update(tg, business_connection(4, "conn-2", True), **kw)
    assert session.texts_to(OWNER_CHAT)[-2:] == [t("ru", "CONNECTED"), card("ru")]


async def test_pin_steps_for_every_device_when_unknown(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, business_connection(1, "conn-2", True), **kw)
    pin = session.texts_to(OWNER_CHAT)[-1]
    for key in ("PIN_ANDROID", "PIN_IOS", "PIN_DESKTOP"):
        assert t("uz", key, pin="Pin") in pin


async def test_connecting_without_subscription_shows_the_plans(sessionmaker):
    session, tg, kw = setup(sessionmaker, **CARD)
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, business_connection(1, "conn-2", True), **kw)
    connected, offer = session.texts_to(OWNER_CHAT)
    assert connected == t("uz", "CONNECTED_NO_SUB")
    assert offer == billing.offer_text("uz", kw["settings"])


# ---- profile data and bot setup --------------------------------------------------------


async def test_start_saves_profile(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    session.responses["GetChat"] = profile({"day": 15, "month": 3, "year": 1995})
    await DP.feed_update(tg, start_command(1, payload="instagram", sender=PREMIUM_OWNER), **kw)
    await DP.feed_update(tg, start_command(2, payload="friend_42"), **kw)
    async with sessionmaker() as s:
        user = await repo.get_user(s, OWNER_ID)
    assert (user.birth_day, user.birth_month, user.birth_year) == (15, 3, 1995)
    assert user.source == "instagram"  # the first source is kept
    assert user.last_seen_at is not None and user.age >= 31


async def test_start_profile_without_birthday(sessionmaker):
    """Hidden birthday or a failing profile request must not break /start."""
    session, tg, kw = setup(sessionmaker)
    session.responses["GetChat"] = lambda m: TelegramBadRequest(method=m, message="Bad Request: chat not found")
    await DP.feed_update(tg, start_command(1, payload="bad payload!"), **kw)
    assert session.texts_to(OWNER_ID) == [texts.CHOOSE_LANG]
    async with sessionmaker() as s:
        user = await repo.get_user(s, OWNER_ID)
    assert user.birth_year is None and user.source is None and user.age is None


OLD_DESCRIPTION = next(x for x in texts.PREVIOUS_PROFILE_TEXTS if x.startswith("Nazoratchi suhbat") and "⚠️ Fayllarni" in x)


@pytest.mark.parametrize("existing", ["", OLD_DESCRIPTION, "Written in BotFather"])
async def test_bot_profile_in_both_languages(existing):
    session = RecordingSession()
    session.responses["GetMyDescription"] = BotDescription(description=existing)
    session.responses["GetMyShortDescription"] = BotShortDescription(short_description=existing)
    await setup_bot_profile(Bot("42:TEST", session=session))
    commands = session.of("SetMyCommands")
    assert [c.language_code for c in commands] == [None, "ru"]
    assert [c.command for c in commands[0].commands] == ["start", "language", "privacy", "plans", "support", "help"]
    assert commands[1].commands[0].description == t("ru", "CMD_START")
    descriptions = session.of("SetMyDescription")
    if existing == "Written in BotFather":  # never overwrite what the owner wrote in @BotFather
        assert descriptions == [] and session.of("SetMyShortDescription") == []
    else:  # empty, or written by an earlier version of the bot
        assert [d.language_code for d in descriptions] == [None, "ru"]
        assert descriptions[0].description == t("uz", "BOT_DESCRIPTION")
        assert session.of("SetMyShortDescription")[1].short_description == t("ru", "BOT_SHORT_DESCRIPTION")


# ---- automatic protection: warnings about harmful files and links ------------------------------


APK = {"file_id": "apk-file", "file_unique_id": "a", "file_name": "Rasmlar.apk",
       "mime_type": "application/vnd.android.package-archive"}
PDF = {"file_id": "pdf-file", "file_unique_id": "p", "file_name": "hisobot.pdf", "mime_type": "application/pdf",
       "file_size": 1000}


async def test_harmful_file_warning(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await choose_lang(sessionmaker, "ru")
    await DP.feed_update(tg, business_message(1, 70, document=APK, caption="Это ты на фото?"), **kw)
    [warning] = session.sends_to(OWNER_CHAT)
    assert warning.text == texts.threat_warning("apk", "Rasmlar.apk", "ru", contact="<b>Ali</b>")
    assert warning.text.startswith("⚠️ <b>Опасный файл!</b>\nОт <b>Ali</b>: <code>Rasmlar.apk</code>")
    assert t("ru", "IF_OPENED_FILE") in warning.text
    assert warning.link_preview_options.is_disabled
    # Only a warning: nothing is deleted, and nothing is sent to the contact.
    assert [type(r).__name__ for r in session.requests] == ["SendMessage"]

    # More of the same from this contact right away (an album, say) is not repeated...
    await DP.feed_update(tg, business_message(2, 71, document={**APK, "file_name": "Video.apk"}), **kw)
    assert len(session.sends_to(OWNER_CHAT)) == 1
    # ...but a different danger is.
    text = "Проголосуйте за мою племянницу https://golos-konkurs.ru/1"
    entities = [{"type": "url", "offset": text.index("https"), "length": len("https://golos-konkurs.ru/1")}]
    await DP.feed_update(tg, business_message(3, 72, text=text, entities=entities), **kw)
    last = session.sends_to(OWNER_CHAT)[-1].text
    assert last == texts.threat_warning("vote_scam", "golos-konkurs.ru", "ru", contact="<b>Ali</b>")
    assert t("ru", "CODE_TIP") in last and t("ru", "IF_OPENED_LINK") in last

    # The panel counts every check and every danger (the repeat too).
    await DP.feed_update(tg, start_command(4), **kw)
    assert session.texts_to(OWNER_ID)[-1] == card("ru", checked=3, warned=3)


async def test_documents_are_scanned_by_the_antivirus(sessionmaker, bot, inspector):
    session, tg, kw = setup(sessionmaker, inspector)
    bot.files["pdf-file"] = b"%PDF VIRUS"
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, business_message(1, 70, document=PDF), **kw)
    [warning] = session.texts_to(OWNER_CHAT)
    assert warning == texts.threat_warning("virus", "hisobot.pdf (Test.Virus)", "uz", contact="<b>Ali</b>")
    bot.files["clean"] = b"%PDF ok"
    await DP.feed_update(tg, business_message(2, 71, document={**PDF, "file_id": "clean", "file_unique_id": "c"}), **kw)
    assert len(session.texts_to(OWNER_CHAT)) == 1
    async with sessionmaker() as s:
        user = await repo.get_user(s, OWNER_ID)
    assert (user.checked_count, user.warned_count) == (2, 1)


async def test_owner_own_files_and_ordinary_messages_are_not_checked(sessionmaker, bot, inspector):
    session, tg, kw = setup(sessionmaker, inspector)
    await DP.feed_update(tg, business_message(1, 80, sender_id=OWNER_ID, document=APK), **kw)
    await DP.feed_update(tg, business_message(2, 81, text="salom, qalaysan?"), **kw)
    photo = [{"file_id": "ph", "file_unique_id": "ph", "width": 90, "height": 90}]
    await DP.feed_update(tg, business_message(3, 82, photo=photo), **kw)
    assert session.requests == [] and bot.downloads == []
    async with sessionmaker() as s:
        assert (await repo.get_user(s, OWNER_ID)).checked_count == 0


async def test_edited_messages_are_checked_too(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    edited = business_message(1, 70, **link_text("https://telegram-premium-gift.com/x"))
    update = Update.model_validate({"update_id": 2, "edited_business_message": edited.business_message.model_dump()})
    await DP.feed_update(tg, update, **kw)
    assert session.texts_to(OWNER_CHAT)[0].startswith(t("uz", "THREAT_LINK"))


async def test_without_subscription_nothing_is_checked_and_the_owner_is_told_once(sessionmaker):
    session, tg, kw = setup(sessionmaker, **CARD)
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, business_message(1, 60, text="salom"), **kw)  # nothing to check: no reminder
    assert session.texts_to(OWNER_CHAT) == []
    await DP.feed_update(tg, business_message(2, 61, document=APK), **kw)
    await DP.feed_update(tg, business_message(3, 62, document=APK), **kw)
    nudges = session.texts_to(OWNER_CHAT)
    assert len(nudges) == 1 and nudges[0].startswith(t("uz", "NUDGE_HEAD"))
    # Paid: checked again.
    async with sessionmaker() as s:
        await billing.extend(s, OWNER_ID, 90)
        await s.commit()
    await DP.feed_update(tg, business_message(4, 63, document=APK), **kw)
    assert session.texts_to(OWNER_CHAT)[-1].startswith(t("uz", "THREAT_FILE"))


async def test_free_ids_need_no_subscription(sessionmaker):
    session, tg, kw = setup(sessionmaker, **CARD, free_user_ids=f"{OWNER_ID}, 5")
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, business_message(1, 60, document=APK), **kw)
    assert session.texts_to(OWNER_CHAT)[-1].startswith(t("uz", "THREAT_FILE"))
    await DP.feed_update(tg, start_command(2), **kw)
    assert session.texts_to(OWNER_ID)[-1] == card("uz", checked=1, warned=1)


async def test_expired_subscription_pauses_the_card(sessionmaker):
    session, tg, kw = setup(sessionmaker, **CARD)
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, start_command(1), **kw)
    [shown] = session.sends_to(OWNER_ID)
    assert shown.text == t("uz", "PANEL_PAUSED")
    assert keyboards.PANEL_PLANS in targets(shown.reply_markup)


# ---- checking what the user sends to the bot --------------------------------------------------


def document_message(update_id, doc, sender=OWNER, **fields):
    return private_message(update_id, sender=sender, document=doc, **fields)


async def test_sending_a_file_to_check(sessionmaker, bot, inspector):
    session, tg, kw = setup(sessionmaker, inspector)
    bot.files["pdf-file"] = b"%PDF fine"
    await disconnect(sessionmaker)
    await DP.feed_update(tg, document_message(1, PDF), **kw)
    [checking] = session.sends_to(OWNER_ID)
    assert checking.text == t("uz", "CHECKING") and checking.reply_parameters.message_id == 1
    [result] = session.of("EditMessageText")
    assert result.message_id == 701 and result.text == t("uz", "CHECK_CLEAN_FILE", name="hisobot.pdf")
    assert result.reply_markup is None  # the bot is free: no limit, nothing to sell


async def test_a_harmful_file_suggests_automatic_protection(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await disconnect(sessionmaker)
    await DP.feed_update(tg, document_message(1, APK, sender={**OWNER, "language_code": "ru"}), **kw)
    [result] = session.of("EditMessageText")
    assert result.text == texts.threat_warning("apk", "Rasmlar.apk", "ru") + "\n\n" + t("ru", "AUTO_TIP")
    assert targets(result.reply_markup) == [keyboards.AUTO_ON]


async def test_checking_links_photos_and_media(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await DP.feed_update(tg, private_message(1, **link_text("https://kun.uz/news/1")), **kw)
    assert session.of("EditMessageText")[-1].text == t("uz", "CHECK_CLEAN_LINK", sites="<code>kun.uz</code>")
    await DP.feed_update(tg, private_message(2, **link_text("https://telegrarn.org/login")), **kw)
    assert session.of("EditMessageText")[-1].text.startswith(t("uz", "THREAT_LINK"))
    photo = [{"file_id": "ph", "file_unique_id": "ph", "width": 90, "height": 90}]
    await DP.feed_update(tg, private_message(3, photo=photo), **kw)
    assert session.texts_to(OWNER_ID)[-1] == t("uz", "CHECK_PHOTO")
    video = {"file_id": "v", "file_unique_id": "v", "width": 1, "height": 1, "duration": 3, "file_name": "kino.mp4"}
    await DP.feed_update(tg, private_message(4, video=video), **kw)
    assert session.of("EditMessageText")[-1].text == t("uz", "CHECK_CLEAN_MEDIA")
    # A command with a link is a command, not a check.
    await DP.feed_update(tg, command(5, "/help https://kun.uz"), **kw)
    assert session.texts_to(OWNER_ID)[-1] == t("uz", "HELP", free=3, support="@nazoratchi_support")


async def test_a_big_file_or_a_busy_antivirus(sessionmaker, bot):
    session, tg, kw = setup(sessionmaker, Inspector(bot, sessionmaker, None, download=bot.fetch))
    await DP.feed_update(tg, document_message(1, PDF), **kw)
    assert session.of("EditMessageText")[-1].text == t("uz", "CHECK_CLEAN_UNSCANNED", name="hisobot.pdf")
    big = {**PDF, "file_size": 30 * 1024 * 1024}
    session2, tg2, kw2 = setup(sessionmaker)
    kw2["inspector"] = Inspector(tg2, sessionmaker, object(), download=bot.fetch)  # any antivirus: not reached
    await DP.feed_update(tg2, document_message(2, big), **kw2)
    assert session2.of("EditMessageText")[-1].text == t("uz", "CHECK_CLEAN_BIG", name="hisobot.pdf")
    assert bot.downloads == []


async def test_three_free_checks_a_month_without_subscription(sessionmaker, monkeypatch):
    from bot import panel

    session, tg, kw = setup(sessionmaker, **CARD)
    await choose_lang(sessionmaker, "uz")
    await disconnect(sessionmaker)
    for n in range(1, 4):
        await DP.feed_update(tg, private_message(n, **link_text(f"https://kun.uz/{n}")), **kw)
    results = [e.text for e in session.of("EditMessageText")]
    clean = t("uz", "CHECK_CLEAN_LINK", sites="<code>kun.uz</code>")
    assert results == [clean + "\n\n" + t("uz", "CHECKS_LEFT", left=2), clean + "\n\n" + t("uz", "CHECKS_LEFT", left=1),
                       clean + "\n\n" + t("uz", "CHECKS_LAST")]
    assert targets(session.of("EditMessageText")[-1].reply_markup) == [keyboards.AUTO_ON]

    # The fourth: the plans instead of a check.
    await DP.feed_update(tg, private_message(4, **link_text("https://kun.uz/4")), **kw)
    assert len(session.of("EditMessageText")) == 3
    assert session.texts_to(OWNER_ID)[-1] == billing.offer_text("uz", kw["settings"], billing.LIMIT)
    assert t("uz", "LIMIT_HEAD", free=3) in session.texts_to(OWNER_ID)[-1]
    await DP.feed_update(tg, start_command(5), **kw)
    assert session.texts_to(OWNER_ID)[-1].endswith(t("uz", "CHECKS_NONE"))

    # Next month there are three again.
    monkeypatch.setattr(panel, "month_key", lambda settings, now=None: "2099-01")
    await DP.feed_update(tg, private_message(6, **link_text("https://kun.uz/6")), **kw)
    assert session.of("EditMessageText")[-1].text.endswith(t("uz", "CHECKS_LEFT", left=2))

    # A subscription: no limit and no counting.
    async with sessionmaker() as s:
        await billing.extend(s, OWNER_ID, 90)
        await s.commit()
    await DP.feed_update(tg, private_message(7, **link_text("https://kun.uz/7")), **kw)
    assert session.of("EditMessageText")[-1].text == clean


# ---- groups ---------------------------------------------------------------------------------------

from tests.conftest import GROUP_ID  # noqa: E402

GROUP = {"id": GROUP_ID, "type": "supergroup", "title": "Oila"}


def bot_member(status):
    if status != "administrator":
        return {"user": BOT_USER, "status": status}
    # An admin with no rights at all: all the bot needs while group privacy is on.
    return {
        "user": BOT_USER, "status": "administrator",
        "can_be_edited": False, "is_anonymous": False, "can_manage_chat": True, "can_delete_messages": False,
        "can_manage_video_chats": False, "can_restrict_members": False, "can_promote_members": False,
        "can_change_info": False, "can_invite_users": False, "can_post_stories": False, "can_edit_stories": False,
        "can_delete_stories": False, "can_send_welcome_messages": False,
    }


def membership(update_id, status, old="left"):
    return Update.model_validate({"update_id": update_id, "my_chat_member": {
        "chat": GROUP, "from": OWNER, "date": NOW,
        "old_chat_member": bot_member(old), "new_chat_member": bot_member(status)}})


def group_message(update_id, sender_id=CONTACT_ID, **fields):
    msg = {"message_id": update_id, "date": NOW, "chat": GROUP,
           "from": {"id": sender_id, "is_bot": False, "first_name": "Ali", "username": "ali"}}
    msg.update(fields)
    return Update.model_validate({"update_id": update_id, "message": msg})


async def test_a_group_is_only_warned_nothing_is_deleted(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    session.responses["GetMe"] = ME_NO_PRIVACY
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, membership(1, "member"), **kw)  # added as an ordinary member, no rights asked for
    [hello] = session.texts_to(GROUP_ID)
    assert hello == t("uz", "GROUP_HELLO")
    assert session.texts_to(OWNER_ID) == [t("uz", "GROUP_ADDED", title="Oila")]
    # The panel counts the group.
    await DP.feed_update(tg, start_command(2), **kw)
    assert session.texts_to(OWNER_ID)[-1] == card("uz") + "\n\n" + t("uz", "GROUPS_LINE", count=1)

    # A harmful file: a warning in reply that also asks the admins to delete it; the bot deletes nothing.
    await DP.feed_update(tg, group_message(3, document=APK), **kw)
    warning = session.sends_to(GROUP_ID)[-1]
    assert warning.text == texts.threat_warning("apk", "Rasmlar.apk", "uz", contact="<b>Ali</b> (@ali)", group=True)
    assert t("uz", "GROUP_ADMIN_TIP") in warning.text
    assert warning.reply_parameters.message_id == 3
    # The same file again right away: no second warning.
    await DP.feed_update(tg, group_message(4, document=APK), **kw)
    assert len(session.texts_to(GROUP_ID)) == 2

    # A suspicious link that may be harmless: a warning, without asking the admins to delete it.
    await DP.feed_update(tg, group_message(5, **link_text("http://185.12.3.4/promo")), **kw)
    warning = session.sends_to(GROUP_ID)[-1]
    assert warning.text == texts.threat_warning("ip_link", "185.12.3.4", "uz", contact="<b>Ali</b> (@ali)")
    assert t("uz", "GROUP_ADMIN_TIP") not in warning.text
    assert warning.reply_parameters.message_id == 5
    # Ordinary messages: nothing.
    before = len(session.requests)
    await DP.feed_update(tg, group_message(6, text="Assalomu alaykum"), **kw)
    await DP.feed_update(tg, group_message(7, **link_text("https://kun.uz/1")), **kw)
    assert len(session.requests) == before
    async with sessionmaker() as s:
        group = await repo.get_group(s, GROUP_ID)
    assert (group.checked, group.warned) == (4, 3)
    assert not [r for r in session.requests if "Delete" in type(r).__name__ or "Ban" in type(r).__name__]


async def test_with_group_privacy_on_the_bot_asks_to_be_an_admin_without_rights(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await DP.feed_update(tg, membership(1, "member"), **kw)
    assert session.texts_to(GROUP_ID) == [t("uz", "GROUP_HELLO") + "\n\n" + t("uz", "GROUP_NEED_ADMIN")]
    await DP.feed_update(tg, membership(2, "administrator", old="member"), **kw)
    assert session.texts_to(GROUP_ID)[-1] == t("uz", "GROUP_READY")
    await DP.feed_update(tg, group_message(3, document=APK), **kw)
    assert session.texts_to(GROUP_ID)[-1].startswith(t("uz", "THREAT_FILE"))
    await DP.feed_update(tg, membership(4, "member", old="administrator"), **kw)
    assert session.texts_to(GROUP_ID)[-1] == t("uz", "GROUP_NEED_ADMIN")
    # /start in the group (sent when the bot is added with the panel button) says what it does and needs.
    await DP.feed_update(tg, group_message(5, text="/start@nazoratchi_bot protect",
                                           entities=[{"type": "bot_command", "offset": 0, "length": 21}]), **kw)
    assert session.texts_to(GROUP_ID)[-1] == t("uz", "GROUP_HELLO") + "\n\n" + t("uz", "GROUP_NEED_ADMIN")
    assert not [r for r in session.requests if "Delete" in type(r).__name__]


async def test_with_group_privacy_off_admin_changes_are_not_announced(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    session.responses["GetMe"] = ME_NO_PRIVACY
    await DP.feed_update(tg, membership(1, "member"), **kw)
    await DP.feed_update(tg, membership(2, "administrator", old="member"), **kw)
    await DP.feed_update(tg, membership(3, "member", old="administrator"), **kw)
    assert session.texts_to(GROUP_ID) == [t("uz", "GROUP_HELLO")]


async def test_removed_from_the_group(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await DP.feed_update(tg, membership(1, "administrator"), **kw)
    await DP.feed_update(tg, membership(2, "left", old="administrator"), **kw)
    async with sessionmaker() as s:
        assert not (await repo.get_group(s, GROUP_ID)).active
    before = len(session.requests)
    await DP.feed_update(tg, group_message(3, document=APK), **kw)
    assert len(session.requests) == before


async def test_a_group_needs_the_adder_s_subscription(sessionmaker):
    session, tg, kw = setup(sessionmaker, **CARD)
    await choose_lang(sessionmaker, "uz")
    await DP.feed_update(tg, membership(1, "administrator"), **kw)
    who = "<b>Owner</b> (@owner)"  # as the bot knows the adder
    assert session.texts_to(GROUP_ID) == [t("uz", "GROUP_HELLO") + "\n\n" + t("uz", "GROUP_NO_SUB", who=who)]
    added, offer = session.texts_to(OWNER_ID)
    assert added == t("uz", "GROUP_ADDED_NO_SUB", title="Oila")
    assert offer == billing.offer_text("uz", kw["settings"])
    # Files posted meanwhile are not checked; the group is reminded at most once a day.
    await DP.feed_update(tg, group_message(2, document=APK), **kw)
    await DP.feed_update(tg, group_message(3, document=APK), **kw)
    assert session.texts_to(GROUP_ID)[1:] == [t("uz", "GROUP_NO_SUB", who=who)]
    # Once the adder pays, the group is protected.
    async with sessionmaker() as s:
        await billing.extend(s, OWNER_ID, 90)
        await s.commit()
    await DP.feed_update(tg, group_message(4, document=APK), **kw)
    assert session.texts_to(GROUP_ID)[-1].startswith(t("uz", "THREAT_FILE"))


async def test_group_becoming_a_supergroup_keeps_its_protection(sessionmaker):
    session, tg, kw = setup(sessionmaker)
    await DP.feed_update(tg, membership(1, "administrator"), **kw)
    await DP.feed_update(tg, group_message(2, migrate_to_chat_id=-100999), **kw)
    async with sessionmaker() as s:
        assert await repo.get_group(s, GROUP_ID) is None
        assert (await repo.get_group(s, -100999)).is_admin
