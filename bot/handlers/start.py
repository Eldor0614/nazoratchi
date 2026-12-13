"""The user's side of the bot: language choice, the one-time welcome, the main panel, /privacy, /help.

Nothing is asked twice. The first /start asks the language; right after it the user sees, once, how
their data is kept (privacy note) and one optional question (age). From then on /start goes straight to
the panel (see bot/panel.py): the home card, or the status card once automatic protection is on.
"""
import logging
import re

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import BotCommand, BotCommandScopeChat, CallbackQuery, Message, User
from sqlalchemy.ext.asyncio import async_sessionmaker

from bot import flow, keyboards, panel, texts
from bot.db import repo
from bot.lang import lang_for
from bot.texts import t

log = logging.getLogger(__name__)
router = Router(name="start")
router.message.filter(F.chat.type == "private")

SOURCE_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def bot_commands(lang: str) -> list[BotCommand]:
    return [
        BotCommand(command="start", description=t(lang, "CMD_START")),
        BotCommand(command="language", description=t(lang, "CMD_LANGUAGE")),
        BotCommand(command="privacy", description=t(lang, "CMD_PRIVACY")),
        BotCommand(command="plans", description=t(lang, "CMD_PLANS")),
        BotCommand(command="support", description=t(lang, "CMD_SUPPORT")),
        BotCommand(command="help", description=t(lang, "CMD_HELP")),
    ]


async def remember_user(sessionmaker: async_sessionmaker, u: User):
    async with sessionmaker() as s:
        user = await repo.upsert_user(
            s, u.id, u.username, u.first_name, u.language_code, last_name=u.last_name, is_premium=u.is_premium
        )
        await s.commit()
        return user


async def show_home(bot: Bot, sessionmaker: async_sessionmaker, settings, tg_user: User) -> None:
    await flow.show_home(bot, sessionmaker, settings, tg_user)


# ---- /start ---------------------------------------------------------------------


@router.message(CommandStart())
async def cmd_start(
    message: Message, bot: Bot, sessionmaker: async_sessionmaker, settings, command: CommandObject
) -> None:
    u = message.from_user
    await remember_user(sessionmaker, u)
    await _save_profile_extras(bot, sessionmaker, u.id, command.args)
    await show_home(bot, sessionmaker, settings, u)


@router.message(Command("status"))
async def cmd_status(message: Message, bot: Bot, sessionmaker: async_sessionmaker, settings) -> None:
    """Old name of the panel, kept for users who remember it."""
    await remember_user(sessionmaker, message.from_user)
    await show_home(bot, sessionmaker, settings, message.from_user)


async def _save_profile_extras(bot: Bot, sessionmaker: async_sessionmaker, user_id: int, args: str | None) -> None:
    """Birthday (only if the user made it visible) and the link the user came from."""
    birthdate = None
    try:
        birthdate = (await bot.get_chat(user_id)).birthdate
    except TelegramAPIError as e:
        log.info("Can't read profile of %s: %s", user_id, e)
    source = args if args and SOURCE_RE.match(args) else None
    if not (birthdate or source):
        return
    async with sessionmaker() as s:
        if birthdate:
            await repo.set_birthdate(s, user_id, birthdate.day, birthdate.month, birthdate.year)
        if source:
            await repo.set_source_once(s, user_id, source)
        await s.commit()


# ---- language and the one-time questions -------------------------------------------


@router.message(Command("language"))
async def cmd_language(message: Message) -> None:
    await message.answer(texts.CHOOSE_LANG, reply_markup=keyboards.language_chooser())


@router.callback_query(F.data.startswith(keyboards.LANG_PREFIX))
async def on_language(cb: CallbackQuery, bot: Bot, sessionmaker: async_sessionmaker, settings) -> None:
    lang = cb.data.removeprefix(keyboards.LANG_PREFIX)
    if lang not in texts.LANGS:
        await cb.answer()
        return
    u = cb.from_user
    async with sessionmaker() as s:
        if await repo.get_user(s, u.id) is None:
            await repo.upsert_user(
                s, u.id, u.username, u.first_name, u.language_code, last_name=u.last_name, is_premium=u.is_premium
            )
        await repo.set_lang(s, u.id, lang)
        await s.commit()
    await cb.answer()
    await _replace_buttons_with(cb, t(lang, "LANG_SET"))
    try:
        # The command menu in this chat follows the chosen language.
        await bot.set_my_commands(bot_commands(lang), scope=BotCommandScopeChat(chat_id=u.id))
    except TelegramAPIError as e:
        log.info("Could not set commands for %s: %s", u.id, e)
    await show_home(bot, sessionmaker, settings, u)


