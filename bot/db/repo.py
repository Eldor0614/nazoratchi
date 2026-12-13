"""Database access. Callers own the transaction (commit) unless noted."""
from datetime import datetime

from sqlalchemy import and_, case, delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from bot.db.models import BusinessConnection, FileCheck, Group, User, utcnow


# ---- users ---------------------------------------------------------------------


async def upsert_user(
    s: AsyncSession,
    user_id: int,
    username: str | None,
    first_name: str | None,
    lang: str | None,
    *,
    last_name: str | None = None,
    is_premium: bool | None = None,
) -> User:
    """Create or refresh a user from Telegram's profile data and mark them as seen now."""
    user = await s.get(User, user_id)
    if user is None:
        user = User(id=user_id)
        s.add(user)
    user.username = username
    user.first_name = first_name
    user.last_name = last_name
    user.language_code = lang
    user.is_premium = bool(is_premium)
    user.last_seen_at = utcnow()
    return user


async def set_lang(s: AsyncSession, user_id: int, lang: str) -> None:
    user = await s.get(User, user_id)
    if user is None:
        user = User(id=user_id)
        s.add(user)
    user.lang = lang


async def mark_onboarded(s: AsyncSession, user_id: int) -> None:
    user = await s.get(User, user_id)
    if user is not None and user.onboarded_at is None:
        user.onboarded_at = utcnow()


async def set_age_range(s: AsyncSession, user_id: int, age_range: str | None) -> None:
    """Save the user's answer to the age question (None: skipped)."""
    user = await s.get(User, user_id)
    if user is not None:
        user.age_range = age_range


async def set_birthdate(s: AsyncSession, user_id: int, day: int, month: int, year: int | None) -> None:
    user = await s.get(User, user_id)
    if user is not None:
        user.birth_day, user.birth_month, user.birth_year = day, month, year


async def set_source_once(s: AsyncSession, user_id: int, source: str) -> None:
    """Remember the first source a user came from; later links don't overwrite it."""
    user = await s.get(User, user_id)
    if user is not None and not user.source:
        user.source = source


async def get_user(s: AsyncSession, user_id: int) -> User | None:
    return await s.get(User, user_id)


async def take_free_check(s: AsyncSession, user_id: int, month: str, free: int) -> int | None:
    """Use one of the user's free checks of this month. Returns how many are used now, or None if none was left.

    One UPDATE, so two files sent at the same moment can't both take the last check."""
    if free <= 0:
        return None
    res = await s.execute(
        update(User)
        .where(
            User.id == user_id,
            or_(User.checks_month.is_(None), User.checks_month != month, User.checks_used < free),
        )
        .values(
            checks_used=case((User.checks_month == month, User.checks_used + 1), else_=1),
            checks_month=month,
        )
        .execution_options(synchronize_session=False)
    )
    if not res.rowcount:
        return None
    return await s.scalar(select(User.checks_used).where(User.id == user_id))


def free_checks_used(user: User | None, month: str) -> int:
    return user.checks_used if user is not None and user.checks_month == month else 0


async def count_check(s: AsyncSession, user_id: int, warned: bool) -> None:
    """One more file or link checked for the user (and one more danger found, if warned)."""
    await s.execute(
        update(User)
        .where(User.id == user_id)
        .values(checked_count=User.checked_count + 1, warned_count=User.warned_count + int(warned))
        .execution_options(synchronize_session=False)
    )


async def mark_pin_asked(s: AsyncSession, user_id: int) -> bool:
    """True the first time only: the request to pin the bot's chat is sent once."""
    res = await s.execute(
        update(User)
        .where(User.id == user_id, User.pin_asked_at.is_(None))
        .values(pin_asked_at=utcnow())
        .execution_options(synchronize_session=False)
    )
    return bool(res.rowcount)


# ---- business connections ---------------------------------------------------


