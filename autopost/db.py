"""SQLite navbat: postlar, ularning fayllari va kichik kalit-qiymat jadvali."""
from __future__ import annotations

import secrets
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

# Post holatlari
QUEUED = "queued"          # navbatda
PENDING = "pending"        # tasdiqlash so'ralgan
APPROVED = "approved"      # tasdiqlangan, vaqtini kutyapti
PUBLISHING = "publishing"  # Instagram'ga yuklanmoqda
PUBLISHED = "published"
FAILED = "failed"
DELETED = "deleted"

KINDS = ("IMAGE", "REELS", "CAROUSEL", "STORY")

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    caption TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'queued',
    position REAL NOT NULL,
    token TEXT NOT NULL,
    created_at TEXT NOT NULL,
    slot_at TEXT,
    approved_at TEXT,
    published_at TEXT,
    ig_media_id TEXT,
    permalink TEXT,
    error TEXT,
    tg_message_id INTEGER
);
CREATE TABLE IF NOT EXISTS media (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id INTEGER NOT NULL REFERENCES posts(id),
    idx INTEGER NOT NULL,
    path TEXT NOT NULL,
    kind TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ig_id TEXT NOT NULL UNIQUE,
    media_id TEXT NOT NULL,
    username TEXT,
    text TEXT,
    created_at TEXT,
    status TEXT NOT NULL,
    draft TEXT,
    tg_message_id INTEGER,
    reply_id TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS dms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ig_id TEXT NOT NULL UNIQUE,
    conv_id TEXT NOT NULL,
    sender_id TEXT,
    username TEXT,
    text TEXT,
    created_at TEXT,
    status TEXT NOT NULL,
    draft TEXT,
    tg_message_id INTEGER,
    reply_id TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def from_iso(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


@dataclass
class Media:
    id: int
    post_id: int
    idx: int
    path: str
    kind: str  # IMAGE yoki VIDEO

    @property
    def filename(self) -> str:
        return Path(self.path).name


@dataclass
class Post:
    id: int
    kind: str
    caption: str
    status: str
    position: float
    token: str
    created_at: datetime
    slot_at: datetime | None
    approved_at: datetime | None
    published_at: datetime | None
    ig_media_id: str | None
    permalink: str | None
    error: str | None
    tg_message_id: int | None
    media: list[Media] = field(default_factory=list)


class DB:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(comments)")}
        if "hidden" not in cols:
            self.conn.execute("ALTER TABLE comments ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0")
        self.conn.commit()

    # ---- kv ----
    def get(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set(self, key: str, value: str | None) -> None:
        self.conn.execute(
            "INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        self.conn.commit()

    # ---- posts ----
    def _row_to_post(self, row: sqlite3.Row) -> Post:
        media = [
            Media(r["id"], r["post_id"], r["idx"], r["path"], r["kind"])
            for r in self.conn.execute("SELECT * FROM media WHERE post_id=? ORDER BY idx", (row["id"],))
        ]
        return Post(
            id=row["id"], kind=row["kind"], caption=row["caption"], status=row["status"],
            position=row["position"], token=row["token"], created_at=from_iso(row["created_at"]),
            slot_at=from_iso(row["slot_at"]), approved_at=from_iso(row["approved_at"]),
            published_at=from_iso(row["published_at"]), ig_media_id=row["ig_media_id"],
            permalink=row["permalink"], error=row["error"], tg_message_id=row["tg_message_id"],
            media=media,
        )

    def add_post(self, kind: str, caption: str, files: list[tuple[str, str]]) -> Post:
        """files: [(path, 'IMAGE'|'VIDEO'), ...]"""
        if kind not in KINDS:
            raise ValueError(kind)
        row = self.conn.execute("SELECT COALESCE(MAX(position),0)+1 AS p FROM posts").fetchone()
        cur = self.conn.execute(
            "INSERT INTO posts(kind,caption,status,position,token,created_at) VALUES(?,?,?,?,?,?)",
            (kind, caption, QUEUED, row["p"], secrets.token_urlsafe(16), to_iso(utcnow())),
        )
        pid = cur.lastrowid
        for i, (path, mkind) in enumerate(files):
            self.conn.execute(
                "INSERT INTO media(post_id,idx,path,kind) VALUES(?,?,?,?)", (pid, i, path, mkind)
            )
        self.conn.commit()
        return self.get_post(pid)

    def set_media_path(self, media_id: int, path: str) -> None:
        self.conn.execute("UPDATE media SET path=? WHERE id=?", (path, media_id))
        self.conn.commit()

    def get_post(self, pid: int) -> Post | None:
        row = self.conn.execute("SELECT * FROM posts WHERE id=?", (pid,)).fetchone()
        return self._row_to_post(row) if row else None

    def get_by_token(self, token: str) -> Post | None:
        row = self.conn.execute("SELECT * FROM posts WHERE token=?", (token,)).fetchone()
        return self._row_to_post(row) if row else None

    def update(self, pid: int, **fields) -> None:
        if not fields:
            return
        cols, vals = [], []
        for k, v in fields.items():
            if isinstance(v, datetime):
                v = to_iso(v)
            cols.append(f"{k}=?")
            vals.append(v)
        vals.append(pid)
        self.conn.execute(f"UPDATE posts SET {', '.join(cols)} WHERE id=?", vals)
        self.conn.commit()

    def by_status(self, *statuses: str) -> list[Post]:
        q = ",".join("?" * len(statuses))
        rows = self.conn.execute(
            f"SELECT * FROM posts WHERE status IN ({q}) ORDER BY position, id", statuses
        ).fetchall()
        return [self._row_to_post(r) for r in rows]

    def queue(self) -> list[Post]:
        return self.by_status(QUEUED)

    def next_queued(self, exclude: set[int] | None = None) -> Post | None:
        for p in self.queue():
            if not exclude or p.id not in exclude:
                return p
        return None

    def move_to_end(self, pid: int) -> None:
        row = self.conn.execute("SELECT COALESCE(MAX(position),0)+1 AS p FROM posts").fetchone()
        self.update(pid, position=row["p"])

    def counts(self) -> dict[str, int]:
        return {r["status"]: r["n"] for r in self.conn.execute(
            "SELECT status, COUNT(*) AS n FROM posts GROUP BY status")}


@dataclass
class Comment:
    id: int
    ig_id: str
    media_id: str
    username: str
    text: str
    created_at: str
    status: str  # seen | asked | replied | skipped
    draft: str | None
    tg_message_id: int | None
    reply_id: str | None
    error: str | None
    hidden: int = 0


def _comment(row) -> Comment:
    return Comment(**{k: row[k] for k in row.keys()})


def comment_exists(db: DB, ig_id: str) -> bool:
    return db.conn.execute("SELECT 1 FROM comments WHERE ig_id=?", (ig_id,)).fetchone() is not None


def add_comment(db: DB, ig_id: str, media_id: str, username: str, text: str, created_at: str,
                status: str) -> Comment:
    cur = db.conn.execute(
        "INSERT INTO comments(ig_id,media_id,username,text,created_at,status) VALUES(?,?,?,?,?,?)",
        (ig_id, media_id, username, text, created_at, status))
    db.conn.commit()
    return get_comment(db, cur.lastrowid)


def get_comment(db: DB, cid: int) -> Comment | None:
    row = db.conn.execute("SELECT * FROM comments WHERE id=?", (cid,)).fetchone()
    return _comment(row) if row else None


def update_comment(db: DB, cid: int, **fields) -> None:
    cols = ", ".join(f"{k}=?" for k in fields)
    db.conn.execute(f"UPDATE comments SET {cols} WHERE id=?", (*fields.values(), cid))
    db.conn.commit()


def get_comment_by_ig(db: DB, ig_id: str) -> Comment | None:
    row = db.conn.execute("SELECT * FROM comments WHERE ig_id=?", (ig_id,)).fetchone()
    return _comment(row) if row else None


# ---- Direct xabarlar ----
@dataclass
class DM:
    id: int
    ig_id: str
    conv_id: str
    sender_id: str
    username: str
    text: str
    created_at: str
    status: str  # seen | asked | replied | skipped
    draft: str | None
    tg_message_id: int | None
    reply_id: str | None
    error: str | None


def _dm(row) -> DM:
    return DM(**{k: row[k] for k in row.keys()})


def dm_exists(db: DB, ig_id: str) -> bool:
    return db.conn.execute("SELECT 1 FROM dms WHERE ig_id=?", (ig_id,)).fetchone() is not None


def add_dm(db: DB, ig_id: str, conv_id: str, sender_id: str, username: str, text: str,
           created_at: str, status: str) -> DM:
    cur = db.conn.execute(
        "INSERT INTO dms(ig_id,conv_id,sender_id,username,text,created_at,status) VALUES(?,?,?,?,?,?,?)",
        (ig_id, conv_id, sender_id, username, text, created_at, status))
    db.conn.commit()
    return get_dm(db, cur.lastrowid)


def get_dm(db: DB, did: int) -> DM | None:
    row = db.conn.execute("SELECT * FROM dms WHERE id=?", (did,)).fetchone()
    return _dm(row) if row else None


def update_dm(db: DB, did: int, **fields) -> None:
    cols = ", ".join(f"{k}=?" for k in fields)
    db.conn.execute(f"UPDATE dms SET {cols} WHERE id=?", (*fields.values(), did))
    db.conn.commit()


def recent_dms(db: DB, limit: int = 20) -> list[DM]:
    return [_dm(r) for r in db.conn.execute("SELECT * FROM dms ORDER BY id DESC LIMIT ?", (limit,))]
