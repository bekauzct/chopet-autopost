"""Qo'lda boshqarish paneli: ma'lumotlar, veb sahifalar va Claude asboblari."""
import base64
import io

import aiohttp
import pytest
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from autopost.insights import COLUMNS
from autopost.panel import PanelError, PanelStore, hash_password, parse_num, verify_password
from autopost.panel_web import Panel
from autopost.web import make_app

from .conftest import TZ
from .test_full_control import call, make_mcp

PW = "maxfiy-parol-123"
HASH = hash_password(PW, iterations=1000)
H = {"Authorization": aiohttp.BasicAuth("chopet", PW).encode()}


def png_bytes(size=(400, 800)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (10, 120, 200)).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture
def store(db, tmp_path):
    return PanelStore(db, tmp_path / "panel")


def test_parse_num():
    assert parse_num("1 234") == 1234
    assert parse_num("1,234") == 1234
    assert parse_num("1.2K") == 1200
    assert parse_num("3,5 ming") == 3500
    assert parse_num("2M") == 2_000_000
    assert parse_num("12,5") == 12.5
    assert parse_num("") is None
    with pytest.raises(PanelError):
        parse_num("ko'p")


def test_password():
    assert verify_password(PW, HASH) and not verify_password("boshqa", HASH)
    assert not verify_password(PW, "buzuq")


def test_store_entries_and_images(store):
    a = store.add("akkaunt", "2026-12-01", "kun", numbers={"obunachilar": "1,5K"})
    store.add("akkaunt", "2026-12-09", numbers={"obunachilar": 1560})
    with pytest.raises(PanelError):
        store.add("akkaunt", "2026-12-09", numbers={"likes": 3})        # bu turda yo'q
    with pytest.raises(PanelError):
        store.add("post", "16-dekabr")
    with pytest.raises(PanelError):
        store.add("post", "2026-12-09", link="javascript:alert(1)")
    p = store.add("post", "2026-12-10", "Vizitka", "https://www.instagram.com/p/x/", {"views": "2.4K"})
    s = store.summary("2026-12-10")
    assert s["obunachilar"] == 1560 and s["ozgarish_7_kun"] == 60
    assert s["eng_kop_korilgan_postlar"][0]["views"] == 2400
    fid = store.add_image(p, png_bytes())
    eid, path = store.image(fid)
    assert eid == p and path.read_bytes()[:2] == b"\xff\xd8"          # JPEG ga o'girildi
    with pytest.raises(PanelError):
        store.add_image(p, b"rasm emas")
    e = store.update(p, numbers={"likes": 40}, merge=True)
    assert e.numbers == {"views": 2400, "likes": 40}
    store.delete(p)
    assert store.get(p) is None and not path.exists()
    assert store.get(a).numbers == {"obunachilar": 1500}


def test_import_insights_upserts(store):
    row = ["2026-12-16", "M1", "2026-12-15 10:00", "REELS", "https://www.instagram.com/reel/a/", "Banner",
           10, 20, 3, 1, 0, 2, 6, 4.5, 1600, ""]
    assert len(row) == len(COLUMNS)
    store.import_insights([row])
    row[7] = 25
    store.import_insights([row])
    posts = store.list("post")
    assert len(posts) == 1 and posts[0].numbers["views"] == 25 and posts[0].source == "api"
    assert store.list("akkaunt")[0].numbers == {"obunachilar": 1600}


async def client_for(store):
    panel = Panel(store, HASH, TZ)
    c = TestClient(TestServer(make_app(store.db, panel=panel)))
    await c.start_server()
    return c, panel


async def test_web_needs_password_and_locks_out(store):
    c, panel = await client_for(store)
    try:
        r = await c.get("/panel/")
        assert r.status == 401 and "Basic" in r.headers["WWW-Authenticate"]
        for _ in range(10):
            r = await c.get("/panel/", headers={"Authorization": aiohttp.BasicAuth("chopet", "xato").encode()})
            assert r.status == 401
        r = await c.get("/panel/", headers=H)
        assert r.status == 429                                          # 15 daqiqaga bloklandi
    finally:
        await c.close()


