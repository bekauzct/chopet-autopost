"""Instagram fayllarni yuklab olishi uchun kichik https orqasidagi veb-server.

Fayl faqat post tasdiqlangan yoki joylanayotgan paytda ochiq bo'ladi, manzilda esa
taxmin qilib bo'lmaydigan tasodifiy kalit bor.
"""
from __future__ import annotations

from pathlib import Path

from aiohttp import web

from .db import APPROVED, DB, PUBLISHING

SERVE_STATUSES = (APPROVED, PUBLISHING)
CONTENT_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".mp4": "video/mp4",
                 ".mov": "video/quicktime", ".m4v": "video/mp4"}


def make_app(db: DB) -> web.Application:
    async def media(request: web.Request) -> web.StreamResponse:
        post = db.get_by_token(request.match_info["token"])
        name = request.match_info["name"]
        if post is None or post.status not in SERVE_STATUSES:
            raise web.HTTPNotFound()
        m = next((m for m in post.media if m.filename == name), None)
        if m is None or not Path(m.path).is_file():
            raise web.HTTPNotFound()
        ctype = CONTENT_TYPES.get(Path(m.path).suffix.lower(), "application/octet-stream")
        return web.FileResponse(m.path, headers={"Content-Type": ctype, "Cache-Control": "no-store"})

    async def health(_: web.Request) -> web.Response:
        return web.Response(text="ok")

    app = web.Application()
    app.router.add_get("/m/{token}/{name}", media)
    app.router.add_get("/health", health)
    return app


async def start_web(db: DB, host: str, port: int) -> web.AppRunner:
    runner = web.AppRunner(make_app(db))
    await runner.setup()
    await web.TCPSite(runner, host, port).start()
    return runner
