"""Story, izoh moderatsiyasi, Direct va Claude (MCP) uchun testlar."""
import json
from datetime import datetime, timezone

import httpx
import pytest
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from autopost.comments import CommentWatcher
from autopost.db import get_comment, get_dm
from autopost.dms import DMWatcher
from autopost.instagram import InstagramClient
from autopost.mcp import MCPServer, ToolError, check_public_url
from autopost.service import AutoPost, add_post_sync
from autopost.web import make_app

from .conftest import Clock, FakeIG, FakeNotifier, local, make_image
from .test_comments_insights import IGStub

SECRET = "s" * 32


# ---------- story ----------
def test_story_keeps_tall_image(cfg, db, tmp_path):
    post, warns = add_post_sync(cfg, db, [make_image(tmp_path / "s.png", (1080, 1920))], "matn", story=True)
    assert post.kind == "STORY" and post.caption == ""
    assert any("Story" in w for w in warns)
    with Image.open(post.media[0].path) as im:
        assert im.size == (1080, 1920)          # 4:5 ga to'ldirilmagan


def test_story_needs_one_file(cfg, db, tmp_path):
    with pytest.raises(Exception):
        add_post_sync(cfg, db, [make_image(tmp_path / "a.png"), make_image(tmp_path / "b.png")], "", story=True)


async def test_instagram_story_and_moderation_calls():
    log = []

    def handler(req: httpx.Request):
        body = req.content.decode()
        log.append((req.method, req.url.path, body, dict(req.url.params)))
        p = req.url.path
        if p.endswith("/178/media"):
            return httpx.Response(200, json={"id": "c1"})
        if p.endswith("/media_publish"):
            return httpx.Response(200, json={"id": "M1"})
        if req.url.params.get("fields", "").startswith("status_code"):
            return httpx.Response(200, json={"status_code": "FINISHED"})
        if p.endswith("/me/messages"):
            return httpx.Response(200, json={"recipient_id": "U1", "message_id": "mid1"})
        return httpx.Response(200, json={"success": True})

    async def nosleep(_):
        pass
    ig = InstagramClient("178", lambda: "TOKEN", "v25.0",
                         http=httpx.AsyncClient(transport=httpx.MockTransport(handler)), sleep=nosleep)
    await ig.publish_post("STORY", [("IMAGE", "https://x.uz/m/1.jpg")], "e'tiborsiz")
    create = dict(httpx.QueryParams(log[0][2]))
    assert create["media_type"] == "STORIES" and create["image_url"] == "https://x.uz/m/1.jpg"
    assert "caption" not in create
    await ig.hide_comment("C9", True)
    assert dict(httpx.QueryParams(log[-1][2]))["hide"] == "true"
    await ig.delete_comment("C9")
    assert log[-1][0] == "DELETE" and log[-1][1].endswith("/C9")
    await ig.set_comments_enabled("M5", False)
    assert dict(httpx.QueryParams(log[-1][2]))["comment_enabled"] == "false"
    assert await ig.send_message("U1", "Salom") == "mid1"
    sent = json.loads(log[-1][2])
    assert sent == {"recipient": {"id": "U1"}, "message": {"text": "Salom"}}
    assert log[-1][3]["access_token"] == "TOKEN"


# ---------- izoh moderatsiyasi ----------
class ModIG(IGStub):
    def __init__(self):
        super().__init__()
        self.hidden, self.deleted = [], []

    async def hide_comment(self, cid, hide=True):
        self.hidden.append((cid, hide))

    async def delete_comment(self, cid):
        self.deleted.append(cid)


async def test_hide_and_delete_need_confirm(db):
    ig, notif = ModIG(), FakeNotifier()
    db.set("comments_initialized", "1")
    w = CommentWatcher(db, ig, notif, None)
    await w.poll()
    _, _, buttons = notif.sent[0]
    datas = [b[1] for row in buttons for b in row]
    cid = int(datas[0].split(":")[1])
    assert f"ch:{cid}" in datas and f"cd:{cid}" in datas
    assert await w.hide(cid) == "Yashirildi"
    assert ig.hidden == [("c1", True)] and get_comment(db, cid).hidden == 1
    assert await w.hide(cid, False) == "Ko'rsatildi"
    assert await w.ask_delete(cid) == "Tasdiqlang"
    assert ig.deleted == []                      # bir bosishda o'chmaydi
    assert notif.edits[-1][2] == [[("🗑 Ha, o'chirish", f"cy:{cid}"), ("↩️ Yo'q", f"cn:{cid}")]]
    assert await w.delete(cid) == "O'chirildi"
    assert ig.deleted == ["c1"] and get_comment(db, cid).status == "removed"
    assert await w.delete(cid) != "O'chirildi"


