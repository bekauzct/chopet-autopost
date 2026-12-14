"""Asosiy mantiq: jadval, tasdiqlash, Instagram'ga joylash, token yangilash."""
from __future__ import annotations

import asyncio
import html
import logging
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Protocol

from .config import Config
from .db import (APPROVED, DB, DELETED, FAILED, PENDING, PUBLISHED, PUBLISHING, QUEUED,
                 Media, Post, from_iso, to_iso, utcnow)
from .media import check_caption, prepare_post

log = logging.getLogger(__name__)

TOKEN_REFRESH_EVERY = timedelta(days=7)

KIND_UZ = {"IMAGE": "Rasm", "REELS": "Reels", "CAROUSEL": "Karusel", "STORY": "Story"}

Buttons = list[list[tuple[str, str]]]  # qatorlar: [(matn, callback_data)]


def approval_buttons(pid: int) -> Buttons:
    return [
        [("✅ Tasdiqlash", f"ap:{pid}"), ("✏️ Izohni o'zgartirish", f"ed:{pid}")],
        [("⏭ Keyinroq", f"lt:{pid}"), ("🗑 O'chirish", f"dl:{pid}")],
    ]


class Notifier(Protocol):
    async def ask_approval(self, post: Post, text: str, buttons: Buttons) -> int | None: ...
    async def mark(self, post: Post, text: str, buttons: Buttons | None = None) -> int | None: ...
    async def say(self, text: str, buttons: Buttons | None = None) -> None: ...


def add_post_sync(cfg: Config, db: DB, files: list[Path], caption: str,
                  story: bool = False) -> tuple[Post, list[str]]:
    """Fayllarni tayyorlab navbatga qo'shadi (bot ham, buyruq qatori ham shuni ishlatadi)."""
    dest = cfg.media_dir / uuid.uuid4().hex[:12]
    kind, prepared, warns = prepare_post([Path(f) for f in files], dest, story=story)
    if story:
        if caption.strip():
            warns.append("Story'da izoh matni ko'rinmaydi, Instagram uni qabul qilmaydi.")
        caption = ""
    warns += check_caption(caption)
    post = db.add_post(kind, caption.strip(), prepared)
    return post, warns


