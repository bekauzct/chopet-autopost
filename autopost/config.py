"""Sozlamalar: .env fayldan va muhit o'zgaruvchilaridan o'qiladi."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo


def load_dotenv(path: str | Path = ".env") -> None:
    """Oddiy .env o'quvchi (python-dotenv kerak emas). Mavjud o'zgaruvchilarni almashtirmaydi."""
    p = Path(path)
    if not p.exists():
        return
    for raw in p.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), value)


def parse_slots(text: str) -> list[time]:
    out = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        h, m = part.split(":")
        out.append(time(int(h), int(m)))
    if not out:
        raise ValueError("SLOTS bo'sh")
    return sorted(out)


def flag(v: str) -> bool:
    return v.strip().lower() in ("1", "true", "yes", "ha")


@dataclass
class Config:
    bot_token: str
    owner_id: int
    ig_user_id: str
    ig_access_token: str
    ig_api_version: str
    public_base_url: str
    web_host: str
    web_port: int
    data_dir: Path
    tz: ZoneInfo
    slots: list[time]
    approval_lead_minutes: int
    late_minutes: int
    dry_run: bool
    insights_enabled: bool = True
    insights_time: time = time(23, 30)
    google_sheet_id: str = ""
    google_creds_file: str = ""
    comments_enabled: bool = True
    comments_poll_minutes: int = 10
    brand_note: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    dms_enabled: bool = True
    dms_poll_minutes: int = 5
    mcp_secret: str = ""
    panel_password_hash: str = ""
    fb_page_token: str = ""
    fb_user_token: str = ""
    fb_api_version: str = "v25.0"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "autopost.sqlite3"

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def inbox_dir(self) -> Path:
        return self.data_dir / "inbox"

    @classmethod
    def from_env(cls, require_bot: bool = True) -> "Config":
        e = os.environ
        missing = []

        def need(key: str) -> str:
            v = e.get(key, "").strip()
            if not v:
                missing.append(key)
            return v

        bot_token = need("BOT_TOKEN") if require_bot else e.get("BOT_TOKEN", "")
        owner = need("OWNER_ID") if require_bot else e.get("OWNER_ID", "0")
        dry = flag(e.get("DRY_RUN", "0"))
        ig_user = e.get("IG_USER_ID", "").strip()
        ig_token = e.get("IG_ACCESS_TOKEN", "").strip()
        base = e.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
        if not dry and require_bot:
            for k, v in (("IG_USER_ID", ig_user), ("IG_ACCESS_TOKEN", ig_token), ("PUBLIC_BASE_URL", base)):
                if not v:
                    missing.append(k)
            if base and not base.startswith("https://"):
                raise SystemExit("PUBLIC_BASE_URL https:// bilan boshlanishi kerak (Instagram faqat https manzildan oladi)")
        if missing:
            raise SystemExit(".env da to'ldirilmagan: " + ", ".join(missing))
        return cls(
            bot_token=bot_token,
            owner_id=int(owner or 0),
            ig_user_id=ig_user,
            ig_access_token=ig_token,
            ig_api_version=e.get("IG_API_VERSION", "v25.0").strip(),
            public_base_url=base,
            web_host=e.get("WEB_HOST", "127.0.0.1"),
            web_port=int(e.get("WEB_PORT", "8080")),
            data_dir=Path(e.get("DATA_DIR", "./data")).resolve(),
            tz=ZoneInfo(e.get("TIMEZONE", "Asia/Tashkent")),
            slots=parse_slots(e.get("SLOTS", "09:00,14:00,19:00")),
            approval_lead_minutes=int(e.get("APPROVAL_LEAD_MINUTES", "60")),
            late_minutes=int(e.get("LATE_MINUTES", "120")),
            dry_run=dry,
            insights_enabled=flag(e.get("INSIGHTS_ENABLED", "1")),
            insights_time=parse_slots(e.get("INSIGHTS_TIME", "23:30"))[0],
            google_sheet_id=e.get("GOOGLE_SHEET_ID", "").strip(),
            google_creds_file=e.get("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip(),
            comments_enabled=flag(e.get("COMMENTS_ENABLED", "1")),
            comments_poll_minutes=int(e.get("COMMENTS_POLL_MINUTES", "10")),
            brand_note=e.get("BRAND_NOTE", "Chop.et (chop.et.uz) Instagram sahifasi").strip(),
            gemini_api_key=e.get("GEMINI_API_KEY", "").strip(),
            gemini_model=e.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite",
            dms_enabled=flag(e.get("DMS_ENABLED", "1")),
            dms_poll_minutes=int(e.get("DMS_POLL_MINUTES", "5")),
            mcp_secret=e.get("MCP_SECRET", "").strip(),
            panel_password_hash=e.get("PANEL_PASSWORD_HASH", "").strip(),
            fb_page_token=e.get("FB_PAGE_TOKEN", "").strip(),
            fb_user_token=e.get("FB_USER_TOKEN", "").strip(),
            fb_api_version=e.get("FB_API_VERSION", "v25.0").strip() or "v25.0",
        )
