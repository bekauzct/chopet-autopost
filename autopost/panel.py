"""Qo'lda boshqarish paneli uchun ma'lumotlar: statistika, ish jurnali va skrinshotlar.

Meta app tayyor bo'lguncha egasi Instagram statistikasini va qilgan ishlarini shu yerga qo'lda
kiritadi, skrinshot yuklaydi. Instagram tokeni ulanib, sinov rejimi o'chirilgach, kunlik statistika
(insights.py) shu jadvalga ham o'zi yoziladi ("api" manbasi), qo'lda kiritilganlar ham qoladi.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import re
import secrets
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from PIL import Image, ImageOps

from .db import DB, to_iso, utcnow

SCHEMA = """
CREATE TABLE IF NOT EXISTS panel_entries (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    day TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    link TEXT NOT NULL DEFAULT '',
    numbers TEXT NOT NULL DEFAULT '{}',
    note TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT 'qolda',
    ext_id TEXT,
    created_at TEXT,
    updated_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS panel_entries_ext ON panel_entries(source, kind, day, ext_id);
CREATE INDEX IF NOT EXISTS panel_entries_day ON panel_entries(day);
CREATE TABLE IF NOT EXISTS panel_files (
    id INTEGER PRIMARY KEY,
    entry_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    width INTEGER,
    height INTEGER,
    created_at TEXT
);
"""

# tur -> (nomi, [(maydon, yorliq)])
KINDS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "akkaunt": ("Kunlik akkaunt statistikasi", [
        ("obunachilar", "Obunachilar soni"),
        ("yangi_obunachilar", "Yangi obunachilar"),
        ("reach", "Yetib borgan akkauntlar (reach)"),
        ("views", "Ko'rishlar (views)"),
        ("interaksiya", "Interaksiyalar"),
        ("profil", "Profilga tashrif"),
        ("havola", "Havola bosishlar"),
    ]),
    "post": ("Post yoki Reels statistikasi", [
        ("views", "Ko'rishlar (views)"),
        ("reach", "Yetib borgan akkauntlar"),
        ("likes", "Layklar"),
        ("comments", "Izohlar"),
        ("saved", "Saqlashlar"),
        ("shares", "Ulashishlar"),
        ("obuna", "Shu postdan obuna"),
    ]),
    "story": ("Story statistikasi", [
        ("views", "Ko'rishlar"),
        ("reach", "Yetib borgan akkauntlar"),
        ("replies", "Javoblar"),
        ("shares", "Ulashishlar"),
        ("profil", "Profilga o'tish"),
        ("havola", "Havola bosish"),
    ]),
    "ish": ("Ish jurnali", []),
}
WORK_TYPES = ["Post joylandi", "Reels joylandi", "Story joylandi", "Izohlarga javob berildi",
              "Direct'ga javob berildi", "Profil o'zgartirildi", "Reklama", "Boshqa"]
SOURCES = {"qolda": "qo'lda", "claude": "Claude", "api": "Meta API"}

MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_PIXELS = 60_000_000
MAX_SIDE = 2400
NUM_RE = re.compile(r"^([0-9]+(?:[.,][0-9]+)?)\s*(k|ming|m|mln)?$")


class PanelError(ValueError):
    pass


def parse_num(text) -> int | float | None:
    """'1 234', '1,234', '1.2K', '3,5 ming', '2M' -> son. Bo'sh -> None."""
    if text is None:
        return None
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        return text
    s = str(text).strip().lower().replace(" ", "").replace(" ", "").replace("+", "")
    if not s:
        return None
    s = s.rstrip("%")
    m = NUM_RE.match(s)
    if m and m.group(2):
        v = float(m.group(1).replace(",", ".")) * (1000 if m.group(2) in ("k", "ming") else 1_000_000)
        return int(round(v))
    if re.fullmatch(r"[0-9]{1,3}(,[0-9]{3})+", s):
        return int(s.replace(",", ""))
    s = s.replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        raise PanelError(f"Son emas: {text}") from None
    return int(v) if v.is_integer() else v


def clean_numbers(kind: str, raw: dict) -> dict:
    allowed = {k for k, _ in KINDS[kind][1]}
    out = {}
    for k, v in (raw or {}).items():
        if k not in allowed:
            raise PanelError(f"«{k}» bu tur uchun yo'q. Mumkin: {', '.join(sorted(allowed)) or 'hech biri'}")
        n = parse_num(v)
        if n is not None:
            out[k] = n
    return out


def check_day(s: str) -> str:
    try:
        return date.fromisoformat((s or "").strip()).isoformat()
    except ValueError:
        raise PanelError("Sana YYYY-MM-DD ko'rinishida bo'lsin, masalan 2026-12-16.") from None


# ---------- parol ----------
def hash_password(password: str, iterations: int = 200_000) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), iterations).hex()
    return f"pbkdf2:{iterations}:{salt}:{h}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, it, salt, h = stored.split(":")
        if algo != "pbkdf2":
            return False
        got = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(it)).hex()
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, h)


