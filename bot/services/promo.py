"""The promo video sent once after the language choice, and what follows when it ends.

Put the videos in bot/assets as promo_uz.mp4 and promo_ru.mp4 (optional covers promo_uz_cover.jpg,
promo_ru_cover.jpg). Without them nothing is sent and the user goes straight on. Telegram does not tell a bot when
a video has been watched, so the next step comes by itself when the video would end (its length + a moment), or
right away if the user presses "Continue" under the video. Each video is uploaded once; after that Telegram's file
id is reused (table media_cache, keyed by the file's size, so a replaced video is uploaded again).
"""
import asyncio
import logging
import struct
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import async_sessionmaker

from bot.db import repo
from bot.db.models import MediaCache, utcnow
from bot.texts import t

log = logging.getLogger(__name__)

ASSETS = Path(__file__).resolve().parents[1] / "assets"
# language -> (video, cover picture)
VIDEOS = {"uz": ("promo_uz.mp4", "promo_uz_cover.jpg"), "ru": ("promo_ru.mp4", "promo_ru_cover.jpg")}
WIDTH, HEIGHT = 1080, 1920
CONTINUE = "promo:next"
AFTER_VIDEO = 2.0  # seconds after the video would end

_timers: dict[int, asyncio.Task] = {}


def keyboard(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t(lang, "BTN_CONTINUE"), callback_data=CONTINUE)]])


def mp4_seconds(path: Path) -> int:
    """The length of an MP4 video, from its "mvhd" box (0 if it can't be read)."""
    try:
        data = path.read_bytes()
    except OSError:
        return 0
    at = data.find(b"mvhd")
    if at < 4 or len(data) < at + 32:
        return 0
    version = data[at + 4]
    if version == 1:
        timescale, duration = struct.unpack(">IQ", data[at + 24:at + 36])
    else:
        timescale, duration = struct.unpack(">II", data[at + 16:at + 24])
    return round(duration / timescale) if timescale else 0


def mp4_size(path: Path) -> tuple[int, int] | None:
    """Width and height of an MP4 video, from its first "tkhd" box with a picture (None if it can't be read)."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    at = data.find(b"tkhd")
    while at >= 4:
        start = at + 4 + (88 if data[at + 4] == 1 else 76)  # width/height follow the matrix, 16.16 fixed point
        if len(data) < start + 8:
            return None
        width, height = (v >> 16 for v in struct.unpack(">II", data[start:start + 8]))
        if width and height:
            return width, height
        at = data.find(b"tkhd", at + 4)
    return None


def video_path(lang: str) -> Path | None:
    path = ASSETS / VIDEOS[lang][0]
    return path if path.exists() else None


async def send_video(bot: Bot, sessionmaker: async_sessionmaker, chat_id: int, lang: str) -> int | None:
    """Send the video; returns its length in seconds (None if there is no video)."""
    path = video_path(lang)
    if path is None:
        return None
    cover = VIDEOS[lang][1]
    duration = mp4_seconds(path)
    key = f"promo_{lang}_{path.stat().st_size}"
    async with sessionmaker() as s:
        cached = await s.get(MediaCache, key)
        cached = (cached.file_id, cached.cover_file_id) if cached else None
    extra = dict(caption=t(lang, "PROMO_CAPTION"), reply_markup=keyboard(lang), width=WIDTH, height=HEIGHT,
                 duration=duration or None, supports_streaming=True)
    if cached:
        try:
            await bot.send_video(chat_id, cached[0], cover=cached[1], **extra)
            return duration
        except TelegramBadRequest as e:  # e.g. the bot token changed: upload again
            log.warning("Cached promo video refused, uploading again: %s", e)
    cover_path = ASSETS / cover
    message = await bot.send_video(
        chat_id, FSInputFile(path), cover=FSInputFile(cover_path) if cover_path.exists() else None, **extra
    )
    video = getattr(message, "video", None)
    if video is not None:
        async with sessionmaker() as s:
            row = await s.get(MediaCache, key) or MediaCache(key=key)
            row.file_id = video.file_id
            row.cover_file_id = video.cover[-1].file_id if video.cover else None
            s.add(row)
            await s.commit()
    return duration


async def start(bot: Bot, sessionmaker: async_sessionmaker, settings, user_id: int, lang: str) -> bool:
    """Send the video once and plan the next step for when it ends. False if there was no video to send."""
    if video_path(lang) is None:
        return False
    async with sessionmaker() as s:
        user = await repo.get_user(s, user_id)
        if user is not None:
            user.promo_sent_at = utcnow()
        await s.commit()
    try:
        seconds = await send_video(bot, sessionmaker, user_id, lang)
    except TelegramAPIError as e:
        log.warning("Could not send the promo video to %s: %s", user_id, e)
        seconds = None
    if seconds is not None:
        cancel(user_id)
        _timers[user_id] = asyncio.create_task(_next_later(bot, sessionmaker, settings, user_id, seconds + AFTER_VIDEO))
    return seconds is not None


def cancel(user_id: int) -> None:
    task = _timers.pop(user_id, None)
    if task is not None and task is not asyncio.current_task():
        task.cancel()


async def _next_later(bot: Bot, sessionmaker: async_sessionmaker, settings, user_id: int, delay: float) -> None:
    from bot import flow

    try:
        await asyncio.sleep(delay)
        _timers.pop(user_id, None)
        await flow.after_video(bot, sessionmaker, settings, user_id)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("Next step after the video failed for %s", user_id)
