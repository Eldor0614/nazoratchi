"""Fast lookup of business connections, with a fallback to the database and Telegram."""
import logging
from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker

from bot.db import repo

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ConnInfo:
    id: str
    user_id: int
    user_chat_id: int
    is_enabled: bool


class ConnectionCache:
    def __init__(self) -> None:
        self._items: dict[str, ConnInfo] = {}

    def put(self, info: ConnInfo) -> None:
        self._items[info.id] = info

    async def get(self, bot: Bot, sessionmaker: async_sessionmaker, connection_id: str) -> ConnInfo | None:
        if connection_id in self._items:
            return self._items[connection_id]

        async with sessionmaker() as s:
            conn = await repo.get_connection(s, connection_id)
            if conn is None:
                # We missed the connection update (e.g. the bot was offline). Ask Telegram.
                try:
                    tg = await bot.get_business_connection(connection_id)
                except TelegramAPIError:
                    log.warning("Unknown business connection %s", connection_id, exc_info=True)
                    return None
                can_reply = tg.rights.can_reply if tg.rights else bool(tg.can_reply)
                conn, _ = await repo.upsert_connection(
                    s, tg.id, tg.user.id, tg.user_chat_id, tg.is_enabled, bool(can_reply)
                )
                await s.commit()
            info = ConnInfo(conn.id, conn.user_id, conn.user_chat_id, conn.is_enabled)
        self.put(info)
        return info