@dataclass
class Entry:
    id: int
    kind: str
    day: str
    title: str
    link: str
    numbers: dict
    note: str
    source: str
    created_at: str | None
    updated_at: str | None
    files: list[int] = field(default_factory=list)

    @property
    def kind_name(self) -> str:
        return KINDS.get(self.kind, (self.kind,))[0]

    def as_dict(self) -> dict:
        return {"id": self.id, "tur": self.kind, "sana": self.day, "sarlavha": self.title, "havola": self.link,
                "raqamlar": self.numbers, "izoh": self.note, "manba": self.source, "rasmlar": self.files}


class PanelStore:
    def __init__(self, db: DB, files_dir: Path):
        self.db = db
        self.files_dir = Path(files_dir)
        db.conn.executescript(SCHEMA)
        db.conn.commit()

    # ---- yozuvlar ----
    def _entry(self, row) -> Entry:
        files = [r["id"] for r in self.db.conn.execute(
            "SELECT id FROM panel_files WHERE entry_id=? ORDER BY id", (row["id"],))]
        try:
            nums = json.loads(row["numbers"] or "{}")
        except ValueError:
            nums = {}
        return Entry(row["id"], row["kind"], row["day"], row["title"], row["link"], nums, row["note"],
                     row["source"], row["created_at"], row["updated_at"], files)

    def add(self, kind: str, day: str, title: str = "", link: str = "", numbers: dict | None = None,
            note: str = "", source: str = "qolda", ext_id: str | None = None) -> int:
        if kind not in KINDS:
            raise PanelError(f"Noma'lum tur: {kind}. Mumkin: {', '.join(KINDS)}")
        nums = clean_numbers(kind, numbers or {})
        now = to_iso(utcnow())
        cur = self.db.conn.execute(
            "INSERT INTO panel_entries(kind,day,title,link,numbers,note,source,ext_id,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (kind, check_day(day), title.strip()[:300], check_link(link), json.dumps(nums), note.strip()[:5000],
             source, ext_id, now, now))
        self.db.conn.commit()
        return cur.lastrowid

    def get(self, eid: int) -> Entry | None:
        row = self.db.conn.execute("SELECT * FROM panel_entries WHERE id=?", (eid,)).fetchone()
        return self._entry(row) if row else None

    def update(self, eid: int, *, day: str | None = None, title: str | None = None, link: str | None = None,
               numbers: dict | None = None, note: str | None = None, merge: bool = False) -> Entry:
        e = self.get(eid)
        if e is None:
            raise PanelError(f"{eid}-yozuv topilmadi.")
        if numbers is not None:
            nums = clean_numbers(e.kind, numbers)
            numbers = {**e.numbers, **nums} if merge else nums
        self.db.conn.execute(
            "UPDATE panel_entries SET day=?, title=?, link=?, numbers=?, note=?, updated_at=? WHERE id=?",
            (check_day(day) if day is not None else e.day,
             title.strip()[:300] if title is not None else e.title,
             check_link(link) if link is not None else e.link,
             json.dumps(numbers if numbers is not None else e.numbers),
             note.strip()[:5000] if note is not None else e.note,
             to_iso(utcnow()), eid))
        self.db.conn.commit()
        return self.get(eid)

    def delete(self, eid: int) -> None:
        self.db.conn.execute("DELETE FROM panel_files WHERE entry_id=?", (eid,))
        self.db.conn.execute("DELETE FROM panel_entries WHERE id=?", (eid,))
        self.db.conn.commit()
        shutil.rmtree(self.files_dir / str(eid), ignore_errors=True)

    def list(self, kind: str = "", days: int | None = None, limit: int = 200) -> list[Entry]:
        q, args = "SELECT * FROM panel_entries WHERE 1=1", []
        if kind:
            q += " AND kind=?"
            args.append(kind)
        if days:
            q += " AND day>=?"
            args.append((date.today() - timedelta(days=days)).isoformat())
        q += " ORDER BY day DESC, id DESC LIMIT ?"
        args.append(limit)
        return [self._entry(r) for r in self.db.conn.execute(q, args)]

    def followers_series(self, limit: int = 60) -> list[tuple[str, float]]:
        """Har kun uchun oxirgi kiritilgan obunachilar soni (eski -> yangi)."""
        out: dict[str, float] = {}
        for r in self.db.conn.execute("SELECT day, numbers FROM panel_entries WHERE kind='akkaunt' "
                                      "ORDER BY day DESC, id DESC"):
            try:
                v = json.loads(r["numbers"]).get("obunachilar")
            except ValueError:
                v = None
            if isinstance(v, (int, float)) and r["day"] not in out:
                out[r["day"]] = v
            if len(out) >= limit:
                break
        return sorted(out.items())

    def summary(self, today: str | None = None) -> dict:
        today = today or date.today().isoformat()
        series = self.followers_series(400)
        res: dict = {"bugun": today, "obunachilar": None, "ozgarish_7_kun": None, "ozgarish_30_kun": None,
                     "bugun_statistika_bor": any(d == today for d, _ in series)}
        if series:
            last_day, last = series[-1]
            res["obunachilar"], res["oxirgi_sana"] = last, last_day
            for days, key in ((7, "ozgarish_7_kun"), (30, "ozgarish_30_kun")):
                edge = (date.fromisoformat(last_day) - timedelta(days=days)).isoformat()
                older = [v for d, v in series if d <= edge]
                if older:
                    res[key] = last - older[-1]
        since = (date.fromisoformat(today) - timedelta(days=30)).isoformat()
        res["oxirgi_30_kun"] = {r["kind"]: r["n"] for r in self.db.conn.execute(
            "SELECT kind, COUNT(*) n FROM panel_entries WHERE day>=? GROUP BY kind", (since,))}
        top = []
        for e in self.list("post", days=30, limit=500):
            if isinstance(e.numbers.get("views"), (int, float)):
                top.append(e)
        top.sort(key=lambda e: e.numbers["views"], reverse=True)
        res["eng_kop_korilgan_postlar"] = [{"id": e.id, "sana": e.day, "sarlavha": e.title,
                                            "views": e.numbers["views"]} for e in top[:5]]
        return res

    # ---- rasmlar ----
    def add_image(self, eid: int, data: bytes) -> int:
        if self.get(eid) is None:
            raise PanelError(f"{eid}-yozuv topilmadi.")
        if len(data) > MAX_IMAGE_BYTES:
            raise PanelError("Rasm 15 MB dan katta.")
        try:
            with Image.open(io.BytesIO(data)) as probe:
                if probe.width * probe.height > MAX_PIXELS:
                    raise PanelError("Rasm o'lchami juda katta.")
                probe.verify()
            with Image.open(io.BytesIO(data)) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                im.thumbnail((MAX_SIDE, MAX_SIDE))
                buf = io.BytesIO()
                im.save(buf, "JPEG", quality=88)       # metadata (joylashuv va h.k.) saqlanmaydi
                w, h = im.size
        except PanelError:
            raise
        except Exception:  # noqa: BLE001
            raise PanelError("Fayl rasm emas yoki buzilgan. JPG, PNG yoki WEBP yuklang.") from None
        d = self.files_dir / str(eid)
        d.mkdir(parents=True, exist_ok=True)
        name = secrets.token_hex(8) + ".jpg"
        (d / name).write_bytes(buf.getvalue())
        cur = self.db.conn.execute("INSERT INTO panel_files(entry_id,name,width,height,created_at) VALUES(?,?,?,?,?)",
                                   (eid, name, w, h, to_iso(utcnow())))
        self.db.conn.execute("UPDATE panel_entries SET updated_at=? WHERE id=?", (to_iso(utcnow()), eid))
        self.db.conn.commit()
        return cur.lastrowid

    def image(self, fid: int) -> tuple[int, Path] | None:
        row = self.db.conn.execute("SELECT entry_id, name FROM panel_files WHERE id=?", (fid,)).fetchone()
        if not row:
            return None
        p = self.files_dir / str(row["entry_id"]) / row["name"]
        return (row["entry_id"], p) if p.is_file() else None

    def delete_image(self, fid: int) -> int | None:
        got = self.image(fid)
        self.db.conn.execute("DELETE FROM panel_files WHERE id=?", (fid,))
        self.db.conn.commit()
        if got:
            got[1].unlink(missing_ok=True)
            return got[0]
        return None

    # ---- Meta API dan avtomatik ----
    def import_insights(self, rows: list[list]) -> int:
        """insights.py qatorlarini panelga yozadi (bir kunda bir marta, qayta yozsa yangilaydi)."""
        n = 0
        followers_done = set()
        for r in rows:
            day, media_id, kind, link, title = r[0], r[1], r[3], r[4], r[5]
            nums = {"reach": r[6], "views": r[7], "likes": r[8], "comments": r[9], "saved": r[10], "shares": r[11]}
            nums = {k: v for k, v in nums.items() if isinstance(v, (int, float))}
            self._upsert_api("post", day, str(media_id), f"{kind}: {title}".strip(": "), link, nums)
            n += 1
            if isinstance(r[14], (int, float)) and day not in followers_done:
                self._upsert_api("akkaunt", day, "akkaunt", "Meta API", "", {"obunachilar": r[14]})
                followers_done.add(day)
        return n

    def _upsert_api(self, kind, day, ext_id, title, link, nums):
        row = self.db.conn.execute("SELECT id FROM panel_entries WHERE source='api' AND kind=? AND day=? AND ext_id=?",
                                   (kind, day, ext_id)).fetchone()
        if row:
            self.update(row["id"], title=title, link=link, numbers=nums)
        else:
            self.add(kind, day, title, link, nums, source="api", ext_id=ext_id)


def check_link(link: str | None) -> str:
    link = (link or "").strip()
    if link and not re.match(r"^https://[^\s<>\"']+$", link):
        raise PanelError("Havola https:// bilan boshlansin.")
    return link[:500]


def entry_short(e: Entry) -> str:
    labels = dict(KINDS[e.kind][1]) if e.kind in KINDS else {}
    parts = [f"{labels.get(k, k).split(' (')[0]}: {fmt_num(v)}" for k, v in e.numbers.items()]
    return " · ".join(parts)


def fmt_num(v) -> str:
    if isinstance(v, float) and not v.is_integer():
        return f"{v:,.1f}".replace(",", " ")
    if isinstance(v, (int, float)):
        return f"{int(v):,}".replace(",", " ")
    return str(v)


def today_in(tz) -> str:
    return datetime.now(tz).date().isoformat()
