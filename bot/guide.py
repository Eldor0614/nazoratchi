"""How to connect the bot, for the user's device: Android, iPhone or a computer.

Telegram doesn't tell a bot which app or version a user has, so the bot asks once (three buttons) and keeps the
answer in users.platform. Menu names follow the language of the user's Telegram app (users.language_code), which
can differ from the bot's language. "Chat Automation" (non-Premium business bots) came with Telegram's May 2026
update (Bot API 10.0); older apps don't have it, hence the "no such section" button with update links.

Optional videos: bot/assets/connect_<platform>_<lang>.mp4 (e.g. connect_android_uz.mp4), or connect_<platform>.mp4
for both languages (a screen recording usually has no speech). When one exists it is sent above the written steps;
the Telegram file id is cached in media_cache like the promo video.
"""
import json
import logging
import re
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import async_sessionmaker

from bot import texts
from bot.db.models import MediaCache
from bot.services.promo import mp4_seconds, mp4_size
from bot.texts import t

log = logging.getLogger(__name__)

ASSETS = Path(__file__).resolve().parent / "assets"
PAGE = Path(__file__).resolve().parent / "webapp" / "connect.html"
VIDEO_NAME = re.compile(r"^connect_(android|ios|desktop)(_uz|_ru)?\.mp4$")
# What the mini app's device picker can say -> the three kinds of instructions in the chat
APP_DEVICES = {"android": "android", "ios": "ios", "macos": "desktop", "desktop": "desktop", "web": "desktop"}
PLATFORMS = ("android", "ios", "desktop")
DEVICE_BUTTON = {"android": "BTN_ANDROID", "ios": "BTN_IPHONE", "desktop": "BTN_DESKTOP"}
OPEN_SETTINGS = {"android": "OPEN_SETTINGS_ANDROID", "ios": "OPEN_SETTINGS_IOS", "desktop": "OPEN_SETTINGS_DESKTOP"}
PIN_STEPS = {"android": "PIN_ANDROID", "ios": "PIN_IOS", "desktop": "PIN_DESKTOP"}

# Callback data
DEVICE_PREFIX = "dev:"
NO_SECTION = "connect:nosection"
OTHER_DEVICE = "connect:device"

STORE = {
    "android": "https://play.google.com/store/apps/details?id=org.telegram.messenger",
    "ios": "https://apps.apple.com/app/telegram-messenger/id686449936",
    "desktop": "https://desktop.telegram.org/",
}
ANDROID_SITE = "https://telegram.org/android"


def platform_of(user) -> str | None:
    """The user's device: what they picked (or the mini app found), else what the mini app saw of Telegram."""
    if user is None:
        return None
    if user.platform in PLATFORMS:
        return user.platform
    seen = (user.tg_platform or "").lower()
    if not seen or seen == "unknown":
        return None
    return "android" if seen.startswith("android") else "ios" if seen == "ios" else "desktop"


def device_name(lang: str, platform: str) -> str:
    return t(lang, DEVICE_BUTTON[platform])


def steps_text(lang: str, platform: str, language_code: str | None, username: str, premium: bool) -> str:
    menu = texts.tg_menu(language_code)
    text = t(
        lang, "NEXT_CONNECT", device=device_name(lang, platform),
        open_settings=t(lang, OPEN_SETTINGS[platform], settings=menu["settings"]),
        my_account=menu["my_account"], automation=menu["automation"], username=username,
    )
    if premium:
        text += t(lang, "PREMIUM_HINT", **menu)
    return text


def no_section_text(lang: str, platform: str | None, language_code: str | None) -> str:
    extra = t(lang, "NO_SECTION_ANDROID") if platform == "android" else ""
    return t(lang, "NO_SECTION", extra=extra, **texts.tg_menu(language_code))


def ask_rows(lang: str) -> list[list[InlineKeyboardButton]]:
    return [[InlineKeyboardButton(text=t(lang, DEVICE_BUTTON[p]), callback_data=DEVICE_PREFIX + p)]
            for p in PLATFORMS]


def help_rows(lang: str) -> list[list[InlineKeyboardButton]]:
    return [[
        InlineKeyboardButton(text=t(lang, "BTN_NO_SECTION"), callback_data=NO_SECTION),
        InlineKeyboardButton(text=t(lang, "BTN_OTHER_DEVICE"), callback_data=OTHER_DEVICE),
    ]]


def update_keyboard(lang: str, platform: str | None) -> InlineKeyboardMarkup:
    platforms = [platform] if platform in PLATFORMS else list(PLATFORMS)
    rows = []
    for p in platforms:
        label = t(lang, "BTN_UPDATE") if len(platforms) == 1 else f"{t(lang, 'BTN_UPDATE')}: {device_name(lang, p)}"
        rows.append([InlineKeyboardButton(text=label, url=STORE[p])])
    if platform == "android":
        rows.append([InlineKeyboardButton(text=t(lang, "BTN_UPDATE_SITE"), url=ANDROID_SITE)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def video_file(platform: str, lang: str) -> Path | None:
    """The video in this language, else the one for both languages."""
    for name in (f"connect_{platform}_{lang}.mp4", f"connect_{platform}.mp4"):
        path = ASSETS / name
        if path.exists():
            return path
    return None


async def send_video(bot: Bot, sessionmaker: async_sessionmaker, chat_id: int, platform: str, lang: str) -> bool:
    """The how-to video for this device and language, if there is one."""
    path = video_file(platform, lang)
    if path is None:
        return False
    key = f"{path.stem}_{path.stat().st_size}"  # a replaced video is uploaded again
    async with sessionmaker() as s:
        cached = await s.get(MediaCache, key)
        file_id = cached.file_id if cached else None
    width, height = mp4_size(path) or (None, None)  # without them some apps show a tall video as a square
    extra = dict(width=width, height=height, duration=mp4_seconds(path) or None, supports_streaming=True)
    if file_id:
        try:
            await bot.send_video(chat_id, file_id, **extra)
            return True
        except TelegramBadRequest as e:
            log.warning("Cached guide video %s refused, uploading again: %s", key, e)
    message = await bot.send_video(chat_id, FSInputFile(path), **extra)
    video = getattr(message, "video", None)
    if video is not None:
        async with sessionmaker() as s:
            row = await s.get(MediaCache, key) or MediaCache(key=key)
            row.file_id = video.file_id
            s.add(row)
            await s.commit()
    return True


# ---- the connect guide mini app (bot/webapp/connect.html, served by bot/web.py) -----------------------


def page_html(lang: str, bot_username: str) -> str:
    """The mini app page with its settings filled in: language, bot username, which videos exist."""
    lang = lang if lang in ("uz", "ru") else "uz"
    videos = {p: f"/app/media/{path.name}" for p in PLATFORMS if (path := video_file(p, lang))}
    config = json.dumps({"lang": lang, "bot": bot_username, "videos": videos, "api": "/app/api/device"},
                        ensure_ascii=False).replace("</", "<\\/")
    html = PAGE.read_text(encoding="utf-8")
    return re.sub(r"/\*CONFIG\*/\{.*?\};", lambda _: f"/*CONFIG*/{config};", html, count=1)
