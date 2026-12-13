"""What the user sees next, wherever they are: language → (video) → welcome → panel.

Nothing is asked twice. The first /start asks the language; then a promo video plays once if there is one in
bot/assets. Then the user sees, once, how their data is kept (privacy note) and one optional question (age). From
then on /start goes straight to the panel. Checking a file needs none of this: anyone can send one right away.

The plans are shown when the user asks for automatic protection (or a group's), when the free checks of the month
run out, and when a file or link arrives in a connected account without a subscription.
"""
from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import User as TgUser
from sqlalchemy.ext.asyncio import async_sessionmaker

from bot import guide, keyboards, panel, texts
from bot.db import repo
from bot.services import billing, promo
from bot.texts import t


async def show_home(bot: Bot, sessionmaker: async_sessionmaker, settings, tg_user: TgUser) -> None:
    async with sessionmaker() as s:
        user = await repo.get_user(s, tg_user.id)
    if user is None or user.lang is None:
        await bot.send_message(tg_user.id, texts.CHOOSE_LANG, reply_markup=keyboards.language_chooser())
        return
    lang = texts.user_lang(user, tg_user.language_code)
    if user.promo_sent_at is None and await promo.start(bot, sessionmaker, settings, user.id, lang):
        return
    await welcome_or_panel(bot, sessionmaker, settings, tg_user.id, tg_user.language_code)


async def after_video(bot: Bot, sessionmaker: async_sessionmaker, settings, user_id: int) -> None:
    """The promo video has ended: the welcome follows (unless the user already went on)."""
    async with sessionmaker() as s:
        user = await repo.get_user(s, user_id)
    if user is not None and user.onboarded_at is None:
        await welcome_or_panel(bot, sessionmaker, settings, user_id)


async def welcome_or_panel(bot: Bot, sessionmaker: async_sessionmaker, settings, user_id: int,
                      fallback_code: str | None = None) -> None:
    """The one-time welcome (privacy note, age question), else the panel."""
    async with sessionmaker() as s:
        user = await repo.get_user(s, user_id)
        welcome = user is not None and user.onboarded_at is None
        # No need to ask if Telegram shows the birthday or the user answered before.
        ask_age = welcome and user.age is None and user.age_range is None
        if welcome:
            await repo.mark_onboarded(s, user_id)
            await s.commit()
    lang = texts.user_lang(user, fallback_code)
    if welcome:
        await bot.send_message(user_id, t(lang, "PRIVACY"))
    if ask_age:
        await bot.send_message(user_id, t(lang, "ASK_AGE"), reply_markup=keyboards.age_chooser(lang))
        return  # the panel follows the answer
    await panel.send(bot, sessionmaker, user_id, fallback_code=fallback_code, settings=settings)


async def turn_on_auto(bot: Bot, sessionmaker: async_sessionmaker, settings, user_id: int,
                       fallback_code: str | None = None) -> None:
    """"Turn on automatic protection": the plans without a subscription, how to connect with one, the status
    card if the account is already connected."""
    async with sessionmaker() as s:
        user = await repo.get_user(s, user_id)
        conn = await repo.get_active_connection_for_user(s, user_id)
    if not billing.has_access(user, settings):
        kind = billing.FIRST if user is None or user.paid_until is None else billing.ENDED
        await billing.send_offer(bot, sessionmaker, settings, user_id, kind, fallback_code)
    elif conn is None:
        await panel.send_guide(bot, sessionmaker, user_id, fallback_code, settings)
    else:
        await panel.send(bot, sessionmaker, user_id, fallback_code=fallback_code, settings=settings)
        await ask_to_pin(bot, sessionmaker, user_id)


async def after_paid(bot: Bot, sessionmaker: async_sessionmaker, settings, user_id: int) -> None:
    """Protection was just paid for (or given for free): on to connecting, or the status card if connected."""
    async with sessionmaker() as s:
        user = await repo.get_user(s, user_id)
    if user is not None and user.onboarded_at is None and user.lang is not None:
        await welcome_or_panel(bot, sessionmaker, settings, user_id)
        return
    await turn_on_auto(bot, sessionmaker, settings, user_id)


async def ask_to_pin(bot: Bot, sessionmaker: async_sessionmaker, user_id: int) -> None:
    """Once, when automatic protection starts: pin the bot's chat so its warnings don't get lost among other
    chats."""
    async with sessionmaker() as s:
        first = await repo.mark_pin_asked(s, user_id)
        await s.commit()
        user = await repo.get_user(s, user_id) if first else None
    if not first:
        return
    lang = texts.user_lang(user)
    pin = texts.tg_menu(user.language_code if user else None)["pin"]
    platform = guide.platform_of(user)
    platforms = [platform] if platform else list(guide.PLATFORMS)
    how = "\n".join(t(lang, guide.PIN_STEPS[p], pin=pin) for p in platforms)
    try:
        await bot.send_message(user_id, t(lang, "PIN_ASK", how=how), reply_markup=keyboards.pin_done(lang))
    except TelegramAPIError:
        pass  # the user can't be reached; nothing else depends on this
