from datetime import datetime, time, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from PIL import Image

from autopost.config import Config
from autopost.db import DB

TZ = ZoneInfo("Asia/Tashkent")


def local(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=TZ).astimezone(timezone.utc)


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


class FakeNotifier:
    def __init__(self):
        self.asks, self.marks, self.says, self.sent, self.edits = [], [], [], [], []
        self._mid = 100

    async def ask_approval(self, post, text, buttons):
        self._mid += 1
        self.asks.append((post.id, text, buttons))
        return self._mid

    async def mark(self, post, text, buttons=None):
        self.marks.append((post.id, text, buttons))
        return post.tg_message_id

    async def say(self, text, buttons=None):
        self.says.append(text)

    async def send(self, text, buttons=None):
        self._mid += 1
        self.sent.append((self._mid, text, buttons))
        return self._mid

    async def edit(self, mid, text, buttons=None):
        self.edits.append((mid, text, buttons))
        return mid


class FakeIG:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    async def publish_post(self, kind, items, caption):
        self.calls.append((kind, items, caption))
        if self.fail:
            raise RuntimeError("test xatosi")
        return f"ig{len(self.calls)}", f"https://www.instagram.com/p/x{len(self.calls)}/"

    async def refresh_token(self, token):
        return token + "-new", 5184000


@pytest.fixture
def cfg(tmp_path):
    return Config(
        bot_token="t", owner_id=1, ig_user_id="178", ig_access_token="tok", ig_api_version="v25.0",
        public_base_url="https://post.example.uz", web_host="127.0.0.1", web_port=0,
        data_dir=tmp_path / "data", tz=TZ, slots=[time(9), time(14), time(19)],
        approval_lead_minutes=60, late_minutes=120, dry_run=False,
    )


@pytest.fixture
def db(cfg):
    return DB(cfg.db_path)


def make_image(path: Path, size=(1080, 1350), mode="RGBA") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new(mode, size, (200, 50, 50, 255) if mode == "RGBA" else (200, 50, 50)).save(path)
    return path
