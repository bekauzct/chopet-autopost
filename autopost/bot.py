"""Telegram bot: egasiga tasdiqlash so'rovlari, tugmalar va fayl qabul qilish."""
from __future__ import annotations

import asyncio
import html
import logging
import tempfile
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import (CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup,
                           InputMediaPhoto, InputMediaVideo, Message)

from .db import Post
from .service import AutoPost, Buttons

log = logging.getLogger(__name__)

TG_UPLOAD_LIMIT = 50 * 1024 * 1024    # bot yuboradigan fayl chegarasi
TG_DOWNLOAD_LIMIT = 20 * 1024 * 1024  # bot yuklab oladigan fayl chegarasi
MEDIA_GROUP_WAIT = 2.0

HELP = (
    "<b>Chop.et avto-post</b>\n\n"
    "Har kuni belgilangan vaqtlardan oldin navbatdagi postni sizga yuboraman. "
    "✅ bossangiz, vaqti kelganda Instagram'ga joylayman. Tasdiqlamasangiz, hech narsa joylanmaydi.\n\n"
    "<b>Post qo'shish:</b> rasm, video yoki albom (2–10 ta) yuboring. Izohni fayl ostiga yozing. "
    "Sifat yo'qolmasligi uchun «fayl» (document) sifatida yuborgan ma'qul.\n\n"
    "<b>Izohlar:</b> Instagram'dagi yangi izohni javob qoralamasi bilan yuboraman. "
    "Javob faqat siz «Javobni yuborish»ni bossangiz chiqadi.\n\n"
    "/navbat — navbatdagi postlar\n"
    "/holat — keyingi vaqt va hisob\n"
    "/hozir — navbatdagi postni hozir joylash uchun so'rash\n"
    "/izoh 12 — 12-postning izohini o'zgartirish\n"
    "/ochir 12 — 12-postni navbatdan o'chirish\n"
    "/statistika — statistikani hozir yig'ib jadvalga yozish\n"
    "/bekor — izoh yozishni bekor qilish"
)


def keyboard(buttons: Buttons | None) -> InlineKeyboardMarkup | None:
    if not buttons:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, callback_data=d) for t, d in row] for row in buttons
    ])


class TelegramNotifier:
    def __init__(self, bot: Bot, owner_id: int):
        self.bot = bot
        self.owner_id = owner_id

    async def _send_preview(self, post: Post) -> None:
        try:
            files = [m for m in post.media if Path(m.path).stat().st_size <= TG_UPLOAD_LIMIT]
            if len(files) < len(post.media):
                await self.bot.send_message(self.owner_id, "(Ba'zi fayllar Telegram uchun juda katta, ko'rsatilmadi.)")
            if not files:
                return
            if len(files) == 1:
                m = files[0]
                f = FSInputFile(m.path)
                if m.kind == "IMAGE":
                    await self.bot.send_photo(self.owner_id, f)
                else:
                    await self.bot.send_video(self.owner_id, f, supports_streaming=True)
            else:
                group = [InputMediaPhoto(media=FSInputFile(m.path)) if m.kind == "IMAGE"
                         else InputMediaVideo(media=FSInputFile(m.path)) for m in files]
                await self.bot.send_media_group(self.owner_id, group)
        except Exception:  # noqa: BLE001
            log.exception("Ko'rinishni yuborib bo'lmadi")

    async def ask_approval(self, post: Post, text: str, buttons: Buttons) -> int | None:
        await self._send_preview(post)
        msg = await self.bot.send_message(self.owner_id, text, reply_markup=keyboard(buttons),
                                          disable_web_page_preview=True)
        return msg.message_id

    async def mark(self, post: Post, text: str, buttons: Buttons | None = None) -> int | None:
        if post.tg_message_id:
            try:
                await self.bot.edit_message_text(text, chat_id=self.owner_id, message_id=post.tg_message_id,
                                                 reply_markup=keyboard(buttons), disable_web_page_preview=True)
                return post.tg_message_id
            except TelegramBadRequest as e:
                if "not modified" in str(e):
                    return post.tg_message_id
                log.warning("Xabarni tahrirlab bo'lmadi: %s", e)
        msg = await self.bot.send_message(self.owner_id, text, reply_markup=keyboard(buttons),
                                          disable_web_page_preview=True)
        return msg.message_id

    async def send(self, text: str, buttons: Buttons | None = None) -> int:
        msg = await self.bot.send_message(self.owner_id, text, reply_markup=keyboard(buttons),
                                          disable_web_page_preview=True)
        return msg.message_id

    async def edit(self, message_id: int | None, text: str, buttons: Buttons | None = None) -> int:
        if message_id:
            try:
                await self.bot.edit_message_text(text, chat_id=self.owner_id, message_id=message_id,
                                                 reply_markup=keyboard(buttons), disable_web_page_preview=True)
                return message_id
            except TelegramBadRequest as e:
                if "not modified" in str(e):
                    return message_id
        return await self.send(text, buttons)

    async def say(self, text: str, buttons: Buttons | None = None) -> None:
        await self.bot.send_message(self.owner_id, text, reply_markup=keyboard(buttons),
                                    disable_web_page_preview=True)


