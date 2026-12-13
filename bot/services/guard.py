"""Warn the owner when a contact sends a harmful file or link (see bot/services/threats.py).

In private chats the bot only warns, in the owner's own chat with the bot. It deletes nothing there and never
needs the right to delete messages. Groups are handled in bot/handlers/groups.py.
"""
import logging
import time

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import LinkPreviewOptions, Message
from sqlalchemy.ext.asyncio import async_sessionmaker

from bot import texts
from bot.db import repo
from bot.services.connections import ConnInfo
from bot.services.threats import Threat

log = logging.getLogger(__name__)

# One warning per chat, sender and kind of threat within this time: five .apk files in a row are one warning.
REPEAT_SECONDS = 120
_recent: dict[tuple, float] = {}  # key -> when it was last warned about


def first_time(*key) -> bool:
    """True unless the same warning (key) was given in the last REPEAT_SECONDS."""
    now = time.monotonic()
    for old in [old for old, at in _recent.items() if now - at > REPEAT_SECONDS]:
        del _recent[old]
    if key in _recent:
        return False
    _recent[key] = now
    return True


async def warn(
    bot: Bot, sessionmaker: async_sessionmaker, conn: ConnInfo, message: Message, threat: Threat
) -> bool:
    """Tell the owner about a harmful file or link in a message they just got. Returns whether a warning was
    sent (a repeat within a short time is not)."""
    if not first_time("owner", conn.user_id, message.chat.id, threat.kind):
        return False
    async with sessionmaker() as s:
        lang = texts.user_lang(await repo.get_user(s, conn.user_id))
    contact = texts.contact_label(message.chat.full_name, message.chat.username, lang)
    try:
        await bot.send_message(
            conn.user_chat_id,
            texts.threat_warning(threat.kind, threat.detail, lang, contact=contact),
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
    except TelegramAPIError:
        log.info("Could not warn owner %s about a %s", conn.user_id, threat.kind)
        return False
    log.info("Warned owner %s about a %s", conn.user_id, threat.kind)
    return True
