"""Fayllarni Instagram talablariga moslash: rasm -> JPEG, nisbatni tekshirish, videoni tekshirish."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageOps

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".heic", ".tif", ".tiff"}
VIDEO_EXT = {".mp4", ".mov", ".m4v"}

MIN_RATIO = 4 / 5      # eng baland rasm (4:5)
MAX_RATIO = 1.91       # eng keng rasm (1.91:1)
MAX_WIDTH = 1440
MAX_CAROUSEL = 10
CAPTION_MAX = 2200
HASHTAG_MAX = 30


class MediaError(Exception):
    pass


def media_kind(path: Path) -> str | None:
    ext = path.suffix.lower()
    if ext in IMAGE_EXT:
        return "IMAGE"
    if ext in VIDEO_EXT:
        return "VIDEO"
    return None


def check_caption(caption: str) -> list[str]:
    """Izoh Instagram cheklovlariga to'g'ri kelmasa, ogohlantirishlar ro'yxati."""
    warns = []
    if len(caption) > CAPTION_MAX:
        warns.append(f"Izoh {len(caption)} belgi, Instagram ko'pi bilan {CAPTION_MAX} ta qabul qiladi.")
    tags = sum(1 for w in caption.split() if w.startswith("#"))
    if tags > HASHTAG_MAX:
        warns.append(f"Izohda {tags} ta heshteg bor, Instagram ko'pi bilan {HASHTAG_MAX} ta qabul qiladi.")
    return warns