# ---------- Direct ----------
class DMIG:
    def __init__(self):
        self.convs = [{"id": "T1", "updated_time": "1"}]
        self.msgs = {"T1": ["m1"]}
        self.details = {"m1": {"id": "m1", "created_time": "2026-12-14T10:00:00+0000",
                               "from": {"id": "U1", "username": "ali"}, "message": "Eski xabar"}}
        self.sent = []

    async def me(self):
        return {"user_id": "OWN", "username": "chop.et.uz"}

    async def conversations(self, limit=20):
        return self.convs

    async def conversation_message_ids(self, cid):
        return self.msgs[cid]

    async def message(self, mid):
        return self.details[mid]

    async def send_message(self, rid, text):
        self.sent.append((rid, text))
        return "out1"


class Drafter:
    async def draft(self, caption, user, text):
        return f"Salom, @{user}!"


async def test_dm_flow(db):
    ig, notif = DMIG(), FakeNotifier()
    clock = Clock(datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc))
    w = DMWatcher(db, ig, notif, Drafter(), clock=clock)
    assert await w.poll() == 0 and notif.sent == []       # birinchi marta: faqat eslab qoladi
    ig.convs[0]["updated_time"] = "2"
    ig.msgs["T1"] = ["m3", "m2", "m1"]
    ig.details["m2"] = {"id": "m2", "created_time": "2026-12-14T11:00:00+0000",
                        "from": {"id": "U1", "username": "ali"}, "message": "Vizitka narxi?"}
    ig.details["m3"] = {"id": "m3", "created_time": "2026-12-14T11:01:00+0000",
                        "from": {"id": "OWN", "username": "chop.et.uz"}, "message": "o'zimiz"}
    assert await w.poll() == 1
    _, text, buttons = notif.sent[0]
    assert "Vizitka narxi?" in text and "Salom, @ali!" in text
    did = int(buttons[0][0][1].split(":")[1])
    assert ig.sent == []                                   # tasdiqsiz ketmaydi
    assert await w.set_draft(did, "x" * 1200) is not None  # 1000 baytdan uzun
    assert await w.approve(did) == "Yuborildi"
    assert ig.sent == [("U1", "Salom, @ali!")]
    assert await w.approve(did) != "Yuborildi"
    assert await w.poll() == 0                             # o'zgarmagan suhbat qayta o'qilmaydi


async def test_dm_24h_window(db):
    ig, notif = DMIG(), FakeNotifier()
    db.set("dms_initialized", "1")
    clock = Clock(datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc))
    w = DMWatcher(db, ig, notif, Drafter(), clock=clock)
    await w.poll()
    did = int(notif.sent[0][2][0][0][1].split(":")[1])
    assert await w.approve(did) == "Muddat o'tgan"
    assert ig.sent == [] and get_dm(db, did).status == "skipped"


# ---------- Claude (MCP) ----------
class FullIG(FakeIG, ModIG):
    def __init__(self):
        FakeIG.__init__(self)
        ModIG.__init__(self)
        self.comment_toggles = []

    async def set_comments_enabled(self, mid, on):
        self.comment_toggles.append((mid, on))


def rpc(method, params=None, rid=1):
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}


def make_mcp(cfg, db):
    ig, notif = FullIG(), FakeNotifier()
    svc = AutoPost(cfg, db, ig, notif, clock=Clock(local(2026, 12, 14, 10)))
    comments = CommentWatcher(db, ig, notif, None)
    dms = DMWatcher(db, DMIG(), notif, None)
    return MCPServer(svc, comments, dms, url_check=lambda u: None), ig, notif, svc


