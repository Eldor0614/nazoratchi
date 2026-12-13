"""The user's main panel, and the instructions for connecting the bot.

Not connected, it is the home card: send me a file or link to check, turn on automatic protection, protect a
group, and how many free checks are left this month. Connected, it is a compact status card. The connect
instructions follow the user's device and Telegram version (bot/guide.py).
"""
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from sqlalchemy.ext.asyncio import async_sessionmaker

from bot import guide, keyboards, texts
from bot.db import repo
from bot.db.models import User, utcnow
from bot.services import billing
from bot.texts import t

log = logging.getLogger(__name__)

READY = "ready"  # account connected: automatic protection
HOME = "home"  # not connected: check files by sending them, or turn on automatic protection
CONNECT = "connect"  # how to connect the bot in Telegram's settings
CONNECT_ASK = "connect_ask"  # same, but first: which device (Android / iPhone / computer)?


def month_key(settings, now: datetime | None = None) -> str:
    """The calendar month free checks are counted in, in the bot's time zone: "2026-12"."""
    return (now or utcnow()).astimezone(ZoneInfo(settings.timezone)).strftime("%Y-%m")


def limited(user: User | None, settings) -> bool:
    """Checks sent to the bot are limited to free_checks a month (payments are set up and no subscription)."""
    return settings.paywall and not billing.has_access(user, settings)


def checks_line(user: User | None, settings) -> str | None:
    if not limited(user, settings):
        return None
    left = max(0, settings.free_checks - repo.free_checks_used(user, month_key(settings)))
    lang = texts.user_lang(user)
    return t(lang, "CHECKS_LEFT", left=left) if left else t(lang, "CHECKS_NONE")


async def build(
    bot: Bot, sessionmaker: async_sessionmaker, user_id: int, fallback_code: str | None = None, settings=None
) -> tuple[str, str]:
    """Returns (lang, state, text) of the user's panel: READY or HOME."""
    async with sessionmaker() as s:
        user = await repo.get_user(s, user_id)
        conn = await repo.get_active_connection_for_user(s, user_id)
        groups = await repo.groups_of(s, user_id)
    lang = texts.user_lang(user, fallback_code)
    if conn:
        if settings is not None and not billing.has_access(user, settings):
            return lang, READY, t(lang, "PANEL_PAUSED")
        text = t(lang, "PANEL_READY", checked=user.checked_count if user else 0,
                 warned=user.warned_count if user else 0)
        extra = []
    else:
        text = t(lang, "HOME")
        extra = [checks_line(user, settings)] if settings is not None else []
    if groups:
        extra.append(t(lang, "GROUPS_LINE", count=len(groups)))
    if settings is not None:
        extra.append(billing.paid_line(user, settings))
    extra = [line for line in extra if line]
    if extra:
        text += "\n\n" + "\n".join(extra)
    return lang, READY if conn else HOME, text


async def send(
    bot: Bot,
    sessionmaker: async_sessionmaker,
    user_id: int,
    chat_id: int | None = None,
    fallback_code: str | None = None,
    settings=None,
) -> str:
    """Send the panel (to the user's private chat unless chat_id is given). Returns its state."""
    chat_id = chat_id or user_id
    lang, state, text = await build(bot, sessionmaker, user_id, fallback_code, settings)
    me = await bot.me()
    if state == READY:
        extend = settings is not None and settings.paywall
        await bot.send_message(chat_id, text, reply_markup=keyboards.panel_ready(lang, extend, me.username))
    else:
        await bot.send_message(chat_id, text, reply_markup=keyboards.panel_home(lang, me.username))
    return state


async def build_guide(
    bot: Bot, sessionmaker: async_sessionmaker, user_id: int, fallback_code: str | None = None, settings=None
) -> tuple[str, str, str]:
    """Returns (lang, state, text) of the connect instructions: CONNECT_ASK (which device?) or CONNECT."""
    async with sessionmaker() as s:
        user = await repo.get_user(s, user_id)
    lang = texts.user_lang(user, fallback_code)
    head = t(lang, "GUIDE_HEAD") + "\n\n"
    foot = "\n\n" + t(lang, "GUIDE_FOOT")
    platform = user.platform if user is not None else None
    if platform not in guide.PLATFORMS:
        app = settings is not None and settings.webapp_on
        return lang, CONNECT_ASK, head + t(lang, "NEXT_CONNECT_APP" if app else "NEXT_CONNECT_ASK") + foot
    me = await bot.me()
    code = (user.language_code if user else None) or fallback_code
    steps = guide.steps_text(lang, platform, code, me.username, bool(user.is_premium))
    return lang, CONNECT, head + steps + foot


async def send_guide(
    bot: Bot, sessionmaker: async_sessionmaker, user_id: int, fallback_code: str | None = None, settings=None
) -> str:
    """How to connect the bot, for the user's device."""
    lang, state, text = await build_guide(bot, sessionmaker, user_id, fallback_code, settings)
    app_url = settings.webapp_url(lang) if settings is not None and settings.webapp_on else None
    ask = state == CONNECT_ASK
    try:
        await bot.send_message(user_id, text, reply_markup=keyboards.panel_connect(lang, ask_device=ask, app_url=app_url))
    except TelegramBadRequest as e:
        # Some apps or API versions may refuse the settings link; the text explains the path.
        log.warning("Settings button refused: %s", e)
        await bot.send_message(user_id, text, reply_markup=keyboards.panel_connect(
            lang, with_settings_link=False, ask_device=ask, app_url=app_url))
    return state