async def test_web_create_with_screenshot(store):
    c, panel = await client_for(store)
    try:
        r = await c.get("/panel/", headers=H)
        assert r.status == 200 and "Bugungi akkaunt statistikasi" in await r.text()
        assert r.headers["X-Frame-Options"] == "DENY"
        form = aiohttp.FormData()
        for k, v in {"tur": "akkaunt", "day": "2026-12-16", "title": "<b>kun</b>", "n_obunachilar": "1 520",
                     "note": "skrinshot"}.items():
            form.add_field(k, v)
        form.add_field("rasm", png_bytes(), filename="s.png", content_type="image/png")
        r = await c.post("/panel/yangi", data=form, headers=H, allow_redirects=False)
        assert r.status == 403                                          # csrf yo'q
        form = aiohttp.FormData()
        for k, v in {"csrf": panel.csrf, "tur": "akkaunt", "day": "2026-12-16", "title": "<b>kun</b>",
                     "n_obunachilar": "1 520"}.items():
            form.add_field(k, v)
        form.add_field("rasm", png_bytes(), filename="s.png", content_type="image/png")
        r = await c.post("/panel/yangi", data=form, headers=H, allow_redirects=False)
        assert r.status == 303
        e = store.list()[0]
        assert e.numbers == {"obunachilar": 1520} and len(e.files) == 1
        page = await (await c.get(r.headers["Location"], headers=H)).text()
        assert "&lt;b&gt;kun&lt;/b&gt;" in page and "<b>kun</b>" not in page
        img = await c.get(f"/panel/rasm/{e.files[0]}")
        assert img.status == 401
        img = await c.get(f"/panel/rasm/{e.files[0]}", headers=H)
        assert img.status == 200 and img.headers["Content-Type"] == "image/jpeg"
        r = await c.post(f"/panel/yozuv/{e.id}/ochirish", data={"csrf": panel.csrf},
                         headers={**H, "Origin": "https://yomon.example"}, allow_redirects=False)
        assert r.status == 403 and store.get(e.id)                     # boshqa saytdan
        r = await c.post(f"/panel/yozuv/{e.id}/ochirish", data={"csrf": panel.csrf}, headers=H,
                         allow_redirects=False)
        assert r.status == 303 and store.get(e.id) is None
        csv_r = await c.get("/panel/eksport.csv", headers=H)
        assert csv_r.status == 200 and "sana" in await csv_r.text()
        assert (await c.get("/panel/yoriqnoma", headers=H)).status == 200
    finally:
        await c.close()


async def test_web_without_panel_has_no_route(store):
    c = TestClient(TestServer(make_app(store.db)))
    await c.start_server()
    try:
        assert (await c.get("/panel/")).status == 404
    finally:
        await c.close()


async def test_mcp_panel_tools(cfg, db, tmp_path):
    srv, ig, notif, svc = make_mcp(cfg, db)
    srv.panel = PanelStore(db, tmp_path / "p")
    eid = srv.panel.add("akkaunt", "2026-12-16")
    fid = srv.panel.add_image(eid, png_bytes((3000, 6000)))
    res = await call(srv, "panel_rasmi", {"rasm_id": fid})
    assert not res["isError"] and res["content"][1]["type"] == "image"
    with Image.open(io.BytesIO(base64.b64decode(res["content"][1]["data"]))) as im:
        assert max(im.size) <= 1568
    res = await call(srv, "panel_raqamlarini_yozish", {"yozuv_id": eid, "raqamlar": {"obunachilar": "1.6K"}})
    assert not res["isError"] and srv.panel.get(eid).numbers == {"obunachilar": 1600}
    assert any("panelda" in s for s in notif.says)
    res = await call(srv, "panel_raqamlarini_yozish", {"yozuv_id": eid, "raqamlar": {"likes": 1}})
    assert res["isError"]
    res = await call(srv, "panel_yozuv_qoshish", {"tur": "ish", "sana": "2026-12-16", "sarlavha": "Story joylandi"})
    assert not res["isError"] and srv.panel.list("ish")[0].source == "claude"
    res = await call(srv, "panel_yozuvlari", {"tur": "akkaunt", "kunlar": 400})
    assert "obunachilar" in res["content"][0]["text"]
    res = await call(srv, "panel_xulosa", {})
    assert not res["isError"]