async def call(srv, name, args):
    r = await srv.handle(rpc("tools/call", {"name": name, "arguments": args}))
    return r["result"]


async def test_mcp_protocol(cfg, db):
    srv, *_ = make_mcp(cfg, db)
    r = await srv.handle(rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                            "clientInfo": {"name": "claude", "version": "1"}}))
    assert r["result"]["protocolVersion"] == "2025-06-18"
    assert r["result"]["capabilities"]["tools"] is not None
    assert await srv.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    tools = (await srv.handle(rpc("tools/list")))["result"]["tools"]
    names = {t["name"] for t in tools}
    assert {"postlar", "izohga_javob_taklif", "post_taklif", "direct_javob_taklif"} <= names
    assert all(t["inputSchema"]["type"] == "object" for t in tools)
    assert (await srv.handle(rpc("nope")))["error"]["code"] == -32601
    res = await call(srv, "yoq_asbob", {})
    assert res["isError"]
    res = await call(srv, "holat", {})
    assert not res["isError"] and "Navbat" in res["content"][0]["text"]


async def test_mcp_public_actions_go_to_telegram(cfg, db):
    srv, ig, notif, svc = make_mcp(cfg, db)
    listed = await call(srv, "izohlar", {"media_id": "m1"})
    assert "Eski izoh" in listed["content"][0]["text"]
    res = await call(srv, "izohga_javob_taklif", {"comment_id": "c1", "matn": "Rahmat!"})
    assert not res["isError"] and ig.replies == []          # Instagram'ga ketmadi
    assert "Claude javob taklif qildi" in notif.sent[-1][1]
    res = await call(srv, "izohni_ochirish_taklif", {"comment_id": "c1"})
    assert ig.deleted == [] and "cy:" in notif.sent[-1][2][0][0][1]
    res = await call(srv, "izohni_yashirish", {"comment_id": "c1", "yashirish": True})
    assert not res["isError"] and ig.hidden == [("c1", True)]
    assert any("Claude" in s for s in notif.says)           # egasiga xabar boradi
    res = await call(srv, "izohni_yashirish", {"comment_id": "yoq", "yashirish": True})
    assert res["isError"]
    await call(srv, "post_izohlarini_yoqish", {"media_id": "m1", "ochiq": False})
    assert ig.comment_toggles == [("m1", False)]


async def test_mcp_post_proposal_waits_for_approval(cfg, db, tmp_path):
    img = make_image(tmp_path / "src.png")
    data = img.read_bytes()

    def handler(req):
        return httpx.Response(200, content=data, headers={"content-type": "image/png"})
    srv, ig, notif, svc = make_mcp(cfg, db)
    srv.http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    res = await call(srv, "post_taklif", {"fayl_urllari": ["https://cdn.example.com/a.png"], "izoh": "Yangi"})
    assert not res["isError"], res
    assert len(svc.db.queue()) == 1 and ig.calls == []      # navbatda, joylanmagan
    res = await call(srv, "post_taklif", {"fayl_urllari": ["https://a/1.png", "https://a/2.png"], "story": True})
    assert res["isError"]


def test_url_check_blocks_internal():
    for bad in ("http://example.com/a.jpg", "https://127.0.0.1/a.jpg", "https://localhost/a.jpg",
                "https://10.0.0.5/a.jpg", "https://[::1]/a.jpg"):
        with pytest.raises(ToolError):
            check_public_url(bad)


async def test_mcp_web_route_needs_secret(cfg, db):
    srv, *_ = make_mcp(cfg, db)
    async with TestClient(TestServer(make_app(db, srv, SECRET))) as client:
        assert (await client.post("/mcp/wrong", json=rpc("ping"))).status == 404
        r = await client.post(f"/mcp/{SECRET}", json=rpc("ping"))
        assert r.status == 200 and (await r.json())["result"] == {}
        r = await client.post(f"/mcp/{SECRET}", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        assert r.status == 202
        assert (await client.get(f"/mcp/{SECRET}")).status == 405
    async with TestClient(TestServer(make_app(db))) as client:   # MCP o'chiq
        assert (await client.post(f"/mcp/{SECRET}", json=rpc("ping"))).status == 404
