"""Protecting groups.

The bot is added to a group with the panel's "Protect a group" button. It never deletes anything and asks for no
admin rights: it checks every file and link posted in the group and, when something is harmful, replies to that
message with a warning (for harmful files and fake Telegram sites it also asks the admins to remove it).

To see files in a group the bot needs group privacy turned off in @BotFather (/setprivacy -> Disable). With privacy
on, Telegram shows a bot only commands unless it is an admin, so the bot then asks to be made an admin, with no
rights needed. The person who added the bot pays for the group's protection with their subscription.
"""
import logging
from datetime import timedelta

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import ChatMemberUpdated, LinkPreviewOptions, Message
from sqlalchemy.ext.asyncio import async_sessionmaker

from bot import texts
from bot.db import repo
from bot.db.models import Group, User, utcnow
from bot.services import billing, guard
from bot.services.inspector import Inspector, file_or_link
from bot.texts import t

log = logging.getLogger(__name__)
router = Router(name="groups")
GROUP_TYPES = {"group", "supergroup"}
router.message.filter(F.chat.type.in_(GROUP_TYPES))
router.my_chat_member.filter(F.chat.type.in_(GROUP_TYPES))

NO_PREVIEW = LinkPreviewOptions(is_disabled=True)
NUDGE_EVERY = timedelta(hours=24)


def rights(member) -> tuple[bool, bool]:
    """(in the group, admin) for the bot's membership."""
    status = member.status
    present = status in ("creator", "administrator", "member") or (
        status == "restricted" and bool(getattr(member, "is_member", False)))
    return present, status in ("creator", "administrator")


async def reads_all(bot: Bot) -> bool:
    """Group privacy is off in @BotFather: the bot sees every group message without being an admin."""
    return bool(getattr(await bot.me(), "can_read_all_group_messages", False))


def _who(user: User | None, lang: str) -> str:
    if user is None:
        return t(lang, "UNKNOWN")
    name = " ".join(x for x in (user.first_name, user.last_name) if x)
    return texts.contact_label(name or None, user.username, lang)


def status_text(lang: str, sees: bool, access: bool, owner: User | None) -> str:
    parts = [t(lang, "GROUP_HELLO")]
    if not sees:
        parts.append(t(lang, "GROUP_NEED_ADMIN"))
    if not access:
        parts.append(t(lang, "GROUP_NO_SUB", who=_who(owner, lang)))
    return "\n\n".join(parts)


async def _say(bot: Bot, chat_id: int, text: str, **extra) -> None:
    try:
        await bot.send_message(chat_id, text, link_preview_options=NO_PREVIEW, **extra)
    except TelegramAPIError as e:
        log.info("Could not write in group %s: %s", chat_id, e)


@router.my_chat_member()
async def on_membership(event: ChatMemberUpdated, bot: Bot, sessionmaker: async_sessionmaker, settings) -> None:
    """The bot was added to a group, removed, or its rights changed."""
    chat, adder = event.chat, event.from_user
    present, admin = rights(event.new_chat_member)
    async with sessionmaker() as s:
        adder_user = await repo.get_user(s, adder.id)
        before = await repo.get_group(s, chat.id)
        was_admin = before.is_admin if before is not None and before.active else None
        group, joined = await repo.save_group(
            s, chat.id, chat.title, added_by=adder.id, lang=texts.user_lang(adder_user, adder.language_code),
            is_admin=admin, active=present,
        )
        lang = texts.pick_lang(group.lang, adder.language_code)
        owner = await repo.get_user(s, group.added_by) if group.added_by else None
        await s.commit()
    log.info("Group %s: present=%s admin=%s", chat.id, present, admin)
    if not present:
        return
    access = billing.has_access(owner, settings)
    everything = await reads_all(bot)
    if joined:
        await _say(bot, chat.id, status_text(lang, admin or everything, access, owner))
        await _tell_adder(bot, sessionmaker, settings, adder.id, chat.title or "", access)
    elif was_admin is not None and was_admin != admin and not everything:
        # Only matters while group privacy is on: as an admin the bot sees files, otherwise it doesn't.
        await _say(bot, chat.id, t(lang, "GROUP_READY" if admin else "GROUP_NEED_ADMIN"))