def prepare_image(src: Path, dest: Path, pad: bool = True) -> list[str]:
    """Rasmni JPEG ga o'giradi, juda baland yoki keng bo'lsa oq fon bilan to'ldiradi (story uchun to'ldirmaydi)."""
    warns = []
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, "white")
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        w, h = im.size
        ratio = w / h
        if not pad:
            pass
        elif ratio < MIN_RATIO - 0.005:
            new_w = round(h * MIN_RATIO)
            canvas = Image.new("RGB", (new_w, h), "white")
            canvas.paste(im, ((new_w - w) // 2, 0))
            im = canvas
            warns.append(f"{src.name}: juda baland edi, yon tomonlari oq bilan 4:5 ga to'ldirildi.")
        elif ratio > MAX_RATIO + 0.005:
            new_h = round(w / MAX_RATIO)
            canvas = Image.new("RGB", (w, new_h), "white")
            canvas.paste(im, (0, (new_h - h) // 2))
            im = canvas
            warns.append(f"{src.name}: juda keng edi, tepa-pasti oq bilan to'ldirildi.")
        if im.width > MAX_WIDTH:
            im = im.resize((MAX_WIDTH, round(im.height * MAX_WIDTH / im.width)), Image.LANCZOS)
        dest.parent.mkdir(parents=True, exist_ok=True)
        im.save(dest, "JPEG", quality=95, optimize=True)
    return warns


def probe_video(path: Path) -> dict | None:
    if not shutil.which("ffprobe"):
        return None
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "format=duration,size:stream=codec_type,codec_name,width,height",
             "-of", "json", str(path)],
            capture_output=True, text=True, timeout=60, check=True,
        ).stdout
        return json.loads(out)
    except (subprocess.SubprocessError, json.JSONDecodeError):
        return None


def check_video(path: Path, in_carousel: bool) -> list[str]:
    warns = []
    info = probe_video(path)
    if info is None:
        return warns
    fmt = info.get("format", {})
    dur = float(fmt.get("duration") or 0)
    size_mb = int(fmt.get("size") or 0) / 1e6
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if v is None:
        raise MediaError(f"{path.name}: video oqimi topilmadi.")
    if v.get("codec_name") not in ("h264", "hevc"):
        warns.append(f"{path.name}: kodek {v.get('codec_name')}, Instagram H.264 ni yaxshi qabul qiladi.")
    if a is not None and a.get("codec_name") != "aac":
        warns.append(f"{path.name}: ovoz kodeki {a.get('codec_name')}, Instagram AAC ni yaxshi qabul qiladi.")
    if dur and dur < 3:
        warns.append(f"{path.name}: {dur:.1f} s, Reels kamida 3 soniya bo'lishi kerak.")
    if in_carousel and dur > 60:
        warns.append(f"{path.name}: karuseldagi video 60 soniyadan uzun ({dur:.0f} s).")
    if not in_carousel and dur > 15 * 60:
        warns.append(f"{path.name}: Reels 15 daqiqadan uzun bo'lmasin ({dur/60:.1f} daq).")
    if size_mb > 300:
        warns.append(f"{path.name}: hajmi {size_mb:.0f} MB, 300 MB dan oshmasin.")
    w, h = v.get("width"), v.get("height")
    if w and h and not in_carousel and abs(w / h - 9 / 16) > 0.02:
        warns.append(f"{path.name}: o'lchami {w}x{h}, Reels uchun 9:16 (1080x1920) tavsiya qilinadi.")
    return warns


def check_story_video(path: Path) -> list[str]:
    info = probe_video(path)
    if info is None:
        return []
    dur = float(info.get("format", {}).get("duration") or 0)
    warns = []
    if dur and not 3 <= dur <= 60:
        warns.append(f"{path.name}: {dur:.0f} s. Story videosi 3–60 soniya bo'lishi kerak.")
    return warns


def prepare_post(src_files: list[Path], dest_dir: Path,
                 story: bool = False) -> tuple[str, list[tuple[str, str]], list[str]]:
    """Fayllarni dest_dir ga tayyorlaydi. Qaytaradi: (post turi, [(yo'l, IMAGE|VIDEO)], ogohlantirishlar)."""
    if not src_files:
        raise MediaError("Fayl yo'q.")
    if story:
        if len(src_files) != 1:
            raise MediaError("Story uchun bitta rasm yoki video yuboring.")
        f = src_files[0]
        k = media_kind(f)
        if k is None:
            raise MediaError(f"{f.name}: bu turdagi fayl qo'llab-quvvatlanmaydi (rasm yoki mp4/mov kerak).")
        dest_dir.mkdir(parents=True, exist_ok=True)
        if k == "IMAGE":
            dest = dest_dir / "01.jpg"
            warns = prepare_image(f, dest, pad=False)
        else:
            dest = dest_dir / f"01{f.suffix.lower()}"
            if f.resolve() != dest.resolve():
                shutil.copyfile(f, dest)
            warns = check_story_video(dest)
        return "STORY", [(str(dest), k)], warns
    if len(src_files) > MAX_CAROUSEL:
        raise MediaError(f"Karuselda ko'pi bilan {MAX_CAROUSEL} ta fayl bo'ladi, {len(src_files)} ta berildi.")
    kinds = []
    for f in src_files:
        k = media_kind(f)
        if k is None:
            raise MediaError(f"{f.name}: bu turdagi fayl qo'llab-quvvatlanmaydi (rasm yoki mp4/mov kerak).")
        kinds.append(k)
    carousel = len(src_files) > 1
    dest_dir.mkdir(parents=True, exist_ok=True)
    out: list[tuple[str, str]] = []
    warns: list[str] = []
    ratios = []
    for i, (f, k) in enumerate(zip(src_files, kinds), start=1):
        if k == "IMAGE":
            dest = dest_dir / f"{i:02d}.jpg"
            warns += prepare_image(f, dest)
            with Image.open(dest) as im:
                ratios.append(im.width / im.height)
        else:
            dest = dest_dir / f"{i:02d}{f.suffix.lower()}"
            if f.resolve() != dest.resolve():
                shutil.copyfile(f, dest)
            warns += check_video(dest, in_carousel=carousel)
        out.append((str(dest), k))
    if carousel and ratios and max(ratios) - min(ratios) > 0.02:
        warns.append("Karusel rasmlari nisbati har xil: Instagram hammasini birinchi rasm nisbatiga kesadi.")
    kind = "CAROUSEL" if carousel else ("IMAGE" if kinds[0] == "IMAGE" else "REELS")
    return kind, out, warns
