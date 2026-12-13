"""Automatic protection: the bot connected to a user's account (Settings → My Account → Chat Automation) checks
every file and link contacts send them, and warns in the user's chat with the bot. It deletes nothing, keeps no
messages, and ignores the user's own messages."""
import logging

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BusinessConnection, Message
from sqlalchemy.ext.asyncio import async_sessionmaker

from bot import flow, panel, texts
from bot.db import repo
from bot.services import billing, guard
from bot.services.connections import ConnectionCache, ConnInfo
from bot.services.inspector import Inspector, has_file_or_link
from bot.texts import t

log = logging.getLogger(__name__)
router = Router(name="business")


@router.business_connection()
async def on_connection(
    event: BusinessConnection,
    bot: Bot,
    sessionmaker: async_sessionmaker,
    connections: ConnectionCache,
    settings,
) -> None:
    can_reply = event.rights.can_reply if event.rights else bool(event.can_reply)
    u = event.user
    async with sessionmaker() as s:
        user = await repo.upsert_user(
            s, u.id, u.username, u.first_name, u.language_code, last_name=u.last_name, is_premium=u.is_premium
        )
        lang = texts.user_lang(user)
        _, was_enabled = await repo.upsert_connection(
            s, event.id, u.id, event.user_chat_id, event.is_enabled, bool(can_reply)
        )
        await s.commit()
    connections.put(ConnInfo(event.id, u.id, event.user_chat_id, event.is_enabled))
    log.info("Business connection %s enabled=%s", event.id, event.is_enabled)

    if event.is_enabled == was_enabled:
        return
    try:
        if not event.is_enabled:
            await bot.send_message(event.user_chat_id, t(lang, "DISCONNECTED"))
        elif not billing.has_access(user, settings):
            # Connected without a subscription: nothing is checked until they pay, so show the plans.
            await bot.send_message(event.user_chat_id, t(lang, "CONNECTED_NO_SUB"))
            kind = billing.FIRST if user.paid_until is None else billing.ENDED
            await billing.send_offer(bot, sessionmaker, settings, u.id, kind)
        else:
            await bot.send_message(event.user_chat_id, t(lang, "CONNECTED"))
            await panel.send(bot, sessionmaker, u.id, event.user_chat_id, settings=settings)
            await flow.ask_to_pin(bot, sessionmaker, u.id)
    except TelegramAPIError:
        log.info("Could not message user %s (they may not have started the bot)", u.id)


async def _conn(bot: Bot, sessionmaker, connections: ConnectionCache, connection_id: str | None):
    if not connection_id:
        return None
    conn = await connections.get(bot, sessionmaker, connection_id)
    return conn if conn and conn.is_enabled else None


@router.business_message()
async def on_message(message: Message, bot: Bot, sessionmaker: async_sessionmaker, connections: ConnectionCache,
                     settings, inspector: Inspector) -> None:
    await _check(message, bot, sessionmaker, connections, settings, inspector)


@router.edited_business_message()
async def on_edited(message: Message, bot: Bot, sessionmaker: async_sessionmaker, connections: ConnectionCache,
                    settings, inspector: Inspector) -> None:
    await _check(message, bot, sessionmaker, connections, settings, inspector)


async def _check(message: Message, bot: Bot, sessionmaker, connections: ConnectionCache, settings,
                 inspector: Inspector) -> None:
    """Check a file or link a contact sent, and warn the owner if it is harmful."""
    if not has_file_or_link(message):
        return  # ordinary text, photos, stickers, voice messages: nothing to check
    conn = await _conn(bot, sessionmaker, connections, message.business_connection_id)
    if not conn or (message.from_user is not None and message.from_user.id == conn.user_id):
        return  # the owner's own messages are never checked
    if not await billing.allowed(sessionmaker, settings, conn.user_id):
        await billing.nudge(bot, sessionmaker, settings, conn.user_id)
        return
    verdict = await inspector.inspect(message, patient=True)
    async with sessionmaker() as s:
        await repo.count_check(s, conn.user_id, warned=verdict.threat is not None)
        await s.commit()
    if verdict.threat is not None:
        await guard.warn(bot, sessionmaker, conn, message, verdict.threat)
