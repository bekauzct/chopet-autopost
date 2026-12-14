"""data/inbox/ papkasidan postlarni olish.

Har post alohida papka: ichida rasm(lar)/video va caption.txt (izoh). Fayllar nomi bo'yicha
tartiblanadi (01.jpg, 02.jpg ...). Papka oxirgi o'zgarishdan 60 soniya o'tgach olinadi,
shunda yarim ko'chirilgan papka olinib qolmaydi.
"""
from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path

from .media import media_kind

log = logging.getLogger(__name__)

CAPTION_NAMES = ("caption.txt", "izoh.txt")


def ready_folders(inbox: Path, min_age: float = 60.0) -> list[Path]:
    if not inbox.is_dir():
        return []
    out = []
    now = time.time()
    for d in sorted(inbox.iterdir()):
        if not d.is_dir() or d.name.startswith(("_", ".")):
            continue
        files = [f for f in d.rglob("*") if f.is_file()]
        if not files:
            continue
        newest = max(f.stat().st_mtime for f in files + [d])
        if now - newest >= min_age:
            out.append(d)
    return out


def read_folder(d: Path) -> tuple[list[Path], str]:
    media = sorted((f for f in d.iterdir() if f.is_file() and media_kind(f)), key=lambda f: f.name)
    caption = ""
    for n in CAPTION_NAMES:
        if (d / n).is_file():
            caption = (d / n).read_text(encoding="utf-8").strip()
            break
    return media, caption


def archive(d: Path, ok: bool) -> Path:
    target_root = d.parent / ("_olindi" if ok else "_xato")
    target_root.mkdir(exist_ok=True)
    target = target_root / f"{d.name}-{int(time.time())}"
    shutil.move(str(d), target)
    return target


async def scan(service, inbox: Path, min_age: float = 60.0) -> int:
    """Tayyor papkalarni navbatga qo'shadi. Qo'shilganlar sonini qaytaradi."""
    import html
    added = 0
    for d in ready_folders(inbox, min_age):
        files, caption = read_folder(d)
        try:
            post, warns = await service.add_post(files, caption)
        except Exception as e:  # noqa: BLE001
            archive(d, ok=False)
            await service.notifier.say(f"❌ «{html.escape(d.name)}» papkasini qo'shib bo'lmadi: {html.escape(str(e))}")
            continue
        archive(d, ok=True)
        added += 1
        msg = f"📥 «{html.escape(d.name)}» navbatga qo'shildi: post #{post.id}"
        if warns:
            msg += "\n⚠️ " + "\n⚠️ ".join(html.escape(w) for w in warns)
        await service.notifier.say(msg)
    return added