async def upsert_connection(
    s: AsyncSession,
    connection_id: str,
    user_id: int,
    user_chat_id: int,
    is_enabled: bool,
    can_reply: bool,
) -> tuple[BusinessConnection, bool]:
    """Returns the connection and whether it was enabled before this update."""
    conn = await s.get(BusinessConnection, connection_id)
    was_enabled = bool(conn and conn.is_enabled)
    if conn is None:
        conn = BusinessConnection(id=connection_id)
        s.add(conn)
    conn.user_id = user_id
    conn.user_chat_id = user_chat_id
    conn.is_enabled = is_enabled
    conn.can_reply = can_reply
    return conn, was_enabled


async def get_connection(s: AsyncSession, connection_id: str) -> BusinessConnection | None:
    return await s.get(BusinessConnection, connection_id)


async def get_active_connection_for_user(s: AsyncSession, user_id: int) -> BusinessConnection | None:
    res = await s.execute(
        select(BusinessConnection)
        .where(BusinessConnection.user_id == user_id, BusinessConnection.is_enabled.is_(True))
        .order_by(BusinessConnection.updated_at.desc())
    )
    return res.scalars().first()


# ---- antivirus verdicts ---------------------------------------------------------------


async def get_file_check(s: AsyncSession, file_unique_id: str, clean_since: datetime,
                         threat_since: datetime) -> FileCheck | None:
    """A verdict that is still fresh: clean results are trusted for a short time (the antivirus gets new
    signatures every day), threats for longer."""
    check = await s.get(FileCheck, file_unique_id)
    if check is None:
        return None
    since = threat_since if check.kind else clean_since
    checked_at = check.checked_at if check.checked_at.tzinfo else check.checked_at.replace(tzinfo=since.tzinfo)
    return check if checked_at >= since else None


async def save_file_check(s: AsyncSession, file_unique_id: str, kind: str | None, note: str | None) -> None:
    check = await s.get(FileCheck, file_unique_id)
    if check is None:
        check = FileCheck(file_unique_id=file_unique_id)
        s.add(check)
    check.kind, check.note, check.checked_at = kind, (note or None) and note[:128], utcnow()


async def purge_file_checks(s: AsyncSession, clean_before: datetime, threat_before: datetime) -> int:
    res = await s.execute(
        delete(FileCheck).where(
            or_(
                and_(FileCheck.kind.is_(None), FileCheck.checked_at < clean_before),
                FileCheck.checked_at < threat_before,
            )
        )
    )
    return res.rowcount or 0


# ---- groups --------------------------------------------------------------------------------


async def get_group(s: AsyncSession, chat_id: int) -> Group | None:
    return await s.get(Group, chat_id)


async def save_group(
    s: AsyncSession, chat_id: int, title: str | None, *, added_by: int | None = None, lang: str | None = None,
    is_admin: bool, active: bool,
) -> tuple[Group, bool]:
    """Create or update a group. Returns the group and whether it was new (or back after being removed)."""
    group = await s.get(Group, chat_id)
    joined = group is None or not group.active
    if group is None:
        group = Group(chat_id=chat_id, checked=0, warned=0)
        s.add(group)
    if joined:
        group.added_at = utcnow()
        if added_by is not None:
            group.added_by, group.lang = added_by, lang
    group.title = (title or "")[:256] or None
    group.is_admin, group.active = is_admin, active
    return group, joined


async def move_group(s: AsyncSession, old_id: int, new_id: int) -> None:
    """A group became a supergroup: Telegram gave it a new id."""
    group = await s.get(Group, old_id)
    if group is None or await s.get(Group, new_id) is not None:
        return
    await s.execute(update(Group).where(Group.chat_id == old_id).values(chat_id=new_id))


async def count_group_check(s: AsyncSession, chat_id: int, warned: bool) -> None:
    await s.execute(
        update(Group)
        .where(Group.chat_id == chat_id)
        .values(checked=Group.checked + 1, warned=Group.warned + int(warned))
        .execution_options(synchronize_session=False)
    )


async def groups_of(s: AsyncSession, user_id: int) -> list[Group]:
    res = await s.execute(
        select(Group).where(Group.added_by == user_id, Group.active.is_(True)).order_by(Group.added_at)
    )
    return list(res.scalars())
