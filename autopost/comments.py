"""Yangi Instagram izohlarini kuzatish va faqat egasi tasdiqlagan javobni yuborish."""
from __future__ import annotations

import html
import logging

from .db import DB, add_comment, comment_exists, get_comment, update_comment

log = logging.getLogger(__name__)

SEEN, ASKED, REPLIED, SKIPPED = "seen", "asked", "replied", "skipped"


def comment_buttons(cid: int, has_draft: bool):
    rows = []
    if has_draft:
        rows.append([("✅ Javobni yuborish", f"ca:{cid}")])
    rows.append([("✏️ Javob yozish" if not has_draft else "✏️ O'zgartirish", f"ce:{cid}"),
                 ("⏭ O'tkazib yuborish", f"cs:{cid}")])
    return rows


class CommentWatcher:
    def __init__(self, db: DB, ig, notifier, drafter=None, media_limit: int = 10):
        self.db = db
        self.ig = ig
        self.notifier = notifier
        self.drafter = drafter
        self.media_limit = media_limit
        self._own: str | None = None
        self._captions: dict[str, str] = {}

    async def own_username(self) -> str:
        if self._own is None:
            try:
                self._own = (await self.ig.account()).get("username", "") or ""
            except Exception:  # noqa: BLE001
                return ""
        return self._own

    def _text(self, c, status_line: str = "") -> str:
        cap = (self._captions.get(c.media_id) or "").splitlines()
        post = html.escape(cap[0][:80]) if cap else "(izohsiz post)"
        t = (f"💬 <b>Yangi izoh</b> · @{html.escape(c.username or '?')}\n«{html.escape(c.text or '')}»\n"
             f"Post: {post}")
        if c.draft:
            t += f"\n\n<b>Javob qoralamasi:</b>\n{html.escape(c.draft)}"
        elif c.status == ASKED:
            t += "\n\nQoralama yo'q. «Javob yozish»ni bosib o'zingiz yozing."
        if status_line:
            t += f"\n\n{status_line}"
        return t

    async def poll(self) -> int:
        """Yangi izohlarni topib egasiga yuboradi. Birinchi marta faqat eslab qoladi (eski izohlar bilan bezovta qilmaydi)."""
        first_run = self.db.get("comments_initialized") is None
        own = await self.own_username()
        new = 0
        for m in await self.ig.list_media(self.media_limit):
            mid = m["id"]
            self._captions[mid] = m.get("caption") or ""
            count = str(m.get("comments_count", ""))
            key = f"cc:{mid}"
            if self.db.get(key) == count and not first_run:
                continue
            for c in await self.ig.comments(mid):
                if comment_exists(self.db, c["id"]):
                    continue
                mine = own and c.get("username") == own
                status = SEEN if (first_run or mine) else ASKED
                row = add_comment(self.db, c["id"], mid, c.get("username", ""), c.get("text", ""),
                                  c.get("timestamp", ""), status)
                if status == ASKED:
                    await self._ask(row)
                    new += 1
            self.db.set(key, count)
        if first_run:
            self.db.set("comments_initialized", "1")
        return new

    async def _ask(self, c) -> None:
        if self.drafter:
            draft = await self.drafter.draft(self._captions.get(c.media_id, ""), c.username, c.text)
            if draft:
                update_comment(self.db, c.id, draft=draft)
                c = get_comment(self.db, c.id)
        mid = await self.notifier.send(self._text(c), comment_buttons(c.id, bool(c.draft)))
        update_comment(self.db, c.id, tg_message_id=mid)

    async def _edit(self, c, text, buttons=None):
        mid = await self.notifier.edit(c.tg_message_id, text, buttons)
        if mid != c.tg_message_id:
            update_comment(self.db, c.id, tg_message_id=mid)

    async def approve(self, cid: int) -> str:
        c = get_comment(self.db, cid)
        if not c or c.status != ASKED or not c.draft:
            return "Bu izohga javob yuborib bo'lmaydi."
        update_comment(self.db, cid, status="sending")
        try:
            rid = await self.ig.reply_comment(c.ig_id, c.draft)
        except Exception as e:  # noqa: BLE001
            update_comment(self.db, cid, status=ASKED, error=str(e))
            await self._edit(c, self._text(c, f"❌ Javob yuborilmadi: {html.escape(str(e))}"),
                             comment_buttons(cid, True))
            return "Xato"
        update_comment(self.db, cid, status=REPLIED, reply_id=rid)
        await self._edit(get_comment(self.db, cid), self._text(c, "✅ Javob Instagram'da chiqdi."))
        return "Yuborildi"

    async def set_draft(self, cid: int, text: str) -> bool:
        c = get_comment(self.db, cid)
        if not c or c.status != ASKED:
            return False
        update_comment(self.db, cid, draft=text.strip())
        c = get_comment(self.db, cid)
        await self._edit(c, self._text(c, "Yangi javob tayyor. Yuboraymi?"), comment_buttons(cid, True))
        return True

    async def skip(self, cid: int) -> str:
        c = get_comment(self.db, cid)
        if not c or c.status != ASKED:
            return "Bu izoh endi kutmayapti."
        update_comment(self.db, cid, status=SKIPPED)
        await self._edit(c, self._text(c, "⏭ Javobsiz qoldirildi."))
        return "O'tkazildi"
