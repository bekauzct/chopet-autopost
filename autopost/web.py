"""Instagram fayllarni yuklab olishi uchun kichik https orqasidagi veb-server.

Fayl faqat post tasdiqlangan yoki joylanayotgan paytda ochiq bo'ladi, manzilda esa
taxmin qilib bo'lmaydigan tasodifiy kalit bor.
"""
from __future__ import annotations

import hmac
import json
from pathlib import Path

from aiohttp import web

from .db import APPROVED, DB, PUBLISHING

SERVE_STATUSES = (APPROVED, PUBLISHING)
CONTENT_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".mp4": "video/mp4",
                 ".mov": "video/quicktime", ".m4v": "video/mp4"}


def make_app(db: DB, mcp=None, mcp_secret: str = "", panel=None) -> web.Application:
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

    async def mcp_endpoint(request: web.Request) -> web.StreamResponse:
        given = request.match_info["secret"].encode()
        if not mcp or len(mcp_secret) < 24 or not hmac.compare_digest(given, mcp_secret.encode()):
            raise web.HTTPNotFound()
        if request.method != "POST":
            raise web.HTTPMethodNotAllowed(request.method, ["POST"])
        try:
            payload = json.loads(await request.text())
        except ValueError:
            return web.json_response({"jsonrpc": "2.0", "id": None,
                                      "error": {"code": -32700, "message": "Parse error"}}, status=400)
        result = await mcp.handle(payload)
        if result is None:
            return web.Response(status=202)
        return web.json_response(result, dumps=lambda o: json.dumps(o, ensure_ascii=False))

    app = web.Application(client_max_size=1024 * 1024)
    app.router.add_get("/m/{token}/{name}", media)
    app.router.add_get("/health", health)
    app.router.add_route("*", "/mcp/{secret}", mcp_endpoint)
    if panel is not None:
        panel.routes(app)          # /panel/ (parol bilan)
    return app


async def start_web(db: DB, host: str, port: int, mcp=None, mcp_secret: str = "", panel=None) -> web.AppRunner:
    runner = web.AppRunner(make_app(db, mcp, mcp_secret, panel))
    await runner.setup()
    await web.TCPSite(runner, host, port).start()
    return runner
