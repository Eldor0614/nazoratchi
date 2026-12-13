import asyncio
import contextlib
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError

from bot import texts
from bot.config import get_settings
from bot.db import make_engine, make_sessionmaker
from bot.handlers import build_router
from bot.handlers.start import bot_commands
from bot.services import subscriptions
from bot.services.antivirus import Clamd
from bot.services.connections import ConnectionCache
from bot.services.inspector import Inspector
from bot import web

log = logging.getLogger(__name__)


def _ours_to_replace(current: str, wanted: str) -> bool:
    """Empty, or written by an earlier version of the bot. Text written in @BotFather is left alone."""
    return current != wanted and (not current or current in texts.PREVIOUS_PROFILE_TEXTS)


async def setup_bot_profile(bot: Bot) -> None:
    """Command menu and "What can this bot do?" text: Uzbek by default, Russian for Russian-language apps."""
    for code, lang in ((None, texts.DEFAULT_LANG), ("ru", "ru")):
        extra = {"language_code": code} if code else {}
        try:
            await bot.set_my_commands(bot_commands(lang), **extra)
            wanted = texts.t(lang, "BOT_DESCRIPTION")
            if _ours_to_replace((await bot.get_my_description(**extra)).description, wanted):
                await bot.set_my_description(wanted, **extra)
            wanted = texts.t(lang, "BOT_SHORT_DESCRIPTION")
            if _ours_to_replace((await bot.get_my_short_description(**extra)).short_description, wanted):
                await bot.set_my_short_description(wanted, **extra)
        except TelegramAPIError as e:
            log.warning("Could not set the bot profile for %s: %s", lang, e)


async def log_group_privacy(bot: Bot) -> None:
    """In groups the bot sees files only when group privacy is off (or when it is an admin there)."""
    with contextlib.suppress(Exception):
        if (await bot.me()).can_read_all_group_messages:
            log.info("Groups: privacy off, the bot sees every file without admin rights")
        else:
            log.warning("Groups: privacy is ON, so the bot sees files in a group only as an admin. "
                        "Turn it off in @BotFather: /setprivacy -> Disable, then re-add the bot to groups")


async def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    engine = make_engine(settings.database_url)
    sessionmaker = make_sessionmaker(engine)

    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    clamd = Clamd(settings.clamav_host, settings.clamav_port) if settings.clamav_host else None
    inspector = Inspector(bot, sessionmaker, clamd, max_bytes=settings.scan_max_mb * 1024 * 1024)

    dp = Dispatcher()
    dp.include_router(build_router())

    await inspector.prepare()
    log.info("Antivirus: %s", f"{settings.clamav_host}:{settings.clamav_port}" if clamd else "off")
    tasks = [asyncio.create_task(inspector.run_forever())]
    runner = None
    if settings.paywall or settings.webapp_on:
        # Payme / Click report payments here; the connect guide mini app is served here.
        runner = await web.start(bot, sessionmaker, settings)
    if settings.paywall:  # reminders before a subscription ends
        tasks.append(asyncio.create_task(subscriptions.run_forever(bot, sessionmaker, settings)))
    log.info("Payments: %s", "on" if settings.paywall else "off (the bot is free)")
    log.info("Free checks a month without a subscription: %s", settings.free_checks if settings.paywall else "unlimited")
    log.info("Connect guide mini app: %s", settings.webapp_url("uz") if settings.webapp_on else "off (no PUBLIC_DOMAIN)")
    try:
        await setup_bot_profile(bot)
        await log_group_privacy(bot)
        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
            sessionmaker=sessionmaker,
            settings=settings,
            inspector=inspector,
            connections=ConnectionCache(),
        )
    finally:
        if runner is not None:
            await runner.cleanup()
        for t in tasks:
            t.cancel()
        for t in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await t
        await bot.session.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