def build_router(service: AutoPost, owner_id: int, comments=None, insights=None) -> Router:
    router = Router()
    # Faqat egasi: boshqalarning xabari va tugma bosishi e'tiborsiz qoladi
    router.message.filter(F.from_user.id == owner_id, F.chat.type == "private")
    router.callback_query.filter(F.from_user.id == owner_id)

    # ("post", id) yoki ("comment", id): keyingi matn shu narsaga yoziladi
    state: dict[str, tuple[str, int] | None] = {"editing": None}
    groups: dict[str, list[Message]] = {}

    @router.message(CommandStart())
    @router.message(Command("yordam", "help"))
    async def start(m: Message):
        await m.answer(HELP)

    @router.message(Command("navbat"))
    async def queue(m: Message):
        await m.answer(service.queue_text())

    @router.message(Command("holat"))
    async def status(m: Message):
        await m.answer(service.status_text())

    @router.message(Command("hozir"))
    async def now(m: Message):
        p = await service.offer_now()
        if p is None:
            return  # xabarni service o'zi yubordi

    @router.message(Command("bekor"))
    async def cancel(m: Message):
        state["editing"] = None
        await m.answer("Bekor qilindi.")

    def _id(cmd: CommandObject) -> int | None:
        try:
            return int((cmd.args or "").strip().lstrip("#"))
        except ValueError:
            return None

    @router.message(Command("izoh"))
    async def edit_cmd(m: Message, command: CommandObject):
        pid = _id(command)
        if pid is None:
            await m.answer("Masalan: /izoh 12")
            return
        state["editing"] = ("post", pid)
        await m.answer(f"Post #{pid} uchun yangi izohni yuboring. Bekor qilish: /bekor")

    @router.message(Command("ochir"))
    async def del_cmd(m: Message, command: CommandObject):
        pid = _id(command)
        if pid is None:
            await m.answer("Masalan: /ochir 12")
            return
        await m.answer(await service.delete(pid))

    # ---- tugmalar ----
    @router.callback_query(F.data.regexp(r"^(ap|ed|lt|dl|rt|un):\d+$"))
    async def on_button(cb: CallbackQuery):
        action, pid = cb.data.split(":")
        pid = int(pid)
        if action == "ed":
            state["editing"] = ("post", pid)
            await cb.answer()
            await cb.message.answer(f"Post #{pid} uchun yangi izohni yuboring. Bekor qilish: /bekor")
            return
        handler = {"ap": service.approve, "lt": service.later, "dl": service.delete,
                   "rt": service.retry, "un": service.unapprove}[action]
        result = await handler(pid)
        await cb.answer(result)

    @router.callback_query(F.data.regexp(r"^(ca|ce|cs):\d+$"))
    async def on_comment_button(cb: CallbackQuery):
        action, cid = cb.data.split(":")
        cid = int(cid)
        if comments is None:
            await cb.answer("Izohlar o'chirilgan")
            return
        if action == "ce":
            state["editing"] = ("comment", cid)
            await cb.answer()
            await cb.message.answer("Javob matnini yuboring. U darhol chiqmaydi: keyin «Javobni yuborish»ni "
                                    "bosasiz. Bekor qilish: /bekor")
            return
        result = await (comments.approve(cid) if action == "ca" else comments.skip(cid))
        await cb.answer(result)

    @router.message(Command("statistika"))
    async def stats(m: Message):
        if insights is None:
            await m.answer("Statistika o'chirilgan (INSIGHTS_ENABLED=0 yoki sinov rejimi).")
            return
        await m.answer("Statistika yig'ilmoqda…")
        try:
            await m.answer(await insights.run(service.clock()))
        except Exception as e:  # noqa: BLE001
            await m.answer(f"❌ Statistikani olib bo'lmadi: {html.escape(str(e))}")

    # ---- fayllar ----
    async def download(m: Message, folder: Path) -> Path:
        if m.photo:
            obj, name = m.photo[-1], "rasm.jpg"
        elif m.video:
            obj, name = m.video, m.video.file_name or "video.mp4"
        elif m.document:
            obj, name = m.document, m.document.file_name or "fayl"
        else:
            raise ValueError("Bu xabarda fayl yo'q")
        if obj.file_size and obj.file_size > TG_DOWNLOAD_LIMIT:
            raise ValueError(
                f"{name}: {obj.file_size // (1024*1024)} MB. Telegram bot 20 MB dan katta faylni yuklab ololmaydi. "
                "Kattaroq faylni serverdagi inbox papkasiga qo'ying (qo'llanmaga qarang).")
        dest = folder / f"{m.message_id:012d}_{Path(name).name}"
        await m.bot.download(obj, destination=dest)
        return dest

    async def add_from(messages: list[Message]):
        messages = sorted(messages, key=lambda x: x.message_id)
        caption = next((x.caption for x in messages if x.caption), "") or ""
        reply_to = messages[0]
        with tempfile.TemporaryDirectory() as tmp:
            try:
                files = [await download(x, Path(tmp)) for x in messages]
                post, warns = await service.add_post(files, caption)
            except Exception as e:  # noqa: BLE001
                await reply_to.reply(f"❌ Qo'shib bo'lmadi: {html.escape(str(e))}")
                return
        n = len(service.db.queue())
        text = f"✅ Navbatga qo'shildi: post #{post.id} ({post.kind}). Navbatda {n} ta post."
        if not caption:
            text += f"\nIzoh yo'q. Qo'shish uchun: /izoh {post.id}"
        if warns:
            text += "\n⚠️ " + "\n⚠️ ".join(html.escape(w) for w in warns)
        await reply_to.reply(text)

    async def flush_group(gid: str):
        await asyncio.sleep(MEDIA_GROUP_WAIT)
        msgs = groups.pop(gid, [])
        if msgs:
            await add_from(msgs)

    @router.message(F.photo | F.video | F.document)
    async def on_media(m: Message):
        if m.media_group_id:
            gid = m.media_group_id
            first = gid not in groups
            groups.setdefault(gid, []).append(m)
            if first:
                asyncio.create_task(flush_group(gid))
            return
        await add_from([m])

    @router.message(F.text)
    async def on_text(m: Message):
        target = state["editing"]
        if target is None or m.text.startswith("/"):
            await m.answer("Post qo'shish uchun rasm yoki video yuboring. Yordam: /yordam")
            return
        state["editing"] = None
        kind, pid = target
        if kind == "comment":
            ok = await comments.set_draft(pid, m.text)
            if not ok:
                await m.answer("Bu izoh endi javob kutmayapti.")
            return
        warns = await service.set_caption(pid, m.text)
        msg = f"✏️ Post #{pid} izohi yangilandi."
        if warns:
            msg += "\n⚠️ " + "\n⚠️ ".join(html.escape(w) for w in warns)
        await m.answer(msg)

    return router
