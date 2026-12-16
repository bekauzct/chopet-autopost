"""Qo'lda boshqarish paneli: /panel/ (parol bilan, faqat https subdomen orqali).

Sahifalar oddiy HTML, telefonda ham qulay. Tashqi skript va shriftlar yo'q.
"""
from __future__ import annotations

import csv
import hmac
import html
import io
import time
from collections import defaultdict
from urllib.parse import urlparse

from aiohttp import BasicAuth, web

from .panel import KINDS, SOURCES, WORK_TYPES, PanelError, PanelStore, entry_short, fmt_num, today_in, verify_password

MAX_FILES = 10
MAX_FIELD = 20_000
MAX_TOTAL = 80 * 1024 * 1024
FAIL_LIMIT = 10
FAIL_WINDOW = 15 * 60
E = html.escape

CSS = """
*{box-sizing:border-box}body{font:16px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;
background:#f6f6f4;color:#1d1d1b}a{color:#0b5cad}header{background:#1d1d1b;color:#fff;padding:12px 16px;
display:flex;gap:14px;flex-wrap:wrap;align-items:center}header a{color:#fff;text-decoration:none;opacity:.85}
header b{margin-right:auto}main{max-width:900px;margin:0 auto;padding:16px}.card{background:#fff;
border:1px solid #e3e3df;border-radius:12px;padding:16px;margin:0 0 14px}.row{display:flex;gap:12px;
flex-wrap:wrap}.big{flex:1 1 160px}.big .n{font-size:30px;font-weight:650}.muted{color:#6b6b66;font-size:14px}
.btn{display:inline-block;background:#1d1d1b;color:#fff;border:0;border-radius:9px;padding:10px 14px;
font-size:15px;text-decoration:none;cursor:pointer;margin:2px 4px 2px 0}.btn.l{background:#fff;color:#1d1d1b;
border:1px solid #c9c9c4}.btn.r{background:#b3261e}label{display:block;font-weight:600;margin:12px 0 4px}
input,select,textarea{width:100%;padding:10px;border:1px solid #c9c9c4;border-radius:8px;font:inherit;
background:#fff}textarea{min-height:90px}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));
gap:0 12px}.tag{display:inline-block;font-size:12px;border-radius:6px;padding:1px 7px;background:#ecece8;
margin-right:6px}.ok{background:#dff3e4;color:#14532d}.warn{background:#fdf0d5;color:#7a4b00}
.err{background:#fde2e1;color:#7f1d1d;padding:10px 12px;border-radius:8px}ul.list{list-style:none;padding:0;
margin:0}ul.list li{padding:10px 0;border-top:1px solid #eee}ul.list li:first-child{border-top:0}
.shots{display:flex;gap:10px;flex-wrap:wrap}.shots img{width:150px;height:auto;border-radius:8px;
border:1px solid #ddd}.help{background:#f1f6fc;border-left:4px solid #0b5cad;padding:10px 12px;
border-radius:6px;font-size:15px}svg{width:100%;height:140px}h1{font-size:22px;margin:4px 0 14px}
h2{font-size:18px;margin:0 0 8px}form.inline{display:inline}
"""

HELP = {
    "akkaunt": "Instagram ilovasi → profil → <b>Professional dashboard</b> (yoki ☰ → Insights) → "
               "<b>Account insights</b>. Davrni «Last 7 days» yoki «Yesterday» qilib, «Accounts reached», "
               "«Accounts engaged», «Total followers» ekranlarini skrinshot qiling. Raqamlarni o'zingiz yozasiz "
               "yoki faqat rasmni yuklab, Claude'dan to'ldirishni so'raysiz.",
    "post": "Postni oching → pastidagi <b>View insights</b>. Reels'da: ⋯ → <b>Insights</b>. Bir-ikki skrinshot "
            "yetadi. Havolani post ⋯ → «Copy link» bilan oling. Post joylanganidan 2–3 kun o'tib kiritsangiz, "
            "raqamlar barqaror bo'ladi.",
    "story": "Story faqat 24 soat ko'rinadi, statistikasi esa arxivda qoladi: profil → ☰ → <b>Archive</b> → "
             "story → pastga suring (Insights). Yo'qolmasidan oldin skrinshot qilib oling.",
    "ish": "Instagram'da qilgan ishingizni bir qatorda yozing: nima qildingiz, qaysi post, natija. "
           "Masalan: «Vizitka narxlari haqida karusel joylandi, 3 ta izohga javob berildi».",
}


