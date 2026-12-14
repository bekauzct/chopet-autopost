from aiohttp.test_utils import TestClient, TestServer

from autopost.db import APPROVED, PUBLISHED
from autopost.service import add_post_sync
from autopost.web import make_app

from .conftest import make_image


async def test_media_served_only_when_approved(cfg, db, tmp_path):
    post, _ = add_post_sync(cfg, db, [make_image(tmp_path / "a.png")], "x")
    async with TestClient(TestServer(make_app(db))) as client:
        url = f"/m/{post.token}/01.jpg"
        assert (await client.get(url)).status == 404          # navbatda: yopiq
        db.update(post.id, status=APPROVED)
        r = await client.get(url)
        assert r.status == 200 and r.headers["Content-Type"] == "image/jpeg"
        assert (await r.read())[:2] == b"\xff\xd8"
        assert (await client.get(f"/m/wrongtoken/01.jpg")).status == 404
        assert (await client.get(f"/m/{post.token}/../autopost.sqlite3")).status == 404
        db.update(post.id, status=PUBLISHED)
        assert (await client.get(url)).status == 404
        assert (await client.get("/health")).status == 200
