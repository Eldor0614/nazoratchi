import asyncio
import io
import os
import struct
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from aiogram.types import Message

from bot.db import Base, make_engine, make_sessionmaker
from bot.db import repo
from bot.services.antivirus import Clamd
from bot.services.connections import ConnInfo
from bot.services.inspector import Inspector

OWNER_ID = 111
OWNER_CHAT = 111
CONTACT_ID = 222
CONN_ID = "conn-1"
GROUP_ID = -100500
TZ = "Asia/Tashkent"


@pytest.fixture(autouse=True)
def no_videos(monkeypatch, tmp_path_factory):
    """Tests run as if bot/assets had no videos (the real promo and guide videos ship in it); tests about videos
    point ASSETS at their own files."""
    from bot import guide
    from bot.services import promo

    empty = tmp_path_factory.mktemp("assets")
    monkeypatch.setattr(promo, "ASSETS", empty)
    monkeypatch.setattr(guide, "ASSETS", empty)


@pytest.fixture
async def sessionmaker(tmp_path):
    # Set TEST_DATABASE_URL to run against real PostgreSQL; defaults to SQLite.
    url = os.environ.get("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{tmp_path}/test.db"
    engine = make_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    sm = make_sessionmaker(engine)
    async with sm() as s:
        await repo.upsert_user(s, OWNER_ID, "owner", "Owner", "uz")
        await repo.upsert_connection(s, CONN_ID, OWNER_ID, OWNER_CHAT, True, True)
        await s.commit()
    yield sm
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await engine.dispose()


class FakeBot:
    """Records calls instead of talking to Telegram. Every send returns a new message id."""

    def __init__(self):
        self.calls: list[tuple[str, tuple, dict]] = []
        self.fail: dict[str, Exception] = {}  # file_id or str(chat_id) -> error to raise
        self.files: dict[str, bytes] = {}  # file_id -> content, for downloads
        self.downloads: list[str] = []
        self._next_id = 1000

    async def download(self, file_id, destination=None, timeout=30, **_):
        if file_id in self.fail:
            error = self.fail[file_id]
            raise error() if isinstance(error, type) else error
        self.downloads.append(file_id)
        return io.BytesIO(self.files.get(file_id, b"plain file"))

    async def fetch(self, file_id):
        """Inspector's download: the file's bytes."""
        return (await self.download(file_id)).getvalue()

    def _check(self, args, kwargs):
        keys = [str(a) for a in args] + [str(v) for v in kwargs.values()]
        for key in keys:
            if key in self.fail:
                raise self.fail[key]

    def __getattr__(self, name):
        if not (name.startswith("send_") or name == "copy_message"):
            raise AttributeError(name)

        async def call(*args, **kwargs):
            self._check(args, kwargs)
            self.calls.append((name, args, kwargs))
            self._next_id += 1
            return SimpleNamespace(message_id=self._next_id)

        return call

    def sent(self, name=None, chat=None):
        return [c for c in self.calls if (name is None or c[0] == name) and (chat is None or c[1][0] == chat)]


@pytest.fixture
def bot():
    return FakeBot()


class FakeClamd:
    """Speaks clamd's INSTREAM protocol on a local port, like the real antivirus container."""

    def __init__(self):
        self.scanned: list[bytes] = []
        self.server = None
        self.port = None

    @staticmethod
    def verdict(data: bytes) -> str:
        if b"VIRUS" in data:
            return "stream: Test.Virus.UNOFFICIAL FOUND"
        if b"LOCKED" in data:
            return "stream: Heuristics.Encrypted.Zip FOUND"
        return "stream: OK"

    async def start(self):
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()

    async def _serve(self, reader, writer):
        command = await reader.readuntil(b"\0")
        if command == b"zPING\0":
            writer.write(b"PONG\0")
        else:
            data = b""
            while True:
                (size,) = struct.unpack("!L", await reader.readexactly(4))
                if not size:
                    break
                data += await reader.readexactly(size)
            self.scanned.append(data)
            writer.write(self.verdict(data).encode() + b"\0")
        await writer.drain()
        writer.close()


@pytest.fixture
async def clamd_server():
    server = FakeClamd()
    await server.start()
    yield server
    await server.stop()


@pytest.fixture
def inspector(bot, sessionmaker, clamd_server):
    """Checks files with the fake antivirus; files come from bot.files; no waiting between tries."""
    return Inspector(bot, sessionmaker, Clamd("127.0.0.1", clamd_server.port, timeout=5), download=bot.fetch,
                     quick=(0,), patient=(0, 0))


@pytest.fixture
def rules_only(bot, sessionmaker):
    """No antivirus: files are checked by name."""
    return Inspector(bot, sessionmaker, None, download=bot.fetch)


@pytest.fixture
def conn():
    return ConnInfo(CONN_ID, OWNER_ID, OWNER_CHAT, True)


def make_message(message_id: int, sender_id: int = CONTACT_ID, **fields) -> Message:
    data = {
        "message_id": message_id,
        "date": datetime(2026, 12, 6, 5, 0, tzinfo=timezone.utc),
        "chat": {"id": CONTACT_ID, "type": "private", "first_name": "Ali", "username": "ali"},
        "from": {"id": sender_id, "is_bot": False, "first_name": "Ali", "last_name": "Valiyev", "username": "ali"},
        "business_connection_id": CONN_ID,
    }
    data.update(fields)
    return Message.model_validate(data)