class Panel:
    def __init__(self, store: PanelStore, password_hash: str, tz, auto: bool = False):
        self.store = store
        self.password_hash = password_hash
        self.tz = tz
        self.auto = auto
        self.fails: dict[str, list[float]] = defaultdict(list)
        self.csrf = hmac.new(password_hash.encode(), b"chopet-panel-csrf", "sha256").hexdigest()[:40]

    # ---------- himoya ----------
    def _ip(self, request: web.Request) -> str:
        if request.remote in ("127.0.0.1", "::1"):
            return request.headers.get("X-Real-IP", request.remote or "?")
        return request.remote or "?"

    def check_auth(self, request: web.Request) -> None:
        ip = self._ip(request)
        now = time.monotonic()
        self.fails[ip] = [t for t in self.fails[ip] if now - t < FAIL_WINDOW]
        if len(self.fails[ip]) >= FAIL_LIMIT:
            raise web.HTTPTooManyRequests(text="Ko'p marta noto'g'ri parol. 15 daqiqadan keyin urinib ko'ring.")
        header = request.headers.get("Authorization", "")
        ok = False
        if header:
            try:
                ok = verify_password(BasicAuth.decode(header).password, self.password_hash)
            except ValueError:
                ok = False
            if not ok:
                self.fails[ip].append(now)
        if not ok:
            raise web.HTTPUnauthorized(headers={"WWW-Authenticate": 'Basic realm="Chop.et panel", charset="UTF-8"'},
                                       text="Parol kerak.")

    def check_post(self, request: web.Request, form: dict) -> None:
        origin = request.headers.get("Origin")
        if origin and origin != "null" and urlparse(origin).netloc != request.host:
            raise web.HTTPForbidden(text="Boshqa saytdan yuborilgan so'rov.")
        if not hmac.compare_digest(str(form.get("csrf", "")), self.csrf):
            raise web.HTTPForbidden(text="Sahifa eskirgan. Qayta ochib, yana yuboring.")

    async def read_form(self, request: web.Request) -> tuple[dict, list[bytes]]:
        """multipart yoki oddiy forma. Rasm fayllari alohida ro'yxatda."""
        fields: dict[str, str | list] = {}
        files: list[bytes] = []
        total = 0
        if request.content_type == "multipart/form-data":
            reader = await request.multipart()
            while (part := await reader.next()) is not None:
                if part.filename is not None:
                    buf = bytearray()
                    while chunk := await part.read_chunk(256 * 1024):
                        buf += chunk
                        total += len(chunk)
                        if len(buf) > 15 * 1024 * 1024 or total > MAX_TOTAL:
                            raise web.HTTPRequestEntityTooLarge(max_size=MAX_TOTAL, actual_size=total)
                    if buf:
                        if len(files) >= MAX_FILES:
                            raise web.HTTPBadRequest(text=f"Bir martada ko'pi bilan {MAX_FILES} ta rasm.")
                        files.append(bytes(buf))
                else:
                    val = (await part.read(decode=True)).decode("utf-8", "replace")
                    total += len(val)
                    if len(val) > MAX_FIELD or total > MAX_TOTAL:
                        raise web.HTTPRequestEntityTooLarge(max_size=MAX_FIELD, actual_size=len(val))
                    fields[part.name] = val
        else:
            post = await request.post()
            fields = {k: str(v) for k, v in post.items()}
        self.check_post(request, fields)
        return fields, files

    # ---------- sahifa qolipi ----------
    def page(self, title: str, body: str, status: int = 200) -> web.Response:
        mode = ('<span class="tag ok">avtomatik</span>' if self.auto
                else '<span class="tag warn">qo\'lda</span>')
        doc = f"""<!doctype html><html lang="uz"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>{E(title)} · Chop.et panel</title><style>{CSS}</style></head><body>
<header><b>Chop.et panel {mode}</b><a href="/panel/">Bosh sahifa</a><a href="/panel/yangi?tur=akkaunt">+ Statistika</a>
<a href="/panel/yangi?tur=post">+ Post</a><a href="/panel/yangi?tur=ish">+ Ish</a><a href="/panel/yoriqnoma">Yo'riqnoma</a></header>
<main>{body}</main></body></html>"""
        return web.Response(text=doc, content_type="text/html", status=status, headers=self.headers())

    @staticmethod
    def headers() -> dict:
        return {"Cache-Control": "no-store", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; "
                                           "script-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'"}

    def csrf_input(self) -> str:
        return f'<input type="hidden" name="csrf" value="{self.csrf}">'

    # ---------- sahifalar ----------
    async def home(self, request: web.Request) -> web.Response:
        self.check_auth(request)
        kind = request.query.get("tur", "")
        kind = kind if kind in KINDS else ""
        today = today_in(self.tz)
        s = self.store.summary(today)
        ch7 = s["ozgarish_7_kun"]
        reminder = ""
        if not s["bugun_statistika_bor"]:
            reminder = ('<div class="card warn" style="background:#fdf0d5">Bugungi akkaunt statistikasi hali '
                        'kiritilmagan. <a href="/panel/yangi?tur=akkaunt">Hozir kiritish</a></div>')
        mode = ("Instagram tokeni ulangan: kunlik statistika har kuni o'zi yoziladi. Qo'lda yozuvlar ham qoladi."
                if self.auto else "Hozir qo'lda rejim: statistika va ishlarni o'zingiz kiritasiz. Meta app ulangach, "
                "kunlik statistika shu yerga o'zi tushadi (<a href=\"/panel/yoriqnoma#avto\">qanday</a>).")
        filt = " ".join(
            f'<a class="btn {"" if k == kind else "l"}" href="/panel/?tur={k}">{E(v[0].split(" ")[0])}</a>'
            for k, v in KINDS.items())
        filt = f'<a class="btn {"" if not kind else "l"}" href="/panel/">Hammasi</a> ' + filt
        items = "".join(self.entry_li(e) for e in self.store.list(kind, limit=60)) or \
            '<li class="muted">Hali yozuv yo\'q. Yuqoridagi «+ Statistika» dan boshlang.</li>'
        top = "".join(f'<li><a href="/panel/yozuv/{t["id"]}">{E(t["sarlavha"] or "Post")}</a> '
                      f'<span class="muted">{E(t["sana"])} · {fmt_num(t["views"])} ko\'rish</span></li>'
                      for t in s["eng_kop_korilgan_postlar"])
        top_card = (f'<div class="card"><h2>Oxirgi 30 kunda eng ko\'p ko\'rilgan postlar</h2>'
                    f'<ul class="list">{top}</ul></div>') if top else ""
        body = f"""<h1>Instagram: Chop.et</h1>{reminder}
<div class="row"><div class="card big"><div class="muted">Obunachilar</div>
<div class="n">{fmt_num(s['obunachilar']) if s['obunachilar'] is not None else '—'}</div>
<div class="muted">{E(s.get('oxirgi_sana', ''))}</div></div>
<div class="card big"><div class="muted">7 kunda o'zgarish</div><div class="n">{sign(ch7)}</div>
<div class="muted">30 kunda: {sign(s['ozgarish_30_kun'])}</div></div></div>
<div class="card"><h2>Obunachilar</h2>{self.chart()}</div>
<div class="card"><p class="muted" style="margin:0">{mode}</p></div>
{top_card}
<div class="card"><h2>Yozuvlar</h2><p>{filt}</p><ul class="list">{items}</ul>
<p class="muted"><a href="/panel/eksport.csv">Hammasini CSV qilib yuklab olish</a></p></div>"""
        return self.page("Bosh sahifa", body)

    def entry_li(self, e) -> str:
        src = "" if e.source == "qolda" else f'<span class="tag">{E(SOURCES.get(e.source, e.source))}</span>'
        pics = f' · 📷 {len(e.files)}' if e.files else ""
        title = e.title or e.kind_name
        nums = entry_short(e)
        note = E(e.note[:140]) if e.kind == "ish" and e.note else ""
        return (f'<li><span class="tag">{E(e.kind_name.split(" ")[0])}</span>{src}'
                f'<a href="/panel/yozuv/{e.id}">{E(title)}</a> <span class="muted">{E(e.day)}{pics}</span>'
                f'{f"<div class=muted>{E(nums)}</div>" if nums else ""}{f"<div class=muted>{note}</div>" if note else ""}</li>')

    def chart(self) -> str:
        pts = self.store.followers_series(60)
        if len(pts) < 2:
            return '<p class="muted">Grafik uchun kamida 2 kunlik «Obunachilar soni» kerak.</p>'
        vals = [v for _, v in pts]
        lo, hi = min(vals), max(vals)
        span = (hi - lo) or 1
        w, h, pad = 600, 130, 8
        xy = [(pad + i * (w - 2 * pad) / (len(vals) - 1), h - pad - (v - lo) * (h - 2 * pad) / span)
              for i, v in enumerate(vals)]
        path = " ".join(f"{x:.1f},{y:.1f}" for x, y in xy)
        return (f'<svg viewBox="0 0 {w} {h}" preserveAspectRatio="none" role="img" aria-label="Obunachilar grafigi">'
                f'<polyline fill="none" stroke="#0b5cad" stroke-width="2.5" points="{path}"/></svg>'
                f'<div class="muted">{E(pts[0][0])}: {fmt_num(vals[0])} → {E(pts[-1][0])}: {fmt_num(vals[-1])} '
                f'(eng kami {fmt_num(lo)}, eng ko\'pi {fmt_num(hi)})</div>')

    def form_html(self, kind: str, e=None, error: str = "") -> str:
        name, fields = KINDS[kind]
        day = e.day if e else today_in(self.tz)
        action = f"/panel/yozuv/{e.id}" if e else "/panel/yangi"
        nums = e.numbers if e else {}
        title_input = ""
        if kind == "ish":
            cur = e.title if e else ""
            opts = "".join(f'<option{" selected" if t == cur else ""}>{E(t)}</option>' for t in WORK_TYPES)
            if cur and cur not in WORK_TYPES:
                opts += f'<option selected>{E(cur)}</option>'
            title_input = f'<label>Nima qilindi</label><select name="title">{opts}</select>'
        else:
            ph = {"akkaunt": "masalan: 7 kunlik", "post": "masalan: Vizitka narxlari karuseli",
                  "story": "masalan: Banner aksiyasi story"}[kind]
            title_input = (f'<label>Nomi</label><input name="title" maxlength="300" placeholder="{ph}" '
                           f'value="{E(e.title) if e else ""}">')
        link = "" if kind == "akkaunt" else (
            f'<label>Havola (ixtiyoriy)</label><input name="link" type="url" placeholder="https://www.instagram.com/p/..." '
            f'value="{E(e.link) if e else ""}">')
        num_inputs = "".join(
            f'<div><label>{E(lbl)}</label><input name="n_{k}" inputmode="decimal" autocomplete="off" '
            f'value="{E(fmt_num(nums[k])) if k in nums else ""}"></div>' for k, lbl in fields)
        num_block = (f'<div class="grid">{num_inputs}</div><p class="muted">«1,2K» yoki «3 450» ko\'rinishida ham '
                     f'yozsa bo\'ladi. Bilmaganini bo\'sh qoldiring.</p>') if fields else ""
        err = f'<p class="err">{E(error)}</p>' if error else ""
        return f"""{err}<div class="help">{HELP[kind]}</div>
<form method="post" action="{action}" enctype="multipart/form-data">{self.csrf_input()}
<input type="hidden" name="tur" value="{kind}">
<label>Sana</label><input name="day" type="date" required value="{E(day)}">
{title_input}{link}{num_block}
<label>{"Izoh" if kind != "ish" else "Batafsil"}</label><textarea name="note" maxlength="5000">{E(e.note) if e else ""}</textarea>
<label>Skrinshotlar (ixtiyoriy, {MAX_FILES} tagacha)</label><input type="file" name="rasm" accept="image/*" multiple>
<p><button class="btn" type="submit">Saqlash</button> <a class="btn l" href="/panel/">Bekor qilish</a></p></form>"""

    async def new(self, request: web.Request) -> web.Response:
        self.check_auth(request)
        kind = request.query.get("tur", "akkaunt")
        if kind not in KINDS:
            raise web.HTTPNotFound()
        return self.page(KINDS[kind][0], f"<h1>{E(KINDS[kind][0])}</h1>" + self.form_html(kind))

    def _numbers(self, kind: str, form: dict) -> dict:
        return {k: form.get(f"n_{k}", "") for k, _ in KINDS[kind][1]}

    async def create(self, request: web.Request) -> web.Response:
        self.check_auth(request)
        form, files = await self.read_form(request)
        kind = str(form.get("tur", ""))
        if kind not in KINDS:
            raise web.HTTPBadRequest(text="Tur noto'g'ri.")
        try:
            eid = self.store.add(kind, str(form.get("day", "")), str(form.get("title", "")),
                                 str(form.get("link", "")), self._numbers(kind, form), str(form.get("note", "")))
        except PanelError as ex:
            return self.page(KINDS[kind][0], f"<h1>{E(KINDS[kind][0])}</h1>" + self.form_html(kind, error=str(ex)),
                             status=400)
        bad = self._save_images(eid, files)
        raise web.HTTPSeeOther(f"/panel/yozuv/{eid}" + ("?xato=rasm" if bad else ""))

    def _save_images(self, eid: int, files: list[bytes]) -> int:
        bad = 0
        for data in files:
            try:
                self.store.add_image(eid, data)
            except PanelError:
                bad += 1
        return bad

    async def view(self, request: web.Request) -> web.Response:
        self.check_auth(request)
        e = self._get(request)
        shots = "".join(
            f'<div><a href="/panel/rasm/{fid}" target="_blank" rel="noopener"><img src="/panel/rasm/{fid}" alt="skrinshot"></a>'
            f'<form class="inline" method="post" action="/panel/rasm/{fid}/ochirish" '
            f'onsubmit="return confirm(\'Rasm o\\\'chirilsinmi?\')">{self.csrf_input()}'
            f'<button class="btn l" type="submit">O\'chirish</button></form></div>' for fid in e.files)
        warn = ('<p class="err">Ba\'zi fayllar rasm emas edi yoki juda katta, ular saqlanmadi.</p>'
                if request.query.get("xato") == "rasm" else "")
        src = SOURCES.get(e.source, e.source)
        shots = shots or '<span class="muted">Skrinshot yo\'q.</span>'
        nums = E(entry_short(e)) or '<span class="muted">Raqamlar kiritilmagan.</span>'
        body = f"""<h1>{E(e.title or e.kind_name)}</h1>{warn}
<div class="card"><span class="tag">{E(e.kind_name)}</span><span class="muted">{E(e.day)} · kiritgan: {E(src)}</span>
{f'<p><a href="{E(e.link)}" rel="noopener noreferrer" target="_blank">{E(e.link)}</a></p>' if e.link else ''}
<p>{nums}</p>
{f'<p style="white-space:pre-wrap">{E(e.note)}</p>' if e.note else ''}
<div class="shots">{shots}</div></div>
<div class="card"><h2>Tahrirlash</h2>{self.form_html(e.kind, e)}</div>
<form method="post" action="/panel/yozuv/{e.id}/ochirish" onsubmit="return confirm('Yozuv va uning rasmlari o\\'chirilsinmi?')">
{self.csrf_input()}<button class="btn r" type="submit">Yozuvni o'chirish</button></form>"""
        return self.page(e.title or e.kind_name, body)

    def _get(self, request):
        try:
            e = self.store.get(int(request.match_info["id"]))
        except ValueError:
            e = None
        if e is None:
            raise web.HTTPNotFound(text="Yozuv topilmadi.")
        return e

    async def edit(self, request: web.Request) -> web.Response:
        self.check_auth(request)
        e = self._get(request)
        form, files = await self.read_form(request)
        try:
            self.store.update(e.id, day=str(form.get("day", e.day)), title=str(form.get("title", "")),
                              link=str(form.get("link", "")), numbers=self._numbers(e.kind, form),
                              note=str(form.get("note", "")))
        except PanelError as ex:
            return self.page(e.kind_name, f"<h1>{E(e.title or e.kind_name)}</h1>" + self.form_html(e.kind, e, str(ex)),
                             status=400)
        bad = self._save_images(e.id, files)
        raise web.HTTPSeeOther(f"/panel/yozuv/{e.id}" + ("?xato=rasm" if bad else ""))

    async def remove(self, request: web.Request) -> web.Response:
        self.check_auth(request)
        e = self._get(request)
        await self.read_form(request)
        self.store.delete(e.id)
        raise web.HTTPSeeOther("/panel/")

    async def image(self, request: web.Request) -> web.StreamResponse:
        self.check_auth(request)
        try:
            got = self.store.image(int(request.match_info["fid"]))
        except ValueError:
            got = None
        if not got:
            raise web.HTTPNotFound()
        return web.FileResponse(got[1], headers={**self.headers(), "Content-Type": "image/jpeg"})

    async def image_remove(self, request: web.Request) -> web.Response:
        self.check_auth(request)
        await self.read_form(request)
        try:
            eid = self.store.delete_image(int(request.match_info["fid"]))
        except ValueError:
            eid = None
        raise web.HTTPSeeOther(f"/panel/yozuv/{eid}" if eid else "/panel/")

    async def export(self, request: web.Request) -> web.Response:
        self.check_auth(request)
        keys = []
        for _, fields in KINDS.values():
            keys += [k for k, _ in fields if k not in keys]
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "tur", "sana", "sarlavha", "havola", *keys, "izoh", "manba", "rasmlar_soni"])
        for e in reversed(self.store.list(limit=100_000)):
            w.writerow([e.id, e.kind, e.day, e.title, e.link, *[e.numbers.get(k, "") for k in keys],
                        e.note, e.source, len(e.files)])
        return web.Response(body=("﻿" + buf.getvalue()).encode(), content_type="text/csv", charset="utf-8",
                            headers={**self.headers(), "Content-Disposition": 'attachment; filename="chopet-panel.csv"'})

    async def guide(self, request: web.Request) -> web.Response:
        self.check_auth(request)
        body = f"""<h1>Yo'riqnoma</h1>
<div class="card"><h2>Har kuni (5 daqiqa)</h2><ol>
<li>Kechqurun Instagram → <b>Professional dashboard</b> → <b>Account insights</b> ni oching.</li>
<li>«Accounts reached», «Accounts engaged» va «Total followers» ekranlarini skrinshot qiling.</li>
<li>Bu yerda <a href="/panel/yangi?tur=akkaunt">+ Statistika</a> → raqamlarni yozing va skrinshotlarni yuklang.
Raqam yozishga vaqt bo'lmasa, faqat rasmni yuklang: Claude o'qib to'ldirib beradi.</li>
<li>Bugun qilgan ishlaringizni <a href="/panel/yangi?tur=ish">+ Ish</a> ga bir qatorda yozing.</li></ol></div>
<div class="card"><h2>Har post uchun</h2><p>{HELP['post']}</p><p>Story uchun: {HELP['story']}</p>
<p><a class="btn l" href="/panel/yangi?tur=post">+ Post statistikasi</a> <a class="btn l" href="/panel/yangi?tur=story">+ Story statistikasi</a></p></div>
<div class="card"><h2>Claude bilan</h2><p>Claude ulanishi yoqilgan bo'lsa, Claude panelni o'qiy oladi va skrinshotlarni ko'radi.
Claude'ga shunday yozing:</p><ul>
<li>«Chop.et panelidagi bugungi skrinshotlarni o'qib, raqamlarni yozib qo'y»</li>
<li>«Oxirgi 30 kunda qaysi postlar yaxshi ishladi, keyingi haftaga nima tavsiya qilasan?»</li>
<li>«Ish jurnaliga qarab, bu hafta nima qilinmay qoldi?»</li></ul>
<p class="muted">Claude panelga yangi yozuv qo'shsa yoki raqam yozsa, Telegram'ga xabar keladi.
Instagram'ga hech narsa joylamaydi.</p></div>
<div class="card" id="avto"><h2>Keyin avtomatik rejimga o'tish</h2><ol>
<li>Meta app va Instagram tokenini oling (qo'llanma 2–3-qadam).</li>
<li>Serverda <code>cd ~/chopet-autopost && git pull && sudo bash install.sh</code>, token so'ralganda kiriting,
«Sinov rejimi» ga <b>yo'q</b> deng.</li>
<li>Shundan keyin har kuni 23:30 da obunachilar va har post statistikasi shu panelga o'zi tushadi
(«Meta API» belgisi bilan). Qo'lda yozuvlar o'chmaydi, ish jurnalini esa xohlasangiz davom ettirasiz.</li></ol>
<p class="muted">Story va profil tashriflari kabi ba'zi raqamlarni API bermaydi, ularni qo'lda kiritishda davom etsa bo'ladi.</p></div>
<div class="card"><h2>Xavfsizlik</h2><p>Panel paroli faqat sizda. Unutsangiz, serverda <code>sudo bash install.sh</code>
→ «Panel parolini o'zgartirasizmi?» → ha. Skrinshotlarda boshqa odamlarning shaxsiy xabarlari bo'lmasin.</p></div>"""
        return self.page("Yo'riqnoma", body)

    async def slash(self, request: web.Request) -> web.Response:
        raise web.HTTPMovedPermanently("/panel/")

    def routes(self, app: web.Application) -> None:
        r = app.router
        r.add_get("/panel/", self.home)
        r.add_get("/panel", self.slash)
        r.add_get("/panel/yangi", self.new)
        r.add_post("/panel/yangi", self.create)
        r.add_get("/panel/yozuv/{id}", self.view)
        r.add_post("/panel/yozuv/{id}", self.edit)
        r.add_post("/panel/yozuv/{id}/ochirish", self.remove)
        r.add_get("/panel/rasm/{fid}", self.image)
        r.add_post("/panel/rasm/{fid}/ochirish", self.image_remove)
        r.add_get("/panel/eksport.csv", self.export)
        r.add_get("/panel/yoriqnoma", self.guide)


def sign(v) -> str:
    if v is None:
        return "—"
    return ("+" if v > 0 else "") + fmt_num(v)
