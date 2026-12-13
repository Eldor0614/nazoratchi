"""Finding the language to talk to a user in."""
from sqlalchemy.ext.asyncio import async_sessionmaker

from bot import texts
from bot.db import repo


async def lang_for(sessionmaker: async_sessionmaker, user_id: int, fallback_code: str | None = None) -> str:
    async with sessionmaker() as s:
        user = await repo.get_user(s, user_id)
    return texts.user_lang(user, fallback_code)