@router.callback_query(F.data.startswith(keyboards.AGE_PREFIX))
async def on_age(cb: CallbackQuery, bot: Bot, sessionmaker: async_sessionmaker, settings) -> None:
    code = cb.data.removeprefix(keyboards.AGE_PREFIX)
    if code != keyboards.AGE_SKIP and code not in texts.AGE_RANGES:
        await cb.answer()
        return
    u = cb.from_user
    async with sessionmaker() as s:
        await repo.set_age_range(s, u.id, None if code == keyboards.AGE_SKIP else code)
        await s.commit()
        user = await repo.get_user(s, u.id)
    lang = texts.user_lang(user, u.language_code)
    await cb.answer()
    await _replace_buttons_with(cb, t(lang, "AGE_SKIPPED" if code == keyboards.AGE_SKIP else "AGE_SAVED"))
    await panel.send(bot, sessionmaker, u.id, fallback_code=u.language_code, settings=settings)


async def _replace_buttons_with(cb: CallbackQuery, text: str) -> None:
    """Turn the question the user just answered into a short confirmation."""
    if isinstance(cb.message, Message):
        try:
            await cb.message.edit_text(text)
        except TelegramAPIError:
            pass  # the message can't be edited any more; what follows is what matters


# ---- panel buttons -------------------------------------------------------------


@router.callback_query(F.data == keyboards.PANEL_REFRESH)
async def on_refresh(cb: CallbackQuery, bot: Bot, sessionmaker: async_sessionmaker, settings) -> None:
    u = cb.from_user
    lang, state, text = await panel.build(bot, sessionmaker, u.id, u.language_code, settings)
    await cb.answer(t(lang, "REFRESHED"))
    if state != panel.READY or not isinstance(cb.message, Message):
        # Something changed (e.g. the account was disconnected), or the old card is gone: send a fresh panel.
        await panel.send(bot, sessionmaker, u.id, fallback_code=u.language_code, settings=settings)
        return
    me = await bot.me()
    try:
        await cb.message.edit_text(text, reply_markup=keyboards.panel_ready(lang, settings.paywall, me.username))
    except TelegramBadRequest:
        pass  # nothing changed since the last refresh


@router.callback_query(F.data == keyboards.PANEL_LANG)
async def on_panel_language(cb: CallbackQuery, bot: Bot) -> None:
    await cb.answer()
    await bot.send_message(cb.from_user.id, texts.CHOOSE_LANG, reply_markup=keyboards.language_chooser())


def help_text(lang: str, settings) -> str:
    """How the bot works, with the free checks and who to write to."""
    contact = settings.support_username.strip().lstrip("@")
    return t(lang, "HELP", free=settings.free_checks, support=f"@{contact}" if contact else "/support")


@router.callback_query(F.data == keyboards.PANEL_HELP)
async def on_panel_help(cb: CallbackQuery, bot: Bot, sessionmaker: async_sessionmaker, settings) -> None:
    await cb.answer()
    lang = await lang_for(sessionmaker, cb.from_user.id, cb.from_user.language_code)
    await bot.send_message(cb.from_user.id, help_text(lang, settings))


@router.callback_query(F.data == keyboards.PANEL_PRIVACY)
async def on_panel_privacy(cb: CallbackQuery, bot: Bot, sessionmaker: async_sessionmaker, settings) -> None:
    await cb.answer()
    lang = await lang_for(sessionmaker, cb.from_user.id, cb.from_user.language_code)
    await bot.send_message(cb.from_user.id, t(lang, "PRIVACY"))


@router.callback_query(F.data == keyboards.AUTO_ON)
async def on_auto(cb: CallbackQuery, bot: Bot, sessionmaker: async_sessionmaker, settings) -> None:
    """"Turn on automatic protection": the plans, or how to connect."""
    await cb.answer()
    await remember_user(sessionmaker, cb.from_user)
    await flow.turn_on_auto(bot, sessionmaker, settings, cb.from_user.id, cb.from_user.language_code)


@router.callback_query(F.data == keyboards.PINNED)
async def on_pinned(cb: CallbackQuery, sessionmaker: async_sessionmaker) -> None:
    await cb.answer()
    lang = await lang_for(sessionmaker, cb.from_user.id, cb.from_user.language_code)
    await _replace_buttons_with(cb, t(lang, "PINNED"))


@router.callback_query()
async def on_unknown_button(cb: CallbackQuery) -> None:
    """Buttons from older versions of the bot: stop the loading spinner."""
    await cb.answer()


# ---- /privacy, /help and fallbacks ------------------------------------------------


@router.message(Command("privacy"))
async def cmd_privacy(message: Message, sessionmaker: async_sessionmaker, settings) -> None:
    lang = await lang_for(sessionmaker, message.from_user.id, message.from_user.language_code)
    await message.answer(t(lang, "PRIVACY"))


@router.message(Command("help"))
async def cmd_help(message: Message, sessionmaker: async_sessionmaker, settings) -> None:
    lang = await lang_for(sessionmaker, message.from_user.id, message.from_user.language_code)
    await message.answer(help_text(lang, settings))


@router.message(F.text)
async def any_other_text(message: Message, bot: Bot, sessionmaker: async_sessionmaker, settings) -> None:
    """Anything else the user writes to the bot: answer like /start instead of staying silent."""
    await remember_user(sessionmaker, message.from_user)
    await show_home(bot, sessionmaker, settings, message.from_user)
