"""Har kuni postlar va akkaunt statistikasini CSV faylga va (ixtiyoriy) Google Sheets'ga yozish.

Har kun, har post uchun bitta qator. Claude shu jadvalni o'qib, qaysi mavzu ishlayotganini ko'radi.
"""
from __future__ import annotations

import asyncio
import csv
import html
import logging
from datetime import datetime
from pathlib import Path

log = logging.getLogger(__name__)

FEED_METRICS = ["reach", "views", "likes", "comments", "saved", "shares", "total_interactions"]
REELS_METRICS = ["reach", "views", "likes", "comments", "saved", "shares", "ig_reels_avg_watch_time"]

COLUMNS = ["sana", "media_id", "joylangan", "turi", "havola", "izoh_boshi", "reach", "views", "likes",
           "comments", "saved", "shares", "total_interactions", "ortacha_korish_s", "obunachilar", "bot_post_id"]


class CsvSink:
    def __init__(self, path: Path):
        self.path = path

    def append(self, rows: list[list]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = not self.path.exists()
        with self.path.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(COLUMNS)
            w.writerows(rows)


class SheetsSink:
    """Google Sheets: service account JSON fayl orqali. Jadvalni service account email'iga ulashing."""

    def __init__(self, sheet_id: str, creds_file: str, worksheet: str = "statistika"):
        import gspread  # faqat kerak bo'lsa
        self.gc = gspread.service_account(filename=creds_file)
        self.sheet_id = sheet_id
        self.worksheet = worksheet

    def append(self, rows: list[list]) -> None:
        import gspread
        sh = self.gc.open_by_key(self.sheet_id)
        try:
            ws = sh.worksheet(self.worksheet)
        except gspread.WorksheetNotFound:
            ws = sh.add_worksheet(self.worksheet, rows=1000, cols=len(COLUMNS))
            ws.append_row(COLUMNS)
        if not ws.row_values(1):
            ws.append_row(COLUMNS)
        ws.append_rows(rows, value_input_option="USER_ENTERED")


class InsightsCollector:
    def __init__(self, cfg, db, ig, notifier, sinks: list, media_limit: int = 25, panel=None):
        self.cfg = cfg
        self.db = db
        self.ig = ig
        self.notifier = notifier
        self.sinks = sinks
        self.media_limit = media_limit
        self.panel = panel  # PanelStore: avtomatik rejimda statistika panelga ham yoziladi

    def due(self, now: datetime) -> bool:
        local = now.astimezone(self.cfg.tz)
        if local.time() < self.cfg.insights_time:
            return False
        return self.db.get("insights_last_date") != local.date().isoformat()

    async def collect(self, now: datetime) -> list[list]:
        local = now.astimezone(self.cfg.tz)
        acc = await self.ig.account()
        followers = acc.get("followers_count", "")
        rows = []
        for m in await self.ig.list_media(self.media_limit):
            reels = m.get("media_product_type") == "REELS"
            met = await self.ig.media_insights(m["id"], REELS_METRICS if reels else FEED_METRICS)
            watch = met.get("ig_reels_avg_watch_time")
            bot = self.db.conn.execute("SELECT id FROM posts WHERE ig_media_id=?", (m["id"],)).fetchone()
            ts = m.get("timestamp", "")
            try:
                ts = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S%z").astimezone(self.cfg.tz).strftime("%Y-%m-%d %H:%M")
            except ValueError:
                pass
            rows.append([
                local.date().isoformat(), m["id"], ts,
                "REELS" if reels else m.get("media_type", ""), m.get("permalink", ""),
                ((m.get("caption") or "").splitlines() or [""])[0][:80],
                met.get("reach", ""), met.get("views", ""), met.get("likes", m.get("like_count", "")),
                met.get("comments", m.get("comments_count", "")), met.get("saved", ""), met.get("shares", ""),
                met.get("total_interactions", ""), round(watch / 1000, 1) if isinstance(watch, (int, float)) else "",
                followers, bot["id"] if bot else "",
            ])
        return rows

    async def run(self, now: datetime) -> str:
        rows = await self.collect(now)
        errors = []
        for s in self.sinks:
            try:
                await asyncio.to_thread(s.append, rows)
            except Exception as e:  # noqa: BLE001
                log.exception("Statistikani yozib bo'lmadi")
                errors.append(f"{type(s).__name__}: {e}")
        if self.panel is not None:
            try:
                self.panel.import_insights(rows)
            except Exception as e:  # noqa: BLE001
                log.exception("Statistika panelga yozilmadi")
                errors.append(f"Panel: {e}")
        self.db.set("insights_last_date", now.astimezone(self.cfg.tz).date().isoformat())
        msg = f"📊 Statistika yozildi: {len(rows)} ta post."
        top = max(rows, key=lambda r: r[7] if isinstance(r[7], (int, float)) else -1, default=None)
        if top and isinstance(top[7], (int, float)):
            msg += f"\nEng ko'p ko'rilgan: «{html.escape(top[5] or top[1])}», {top[7]} ko'rish, {top[10] or 0} saqlash."
        if rows and rows[0][14] != "":
            msg += f"\nObunachilar: {rows[0][14]}"
        if errors:
            msg += "\n⚠️ " + "\n⚠️ ".join(html.escape(e) for e in errors)
        return msg
