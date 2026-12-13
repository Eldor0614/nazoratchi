"""The connect instructions: which device, "no such section" (old Telegram), another device."""
from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import async_sessionmaker

from bot import guide, panel
from bot.db import repo
from bot.lang import lang_for

router = Router(name="guide")


@router.callback_query(F.data.startswith(guide.DEVICE_PREFIX))
async def on_device(cb: CallbackQuery, bot: Bot, sessionmaker: async_sessionmaker, settings) -> None:
    u = cb.from_user
    platform = cb.data.removeprefix(guide.DEVICE_PREFIX)
    await cb.answer()
    if platform not in guide.PLATFORMS:
        return
    async with sessionmaker() as s:
        user = await repo.get_user(s, u.id)
        if user is None:
            return
        user.platform = platform
        await s.commit()
    lang = await lang_for(sessionmaker, u.id, u.language_code)
    await guide.send_video(bot, sessionmaker, u.id, platform, lang)
    await panel.send_guide(bot, sessionmaker, u.id, u.language_code, settings)


@router.callback_query(F.data == guide.OTHER_DEVICE)
async def on_other_device(cb: CallbackQuery, bot: Bot, sessionmaker: async_sessionmaker, settings) -> None:
    await cb.answer()
    async with sessionmaker() as s:
        user = await repo.get_user(s, cb.from_user.id)
        if user is not None:
            user.platform = None
            await s.commit()
    await panel.send_guide(bot, sessionmaker, cb.from_user.id, cb.from_user.language_code, settings)


@router.callback_query(F.data == guide.NO_SECTION)
async def on_no_section(cb: CallbackQuery, bot: Bot, sessionmaker: async_sessionmaker) -> None:
    u = cb.from_user
    await cb.answer()
    async with sessionmaker() as s:
        user = await repo.get_user(s, u.id)
    platform = user.platform if user else None
    code = (user.language_code if user else None) or u.language_code
    lang = await lang_for(sessionmaker, u.id, u.language_code)
    await bot.send_message(u.id, guide.no_section_text(lang, platform, code),
                           reply_markup=guide.update_keyboard(lang, platform))
