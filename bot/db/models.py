from datetime import datetime, timezone

from sqlalchemy import (
    false,
    true,
    BigInteger,
    Boolean,
    DateTime,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# BIGINT on PostgreSQL, INTEGER on SQLite (so autoincrement works in tests).
BigID = BigInteger().with_variant(Integer, "sqlite")

def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class User(Base):
    """A Telegram user who has started the bot."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    username: Mapped[str | None] = mapped_column(String(64))
    first_name: Mapped[str | None] = mapped_column(String(128))
    last_name: Mapped[str | None] = mapped_column(String(128))
    language_code: Mapped[str | None] = mapped_column(String(16))
    # The bot language the user chose ("uz" or "ru"); empty until they choose.
    lang: Mapped[str | None] = mapped_column(String(8))
    # Which Telegram app the user said they use ("android", "ios", "desktop"): picks the connect instructions.
    platform: Mapped[str | None] = mapped_column(String(8))
    # What the connect guide mini app saw: Telegram's platform name ("android", "ios", "tdesktop", ...) and the
    # Bot API version the app supports (tells how old the app is).
    tg_platform: Mapped[str | None] = mapped_column(String(16))
    tg_version: Mapped[str | None] = mapped_column(String(16))
    is_premium: Mapped[bool | None] = mapped_column(Boolean)
    # Birthday, only if the user lets everyone see it in Telegram. The year is optional there.
    birth_day: Mapped[int | None] = mapped_column(SmallInteger)
    birth_month: Mapped[int | None] = mapped_column(SmallInteger)
    birth_year: Mapped[int | None] = mapped_column(SmallInteger)
    # Age range the user picked when asked once ("u18", "18-24", ...); empty if skipped or not asked.
    age_range: Mapped[str | None] = mapped_column(String(8))
    # When the one-time welcome (privacy note and age question) was shown, so it is never repeated.
    onboarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Where the user came from: the start parameter of the first t.me/<bot>?start=<source> link.
    source: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The promo video after the language choice, and the offer with the plans that follows it.
    promo_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    offer_shown_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Protection is on until this moment (paid plans add up).
    paid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The paid_until value the user was already reminded about / told has ended (each is said once).
    reminded_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Last time a user without a subscription was told that a file or link arrived unchecked.
    nudged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Free for good, given by an admin with /free (family, friends). Works like FREE_USER_IDS in .env.
    free: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # Free checks (files and links sent to the bot) used in the month checks_month ("2026-12", Tashkent time).
    checks_month: Mapped[str | None] = mapped_column(String(7))
    checks_used: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Everything checked for this user (sent to the bot, or arriving in their chats) and the dangers found.
    checked_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    warned_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # When the user was asked, once, to pin the bot's chat so that warnings don't get lost among other chats.
    pin_asked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def age(self) -> int | None:
        if not (self.birth_year and self.birth_month and self.birth_day):
            return None
        today = utcnow().date()
        before_birthday = (today.month, today.day) < (self.birth_month, self.birth_day)
        return today.year - self.birth_year - before_birthday


class BusinessConnection(Base):
    """A Telegram account connected to the bot via Settings > Telegram Business > Chatbots."""

    __tablename__ = "business_connections"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    user_chat_id: Mapped[int] = mapped_column(BigInteger)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    can_reply: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


# Order.status
ORDER_NEW = "new"  # created when the user picked a plan; nobody has started paying
ORDER_PENDING = "pending"  # a payment system reserved the money (Payme CreateTransaction / Click Prepare)
ORDER_PAID = "paid"
ORDER_CANCELLED = "cancelled"  # cancelled before the money was taken
ORDER_REFUNDED = "refunded"  # money returned after payment; the days were taken back


class Order(Base):
    """One plan the user decided to buy, and its payment through Payme or Click."""

    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("provider", "ext_id", name="uq_order_ext"),)

    id: Mapped[int] = mapped_column(BigID, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    plan: Mapped[str] = mapped_column(String(8))
    amount: Mapped[int] = mapped_column(Integer)  # so'm
    days: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default=ORDER_NEW)
    provider: Mapped[str | None] = mapped_column(String(8))  # "payme" or "click", once paying started
    ext_id: Mapped[str | None] = mapped_column(String(64))  # Payme transaction id / Click click_trans_id
    ext_time: Mapped[int | None] = mapped_column(BigInteger)  # Payme: its "time" of CreateTransaction, ms
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_reason: Mapped[int | None] = mapped_column(Integer)


class FileCheck(Base):
    """What the antivirus said about a file, so the same file (forwarded around) is not downloaded again.

    Only Telegram's id of the file's content and the verdict are kept: never the file, its name or who sent it.
    """

    __tablename__ = "file_checks"

    file_unique_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    # The kind of threat (bot/services/threats.py) or empty when the file is clean.
    kind: Mapped[str | None] = mapped_column(String(16))
    # What was found: the virus name, or the name of the app packed in a zip.
    note: Mapped[str | None] = mapped_column(String(128))
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class Group(Base):
    """A group the bot was added to. The person who added it pays for its protection."""

    __tablename__ = "groups"

    chat_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    title: Mapped[str | None] = mapped_column(String(256))
    added_by: Mapped[int | None] = mapped_column(BigInteger, index=True)
    lang: Mapped[str | None] = mapped_column(String(8))
    # The bot is an admin, so it sees every message even with group privacy on. It never deletes anything.
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    checked: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    warned: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Last time the group was told that protection is off (no subscription), at most once a day.
    nudged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class MediaCache(Base):
    """Telegram file ids of files the bot uploaded once (videos), so they are sent again instantly."""

    __tablename__ = "media_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    file_id: Mapped[str] = mapped_column(String(256))
    cover_file_id: Mapped[str | None] = mapped_column(String(256))
