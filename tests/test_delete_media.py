"""Postni Facebook Login orqali o'chirish."""
import httpx
import pytest

from autopost.bot import delete_confirm_buttons, delete_media
from autopost.instagram import IGError, InstagramClient

from .test_full_control import call, make_mcp


def client(handler, tokens):
    return InstagramClient("178", lambda: "IGTOKEN", "v25.0",
                           http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
                           fb_tokens=(lambda: tokens) if tokens is not None else None, fb_version="v25.0")


async def test_delete_uses_facebook_graph_and_falls_back():
    log = []

    def handler(req: httpx.Request):
        tok = req.url.params.get("access_token")
        log.append((req.method, req.url.host, req.url.path, tok))
        if tok == "PAGE":
            return httpx.Response(400, json={"error": {"message": "ruxsat yo'q", "code": 10}})
        return httpx.Response(200, json={"success": True, "deleted_id": "M1"})

    ig = client(handler, ["PAGE", "USER"])
    assert ig.can_delete_media
    await ig.delete_media("M1")
    assert log == [("DELETE", "graph.facebook.com", "/v25.0/M1", "PAGE"),
                   ("DELETE", "graph.facebook.com", "/v25.0/M1", "USER")]


async def test_delete_without_facebook_is_refused():
    def handler(req):
        raise AssertionError("so'rov ketmasligi kerak")

    for tokens in (None, ["", ""]):
        ig = client(handler, tokens)
        assert not ig.can_delete_media
        with pytest.raises(IGError):
            await ig.delete_media("M1")


async def test_delete_error_is_reported():
    def handler(req):
        return httpx.Response(400, json={"error": {"message": "Unsupported delete request", "code": 100}})

    ig = client(handler, ["PAGE"])
    with pytest.raises(IGError):
        await ig.delete_media("M1")


class _Svc:
    def __init__(self, ig):
        self.ig = ig


class _DelIG:
    can_delete_media = True

    def __init__(self, fail=False):
        self.fail, self.deleted = fail, []

    async def delete_media(self, mid):
        if self.fail:
            raise IGError("token muddati o'tgan")
        self.deleted.append(mid)


async def test_bot_delete_helper():
    ig = _DelIG()
    assert "o'chirildi" in await delete_media(_Svc(ig), "M7") and ig.deleted == ["M7"]
    assert "O'chirilmadi" in await delete_media(_Svc(_DelIG(fail=True)), "M7")
    assert delete_confirm_buttons("M7")[0][0][1] == "mdy:M7"


async def test_mcp_delete_proposal_only_asks(cfg, db):
    srv, ig, notif, svc = make_mcp(cfg, db)
    res = await call(srv, "post_ochirish_taklif", {"media_id": "123"})
    assert res["isError"]                                   # Facebook ulanmagan
    ig.can_delete_media = True
    ig.deleted_media = []

    async def nodelete(mid):
        ig.deleted_media.append(mid)
    ig.delete_media = nodelete
    res = await call(srv, "post_ochirish_taklif", {"media_id": "abc"})
    assert res["isError"]                                   # faqat raqam
    res = await call(srv, "post_ochirish_taklif", {"media_id": "123"})
    assert not res["isError"] and ig.deleted_media == []    # o'zi o'chirmaydi
    text, buttons = notif.sent[-1][1], notif.sent[-1][2]
    assert "o'chirishni taklif" in text and buttons[0][0][1] == "mdy:123"
