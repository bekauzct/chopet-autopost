"""Instagram Direct xabarlarini kuzatish va faqat egasi tasdiqlagan javobni yuborish.

Webhook kerak emas: Conversations API orqali har necha daqiqada tekshiriladi.
Instagram qoidasi: odam yozganidan keyin 24 soat ichida javob berish mumkin.
Ruxsat: instagram_business_manage_messages (o'zingizning akkauntingiz uchun Standard Access yetadi).
"""
from __future__ import annotations

import html
import logging
from datetime import datetime, timedelta, timezone

from .db import DB, add_dm, dm_exists, get_dm, recent_dms, update_dm

log = logging.getLogger(__name__)

SEEN, ASKED, REPLIED, SKIPPED = "seen", "asked", "replied", "skipped"
REPLY_WINDOW = timedelta(hours=24)
MAX_TEXT = 1000  # Instagram: matn 1000 baytgacha


def dm_buttons(did: int, has_draft: bool):
    rows = []
    if has_draft:
        rows.append([("✅ Javobni yuborish", f"da:{did}")])
    rows.append([("✏️ Javob yozish" if not has_draft else "✏️ O'zgartirish", f"de:{did}"),
                 ("⏭ O'tkazib yuborish", f"ds:{did}")])
    return rows


def parse_time(s: str) -> datetime | None:
    if not s:
        return None
    try:
        if s.isdigit():
            return datetime.fromtimestamp(int(s), tz=timezone.utc)
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return None


def fits(text: str) -> bool:
    return len(text.encode("utf-8")) <= MAX_TEXT


class DMWatcher:
    def __init__(self, db: DB, ig, notifier, drafter=None, clock=None, conv_limit: int = 20):
        self.db = db
        self.ig = ig
        self.notifier = notifier
        self.drafter = drafter
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.conv_limit = conv_limit
        self._own_id: str | None = None

    async def own_id(self) -> str:
        if self._own_id is None:
            try:
                me = await self.ig.me()
                self._own_id = str(me.get("user_id") or me.get("id") or "")
            except Exception:  # noqa: BLE001
                return ""
        return self._own_id

    def _text(self, d, status_line: str = "") -> str:
        t = f"✉️ <b>Direct</b> · @{html.escape(d.username or '?')}\n«{html.escape(d.text or '(rasm yoki fayl)')}»"
        if d.draft:
            t += f"\n\n<b>Javob qoralamasi:</b>\n{html.escape(d.draft)}"
        elif d.status == ASKED:
            t += "\n\nQoralama yo'q. «Javob yozish»ni bosib o'zingiz yozing."
        if status_line:
            t += f"\n\n{status_line}"
        return t

    async def poll(self) -> int:
        """Yangi xabarlarni egasiga yuboradi. Birinchi marta faqat eslab qoladi."""
        first_run = self.db.get("dms_initialized") is None
        own = await self.own_id()
        new = 0
        for conv in await self.ig.conversations(self.conv_limit):
            key = f"dmc:{conv['id']}"
            upd = str(conv.get("updated_time", ""))
            if not first_run and upd and self.db.get(key) == upd:
                continue
            for mid in await self.ig.conversation_message_ids(conv["id"]):
                if dm_exists(self.db, mid):
                    continue
                try:
                    m = await self.ig.message(mid)
                except Exception:  # noqa: BLE001  (20 tadan eski xabarlar tafsilotini Instagram bermaydi)
                    continue
                sender = m.get("from") or {}
                mine = own and str(sender.get("id")) == own
                status = SEEN if (first_run or mine) else ASKED
                d = add_dm(self.db, mid, conv["id"], str(sender.get("id", "")), sender.get("username", ""),
                           m.get("message", ""), m.get("created_time", ""), status)
                if status == ASKED:
                    await self._ask(d)
                    new += 1
            self.db.set(key, upd)
        if first_run:
            self.db.set("dms_initialized", "1")
        return new

    async def _ask(self, d) -> None:
        if self.drafter and d.text:
            draft = await self.drafter.draft("(Bu post emas, Direct'ga kelgan shaxsiy xabar)", d.username, d.text)
            if draft and fits(draft):
                update_dm(self.db, d.id, draft=draft)
                d = get_dm(self.db, d.id)
        mid = await self.notifier.send(self._text(d), dm_buttons(d.id, bool(d.draft)))
        update_dm(self.db, d.id, tg_message_id=mid)

    async def _edit(self, d, text, buttons=None):
        mid = await self.notifier.edit(d.tg_message_id, text, buttons)
        if mid != d.tg_message_id:
            update_dm(self.db, d.id, tg_message_id=mid)

    async def approve(self, did: int) -> str:
        d = get_dm(self.db, did)
        if not d or d.status != ASKED or not d.draft:
            return "Bu xabarga javob yuborib bo'lmaydi."
        sent = parse_time(d.created_at)
        if sent and self.clock() - sent > REPLY_WINDOW:
            await self._edit(d, self._text(d, "⌛ 24 soat o'tib ketgan: Instagram endi bu yerdan javob "
                                               "yuborishga ruxsat bermaydi. Ilovadan yozing."))
            update_dm(self.db, did, status=SKIPPED)
            return "Muddat o'tgan"
        update_dm(self.db, did, status="sending")
        try:
            rid = await self.ig.send_message(d.sender_id, d.draft)
        except Exception as e:  # noqa: BLE001
            update_dm(self.db, did, status=ASKED, error=str(e))
            await self._edit(d, self._text(d, f"❌ Yuborilmadi: {html.escape(str(e))}"), dm_buttons(did, True))
            return "Xato"
        update_dm(self.db, did, status=REPLIED, reply_id=rid)
        await self._edit(get_dm(self.db, did), self._text(d, "✅ Javob Direct'ga yuborildi."))
        return "Yuborildi"

    async def set_draft(self, did: int, text: str) -> str | None:
        """None bo'lsa yaxshi, aks holda xato matni."""
        d = get_dm(self.db, did)
        if not d or d.status != ASKED:
            return "Bu xabar endi javob kutmayapti."
        text = text.strip()
        if not fits(text):
            return "Javob juda uzun: Instagram Direct'da 1000 baytgacha (taxminan 500–1000 harf)."
        update_dm(self.db, did, draft=text)
        d = get_dm(self.db, did)
        await self._edit(d, self._text(d, "Yangi javob tayyor. Yuboraymi?"), dm_buttons(did, True))
        return None

    async def skip(self, did: int) -> str:
        d = get_dm(self.db, did)
        if not d or d.status != ASKED:
            return "Bu xabar endi kutmayapti."
        update_dm(self.db, did, status=SKIPPED)
        await self._edit(d, self._text(d, "⏭ Javobsiz qoldirildi."))
        return "O'tkazildi"

    # ---- Claude (MCP) orqali ----
    def recent(self, limit: int = 20):
        return recent_dms(self.db, limit)

    async def propose_reply(self, did: int, text: str) -> str:
        d = get_dm(self.db, did)
        if not d or not d.sender_id:
            return "Bu xabar topilmadi."
        text = text.strip()
        if not fits(text):
            return "Javob juda uzun: Instagram Direct'da 1000 baytgacha."
        update_dm(self.db, did, status=ASKED, draft=text)
        d = get_dm(self.db, did)
        mid = await self.notifier.send(self._text(d, "🤖 Claude javob taklif qildi. Yuboraymi?"),
                                       dm_buttons(did, True))
        update_dm(self.db, did, tg_message_id=mid)
        return "Javob Telegram'ga tasdiqlash uchun yuborildi."