class AutoPost:
    def __init__(
        self,
        cfg: Config,
        db: DB,
        ig,
        notifier: Notifier,
        clock: Callable[[], datetime] = utcnow,
    ):
        self.cfg = cfg
        self.db = db
        self.ig = ig
        self.notifier = notifier
        self.clock = clock
        self.lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()

    # ---------- yordamchi ----------
    def local(self, dt: datetime) -> str:
        return dt.astimezone(self.cfg.tz).strftime("%d.%m %H:%M")

    def media_url(self, post: Post, m: Media) -> str:
        return f"{self.cfg.public_base_url}/m/{post.token}/{m.filename}"

    def slot_times(self, now: datetime) -> list[datetime]:
        """Kecha, bugun va ertangi barcha post vaqtlari (UTC)."""
        today = now.astimezone(self.cfg.tz).date()
        out = []
        for d in (today - timedelta(days=1), today, today + timedelta(days=1)):
            for t in self.cfg.slots:
                out.append(datetime.combine(d, t, tzinfo=self.cfg.tz).astimezone(timezone.utc))
        return sorted(out)

    def next_slot(self, now: datetime) -> datetime:
        return next(s for s in self.slot_times(now) if s > now)

    def post_header(self, p: Post) -> str:
        n = len(p.media)
        extra = f", {n} ta fayl" if p.kind == "CAROUSEL" else ""
        head = f"<b>Post #{p.id}</b> · {KIND_UZ.get(p.kind, p.kind)}{extra}"
        if p.slot_at:
            head += f" · 🕘 {self.local(p.slot_at)}"
        cap = html.escape(p.caption) if p.caption else "<i>(izohsiz)</i>"
        if len(cap) > 3000:
            cap = cap[:3000] + "…"
        return f"{head}\n\n{cap}"

    # ---------- token ----------
    def get_token(self) -> str:
        return self.db.get("ig_token") or self.cfg.ig_access_token

    def init_token(self) -> None:
        env_tok = self.cfg.ig_access_token
        if env_tok and self.db.get("env_token") != env_tok:
            # .env da yangi token qo'yilgan: shuni ishlatamiz
            self.db.set("env_token", env_tok)
            self.db.set("ig_token", env_tok)
            self.db.set("token_refreshed_at", to_iso(self.clock()))
            self.db.set("token_expires_at", None)

    async def maybe_refresh_token(self, now: datetime, force: bool = False) -> bool:
        if self.cfg.dry_run or not self.get_token():
            return False
        last = from_iso(self.db.get("token_refreshed_at")) or now
        if not force and now - last < TOKEN_REFRESH_EVERY:
            return False
        try:
            new, expires_in = await self.ig.refresh_token(self.get_token())
        except Exception as e:  # noqa: BLE001
            day = now.astimezone(self.cfg.tz).date().isoformat()
            if self.db.get("token_err_day") != day:
                self.db.set("token_err_day", day)
                await self.notifier.say(
                    "⚠️ Instagram tokenini yangilab bo'lmadi: "
                    f"{html.escape(str(e))}\nQo'llanmadagi 4-qadam bo'yicha yangi token olib, "
                    ".env ga yozing va botni qayta ishga tushiring."
                )
            return False
        self.db.set("ig_token", new)
        self.db.set("token_refreshed_at", to_iso(now))
        if expires_in:
            self.db.set("token_expires_at", to_iso(now + timedelta(seconds=expires_in)))
        log.info("Instagram token yangilandi")
        return True

    # ---------- ishga tushish ----------
    async def recover(self) -> None:
        """Bot joylash o'rtasida o'chib qolgan bo'lsa: takror joylamaslik uchun xato deb belgilaymiz."""
        for p in self.db.by_status(PUBLISHING):
            msg = ("Bot joylash paytida to'xtab qolgan. Instagram'da post chiqqan-chiqmaganini tekshiring: "
                   "chiqmagan bo'lsa «Qayta urinish»ni bosing.")
            self.db.update(p.id, status=FAILED, error=msg)
            p = self.db.get_post(p.id)
            await self.notifier.mark(p, f"{self.post_header(p)}\n\n❗ {msg}", self._failed_buttons(p.id))

    # ---------- jadval ----------
    async def tick(self, now: datetime | None = None) -> None:
        now = now or self.clock()
        async with self.lock:
            late = timedelta(minutes=self.cfg.late_minutes)
            lead = timedelta(minutes=self.cfg.approval_lead_minutes)

            # 1) Vaqtida tasdiqlanmagan postlar navbatga qaytadi (birinchi o'rinda qoladi)
            for p in self.db.by_status(PENDING):
                if p.slot_at and p.slot_at + late <= now:
                    self.db.update(p.id, status=QUEUED, slot_at=None)
                    await self.notifier.mark(
                        p, f"{self.post_header(p)}\n\n⌛ Tasdiqlanmadi, joylanmadi. "
                           "Post navbatga qaytdi, keyingi vaqtda yana so'rayman.")

            # 2) Yangi vaqt uchun tasdiqlash so'rovi
            last = from_iso(self.db.get("last_offered_slot"))
            cands = [s for s in self.slot_times(now) if s - lead <= now and (last is None or s > last)]
            if cands:
                slot = max(cands)
                self.db.set("last_offered_slot", to_iso(slot))
                first_run = last is None and slot < now
                if not first_run and now <= slot + late:
                    await self._offer(slot)

            # 3) Vaqti kelgan tasdiqlangan postlarni joylash
            for p in self.db.by_status(APPROVED):
                if p.slot_at and p.slot_at <= now:
                    self._start_publish(p)

        await self.maybe_refresh_token(now)

    async def _offer(self, slot: datetime, exclude: set[int] | None = None) -> Post | None:
        p = self.db.next_queued(exclude)
        if p is None:
            await self.notifier.say(
                f"🕘 {self.local(slot)} uchun navbatda post yo'q. Rasm, video yoki albom yuborsangiz, navbatga qo'shaman.")
            return None
        self.db.update(p.id, status=PENDING, slot_at=slot, error=None)
        p = self.db.get_post(p.id)
        text = self.post_header(p)
        warns = check_caption(p.caption)
        if warns:
            text += "\n\n⚠️ " + "\n⚠️ ".join(html.escape(w) for w in warns)
        when = "darhol" if slot <= self.clock() else f"{self.local(slot)} da"
        text += f"\n\nTasdiqlasangiz, {when} Instagram'ga joylayman."
        mid = await self.notifier.ask_approval(p, text, approval_buttons(p.id))
        self.db.update(p.id, tg_message_id=mid)
        return self.db.get_post(p.id)

    async def offer_now(self) -> Post | None:
        """/hozir: navbatdagi postni hozir joylash uchun so'raydi."""
        async with self.lock:
            return await self._offer(self.clock())

    # ---------- egasining tugmalari ----------
    async def approve(self, pid: int) -> str:
        async with self.lock:
            p = self.db.get_post(pid)
            if not p or p.status != PENDING:
                return "Bu post endi tasdiqlashni kutmayapti."
            now = self.clock()
            self.db.update(pid, status=APPROVED, approved_at=now)
            p = self.db.get_post(pid)
            if p.slot_at <= now:
                self._start_publish(p)
                return "Joylanmoqda…"
            await self.notifier.mark(
                p, f"{self.post_header(p)}\n\n✅ Tasdiqlandi. {self.local(p.slot_at)} da joylanadi.",
                [[("↩️ Tasdiqni bekor qilish", f"un:{pid}")]])
            return "Tasdiqlandi"

    async def unapprove(self, pid: int) -> str:
        async with self.lock:
            p = self.db.get_post(pid)
            if not p or p.status != APPROVED:
                return "Bu postni endi bekor qilib bo'lmaydi."
            self.db.update(pid, status=PENDING, approved_at=None)
            p = self.db.get_post(pid)
            await self.notifier.mark(p, f"{self.post_header(p)}\n\nTasdiq bekor qilindi. Tasdiqlaysizmi?",
                                     approval_buttons(pid))
            return "Bekor qilindi"

    async def later(self, pid: int) -> str:
        async with self.lock:
            p = self.db.get_post(pid)
            if not p or p.status not in (PENDING, APPROVED):
                return "Bu postni surib bo'lmaydi."
            slot = p.slot_at
            self.db.update(pid, status=QUEUED, slot_at=None, approved_at=None)
            self.db.move_to_end(pid)
            await self.notifier.mark(p, f"{self.post_header(p)}\n\n⏭ Navbat oxiriga surildi.")
            if slot and slot + timedelta(minutes=self.cfg.late_minutes) > self.clock():
                await self._offer(slot, exclude={pid})
            return "Surildi"

    async def delete(self, pid: int) -> str:
        async with self.lock:
            p = self.db.get_post(pid)
            if not p or p.status in (PUBLISHING, PUBLISHED, DELETED):
                return "Bu postni o'chirib bo'lmaydi."
            slot = p.slot_at if p.status in (PENDING, APPROVED) else None
            self.db.update(pid, status=DELETED, slot_at=None)
            await self.notifier.mark(p, f"{self.post_header(p)}\n\n🗑 Navbatdan o'chirildi.")
            if slot and slot + timedelta(minutes=self.cfg.late_minutes) > self.clock():
                await self._offer(slot, exclude={pid})
            return "O'chirildi"

    async def set_caption(self, pid: int, caption: str) -> list[str]:
        async with self.lock:
            p = self.db.get_post(pid)
            if not p or p.status not in (QUEUED, PENDING, APPROVED, FAILED):
                return ["Bu postning izohini endi o'zgartirib bo'lmaydi."]
            self.db.update(pid, caption=caption.strip())
            warns = check_caption(caption)
            p = self.db.get_post(pid)
            if p.status in (PENDING, APPROVED):
                # O'zgargan izohni qayta tasdiqlatamiz
                self.db.update(pid, status=PENDING, approved_at=None)
                p = self.db.get_post(pid)
                await self.notifier.mark(p, f"{self.post_header(p)}\n\n✏️ Izoh yangilandi.")
                text = self.post_header(p)
                if warns:
                    text += "\n\n⚠️ " + "\n⚠️ ".join(html.escape(w) for w in warns)
                text += "\n\nYangi izoh bilan tasdiqlaysizmi?"
                mid = await self.notifier.ask_approval(p, text, approval_buttons(pid))
                self.db.update(pid, tg_message_id=mid)
            return warns

    async def retry(self, pid: int) -> str:
        async with self.lock:
            p = self.db.get_post(pid)
            if not p or p.status != FAILED:
                return "Bu postni qayta joylab bo'lmaydi."
            now = self.clock()
            self.db.update(pid, status=APPROVED, slot_at=now, approved_at=now, error=None)
            self._start_publish(self.db.get_post(pid))
            return "Qayta urinilmoqda…"

    # ---------- joylash ----------
    @staticmethod
    def _failed_buttons(pid: int) -> Buttons:
        return [[("🔁 Qayta urinish", f"rt:{pid}"), ("🗑 O'chirish", f"dl:{pid}")]]

    def _start_publish(self, p: Post) -> None:
        self.db.update(p.id, status=PUBLISHING)
        t = asyncio.create_task(self._publish(p.id))
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    async def wait_publishing(self) -> None:
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def _publish(self, pid: int) -> None:
        p = self.db.get_post(pid)
        await self.notifier.mark(p, f"{self.post_header(p)}\n\n⏳ Instagram'ga joylanmoqda…")
        items = [(m.kind, self.media_url(p, m)) for m in p.media]
        try:
            media_id, link = await self.ig.publish_post(p.kind, items, p.caption)
        except Exception as e:  # noqa: BLE001
            log.exception("Joylashda xato, post %s", pid)
            self.db.update(pid, status=FAILED, error=str(e))
            p = self.db.get_post(pid)
            await self.notifier.mark(p, f"{self.post_header(p)}\n\n❌ Joylanmadi: {html.escape(str(e))}",
                                     self._failed_buttons(pid))
            return
        self.db.update(pid, status=PUBLISHED, published_at=self.clock(), ig_media_id=media_id, permalink=link)
        p = self.db.get_post(pid)
        tail = f'\n<a href="{html.escape(link)}">Postni ochish</a>' if link else ""
        if self.cfg.dry_run:
            tail = "\n(Sinov rejimi: Instagram'ga hech narsa yuborilmadi.)"
        await self.notifier.mark(p, f"{self.post_header(p)}\n\n🎉 Instagram'ga joylandi.{tail}")

    # ---------- qo'shish va ko'rish ----------
    async def add_post(self, files: list[Path], caption: str, story: bool = False) -> tuple[Post, list[str]]:
        return await asyncio.to_thread(add_post_sync, self.cfg, self.db, files, caption, story)

    def queue_text(self) -> str:
        rows = self.db.by_status(PENDING, APPROVED, QUEUED)
        if not rows:
            return "Navbat bo'sh."
        icon = {PENDING: "❔", APPROVED: "✅", QUEUED: "•"}
        lines = []
        for p in rows:
            cap = (p.caption.splitlines() or [""])[0][:50]
            when = f" · {self.local(p.slot_at)}" if p.slot_at else ""
            lines.append(f"{icon[p.status]} #{p.id} {KIND_UZ[p.kind]}{when} — {html.escape(cap) or '(izohsiz)'}")
        return "<b>Navbat</b>\n" + "\n".join(lines)

    def status_text(self) -> str:
        now = self.clock()
        c = self.db.counts()
        nxt = self.next_slot(now)
        lines = [
            f"Keyingi vaqt: {self.local(nxt)}",
            f"Navbatda: {c.get(QUEUED, 0)}, tasdiq kutyapti: {c.get(PENDING, 0)}, "
            f"tasdiqlangan: {c.get(APPROVED, 0)}, joylangan: {c.get(PUBLISHED, 0)}, xato: {c.get(FAILED, 0)}",
            "Vaqtlar: " + ", ".join(t.strftime("%H:%M") for t in self.cfg.slots)
            + f" (so'rov {self.cfg.approval_lead_minutes} daqiqa oldin keladi)",
        ]
        exp = from_iso(self.db.get("token_expires_at"))
        if self.cfg.dry_run:
            lines.append("Rejim: SINOV (DRY_RUN=1), Instagram'ga hech narsa yuborilmaydi.")
        elif exp:
            lines.append(f"Instagram token amal qiladi: {self.local(exp)} gacha (bot o'zi yangilaydi)")
        return "\n".join(lines)