async def _tell_adder(bot: Bot, sessionmaker: async_sessionmaker, settings, user_id: int, title: str,
                      access: bool) -> None:
    async with sessionmaker() as s:
        user = await repo.get_user(s, user_id)
    if user is None:
        return  # never started the bot: can't write to them
    lang = texts.user_lang(user)
    try:
        await bot.send_message(user_id, t(lang, "GROUP_ADDED" if access else "GROUP_ADDED_NO_SUB",
                                          title=texts.escape(title)))
    except TelegramAPIError as e:
        log.info("Could not tell %s about the group: %s", user_id, e)
        return
    if not access:
        kind = billing.FIRST if user.paid_until is None else billing.ENDED
        await billing.send_offer(bot, sessionmaker, settings, user_id, kind)


@router.message(F.migrate_to_chat_id)
async def on_migrate(message: Message, sessionmaker: async_sessionmaker) -> None:
    """The group became a supergroup and got a new id."""
    async with sessionmaker() as s:
        await repo.move_group(s, message.chat.id, message.migrate_to_chat_id)
        await s.commit()


@router.message(Command("start", "help"))
async def on_group_start(message: Message, bot: Bot, sessionmaker: async_sessionmaker, settings) -> None:
    """/start in the group (Telegram sends it when the bot is added with the panel's button): what the bot does
    and what it still needs."""
    group, owner = await _group_and_owner(sessionmaker, message.chat.id)
    if group is None:
        return
    lang = texts.pick_lang(group.lang)
    sees = group.is_admin or await reads_all(bot)
    await _say(bot, message.chat.id, status_text(lang, sees, billing.has_access(owner, settings), owner))


async def _group_and_owner(sessionmaker: async_sessionmaker, chat_id: int) -> tuple[Group | None, User | None]:
    async with sessionmaker() as s:
        group = await repo.get_group(s, chat_id)
        owner = await repo.get_user(s, group.added_by) if group is not None and group.added_by else None
    if group is None or not group.active:
        return None, None
    return group, owner


@router.message(file_or_link)
async def on_group_message(message: Message, bot: Bot, sessionmaker: async_sessionmaker, settings,
                           inspector: Inspector) -> None:
    if message.from_user is not None and message.from_user.id == bot.id:
        return
    group, owner = await _group_and_owner(sessionmaker, message.chat.id)
    if group is None:
        return
    lang = texts.pick_lang(group.lang)
    if not billing.has_access(owner, settings):
        await _nudge(bot, sessionmaker, group, owner, lang)
        return
    verdict = await inspector.inspect(message, patient=True)
    threat = verdict.threat
    async with sessionmaker() as s:
        await repo.count_group_check(s, group.chat_id, warned=threat is not None)
        if threat is not None and group.added_by:
            await repo.count_check(s, group.added_by, warned=True)
        await s.commit()
    if threat is None:
        return
    sender = message.from_user
    sender_id = sender.id if sender else (message.sender_chat.id if message.sender_chat else 0)
    name = sender.full_name if sender else (message.sender_chat.title if message.sender_chat else None)
    contact = texts.contact_label(name, sender.username if sender else None, lang)
    if guard.first_time("group", group.chat_id, sender_id, threat.kind):
        try:
            await message.reply(texts.threat_warning(threat.kind, threat.detail, lang, contact=contact, group=True),
                                link_preview_options=NO_PREVIEW)
        except TelegramAPIError as e:
            log.info("Could not warn in group %s: %s", group.chat_id, e)


async def _nudge(bot: Bot, sessionmaker: async_sessionmaker, group: Group, owner: User | None, lang: str) -> None:
    """A file or link was posted but nobody pays for the group: say so in the group, at most once a day."""
    now = utcnow()
    async with sessionmaker() as s:
        row = await repo.get_group(s, group.chat_id)
        last = billing.aware(row.nudged_at) if row is not None else None
        if row is None or (last is not None and now - last < NUDGE_EVERY):
            return
        row.nudged_at = now
        await s.commit()
    await _say(bot, group.chat_id, t(lang, "GROUP_NO_SUB", who=_who(owner, lang)))
