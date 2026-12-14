import httpx
import pytest

from autopost.instagram import IGError, InstagramClient


def make(handler):
    async def nosleep(_):
        pass
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return InstagramClient("178", lambda: "TOKEN", "v25.0", http=http, poll_interval=1, poll_timeout=3, sleep=nosleep)


def recorder():
    log = []
    state = {"n": 0, "polls": {}}

    def handler(req: httpx.Request):
        body = dict(httpx.QueryParams(req.content.decode())) if req.method == "POST" else dict(req.url.params)
        log.append((req.method, req.url.path, body))
        assert body.get("access_token") == "TOKEN"
        p = req.url.path
        if p.endswith("/178/media") and req.method == "POST":
            state["n"] += 1
            return httpx.Response(200, json={"id": f"c{state['n']}"})
        if p.endswith("/media_publish"):
            return httpx.Response(200, json={"id": "M1"})
        if "fields" in body and body["fields"].startswith("status_code"):
            cid = p.rsplit("/", 1)[-1]
            n = state["polls"].get(cid, 0)
            state["polls"][cid] = n + 1
            return httpx.Response(200, json={"status_code": "IN_PROGRESS" if n == 0 else "FINISHED"})
        if body.get("fields") == "permalink":
            return httpx.Response(200, json={"permalink": "https://www.instagram.com/p/abc/"})
        return httpx.Response(404, json={"error": {"message": "nope", "code": 100}})
    return handler, log


async def test_reels_flow():
    handler, log = recorder()
    ig = make(handler)
    mid, link = await ig.publish_post("REELS", [("VIDEO", "https://h/v.mp4")], "Salom")
    assert mid == "M1" and link.endswith("/abc/")
    create = log[0]
    assert create[1] == "/v25.0/178/media"
    assert create[2]["media_type"] == "REELS" and create[2]["video_url"] == "https://h/v.mp4"
    assert create[2]["caption"] == "Salom"
    assert any(l[1].endswith("/media_publish") and l[2]["creation_id"] == "c1" for l in log)


async def test_carousel_flow():
    handler, log = recorder()
    ig = make(handler)
    await ig.publish_post("CAROUSEL", [("IMAGE", "https://h/1.jpg"), ("VIDEO", "https://h/2.mp4")], "Izoh")
    posts = [l[2] for l in log if l[0] == "POST" and l[1].endswith("/178/media")]
    assert posts[0] == {"image_url": "https://h/1.jpg", "is_carousel_item": "true", "access_token": "TOKEN"}
    assert posts[1]["media_type"] == "VIDEO" and posts[1]["is_carousel_item"] == "true"
    assert posts[2]["media_type"] == "CAROUSEL" and posts[2]["children"] == "c1,c2" and posts[2]["caption"] == "Izoh"
    assert "caption" not in posts[0]


async def test_image_and_error():
    def handler(req):
        if req.url.path.endswith("/178/media"):
            return httpx.Response(400, json={"error": {"message": "Only photo or video can be accepted", "code": 9004}})
        return httpx.Response(500)
    ig = make(handler)
    with pytest.raises(IGError, match="9004"):
        await ig.publish_post("IMAGE", [("IMAGE", "https://h/1.jpg")], "x")


async def test_container_error():
    def handler(req):
        if req.method == "POST":
            return httpx.Response(200, json={"id": "c1"})
        return httpx.Response(200, json={"status_code": "ERROR", "status": "Error: unsupported codec"})
    ig = make(handler)
    with pytest.raises(IGError, match="ERROR"):
        await ig.publish_post("REELS", [("VIDEO", "https://h/v.mp4")], "x")


async def test_refresh_token():
    def handler(req):
        assert req.url.path == "/refresh_access_token"
        assert req.url.params["grant_type"] == "ig_refresh_token"
        return httpx.Response(200, json={"access_token": "NEW", "token_type": "bearer", "expires_in": 5183944})
    ig = make(handler)
    assert await ig.refresh_token("OLD") == ("NEW", 5183944)


async def test_insights_fallback_per_metric():
    def handler(req):
        metric = req.url.params.get("metric", "")
        if "," in metric or metric == "bad":
            return httpx.Response(400, json={"error": {"message": "metric not supported", "code": 100}})
        return httpx.Response(200, json={"data": [{"name": metric, "period": "lifetime", "values": [{"value": 7}]}]})
    ig = make(handler)
    assert await ig.media_insights("m1", ["reach", "bad", "saved"]) == {"reach": 7, "saved": 7}


async def test_reply_comment():
    def handler(req):
        assert req.url.path == "/v25.0/c9/replies"
        assert dict(httpx.QueryParams(req.content.decode()))["message"] == "Rahmat!"
        return httpx.Response(200, json={"id": "r1"})
    assert await make(handler).reply_comment("c9", "Rahmat!") == "r1"
