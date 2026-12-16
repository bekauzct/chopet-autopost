"""Ishga tushirish:  python -m autopost run

Boshqa buyruqlar:
  python -m autopost add --caption-file izoh.txt 01.jpg 02.jpg   # navbatga qo'shish
  python -m autopost list                                       # navbatni ko'rish
  python -m autopost check                                      # Instagram ulanishini tekshirish
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from .config import Config, load_dotenv
from .db import DB, utcnow

log = logging.getLogger("autopost")


def build_ig(cfg: Config, db: DB):
    if cfg.dry_run:
        from .instagram import DryRunInstagram
        return DryRunInstagram()
    from .instagram import InstagramClient
    fb = (lambda: [cfg.fb_page_token, cfg.fb_user_token]) if (cfg.fb_page_token or cfg.fb_user_token) else None
    return InstagramClient(cfg.ig_user_id, lambda: db.get("ig_token") or cfg.ig_access_token, cfg.ig_api_version,
                           fb_tokens=fb, fb_version=cfg.fb_api_version)


async def run(cfg: Config) -> None:
    from aiogram import Bot, Dispatcher
    from aiogram.client.default import DefaultBotProperties
    from aiogram.enums import ParseMode

    from . import inbox
    from .bot import TelegramNotifier, build_router
    from .comments import CommentWatcher
    from .dms import DMWatcher
    from .mcp import MCPServer
    from .drafter import make_drafter
    from .insights import CsvSink, InsightsCollector, SheetsSink
    from .service import AutoPost
    from .panel import PanelStore
    from .web import start_web

    db = DB(cfg.db_path)
    cfg.inbox_dir.mkdir(parents=True, exist_ok=True)
    ig = build_ig(cfg, db)
    bot = Bot(cfg.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    notifier = TelegramNotifier(bot, cfg.owner_id)
    service = AutoPost(cfg, db, ig, notifier)
    service.init_token()
    await service.recover()

    comments = insights = dms = None
    panel_store = PanelStore(db, cfg.data_dir / "panel")
    drafter = make_drafter(cfg.gemini_api_key, cfg.brand_note, cfg.gemini_model)
    if not cfg.dry_run and cfg.dms_enabled:
        dms = DMWatcher(db, ig, notifier, drafter)
        log.info("Direct xabarlar kuzatiladi")
    if not cfg.dry_run and cfg.comments_enabled:
        comments = CommentWatcher(db, ig, notifier, drafter)
        log.info("Izohlar kuzatiladi (qoralama: %s)", "Gemini" if drafter else "yo'q")
    if not cfg.dry_run and cfg.insights_enabled:
        sinks = [CsvSink(cfg.data_dir / "insights.csv")]
        if cfg.google_sheet_id and cfg.google_creds_file:
            try:
                sinks.append(SheetsSink(cfg.google_sheet_id, cfg.google_creds_file))
            except Exception:  # noqa: BLE001
                log.exception("Google Sheets ulanmadi, faqat CSV ga yoziladi")
        insights = InsightsCollector(cfg, db, ig, notifier, sinks, panel=panel_store)

    dp = Dispatcher()
    dp.include_router(build_router(service, cfg.owner_id, comments, insights, dms))
    mcp = MCPServer(service, comments, dms, panel=panel_store) if len(cfg.mcp_secret) >= 24 else None
    panel = None
    if cfg.panel_password_hash:
        from .panel_web import Panel
        panel = Panel(panel_store, cfg.panel_password_hash, cfg.tz, auto=insights is not None)
        log.info("Qo'lda boshqarish paneli yoqilgan: /panel/")
    if mcp:
        log.info("Claude uchun MCP yoqilgan: /mcp/<MCP_SECRET>")
    runner = await start_web(db, cfg.web_host, cfg.web_port, mcp, cfg.mcp_secret, panel)

    async def loop():
        last_comments = last_dms = 0.0
        dms_off = False
        while True:
            try:
                await service.tick()
                await inbox.scan(service, cfg.inbox_dir)
                now = utcnow()
                if comments and now.timestamp() - last_comments >= cfg.comments_poll_minutes * 60:
                    last_comments = now.timestamp()
                    await comments.poll()
                if dms and not dms_off and now.timestamp() - last_dms >= cfg.dms_poll_minutes * 60:
                    last_dms = now.timestamp()
                    try:
                        await dms.poll()
                    except Exception as e:  # noqa: BLE001
                        if "(10)" in str(e) or "(200)" in str(e) or "permission" in str(e).lower():
                            dms_off = True
                            await notifier.say(
                                "⚠️ Direct xabarlarni o'qishga ruxsat yo'q, Direct kuzatuvi to'xtatildi. "
                                "Meta app'da instagram_business_manage_messages ruxsatini qo'shib, yangi token "
                                "oling (qo'llanma, 2-qadam).")
                        else:
                            raise
                if insights and insights.due(now):
                    await notifier.say(await insights.run(now))
            except Exception:  # noqa: BLE001
                log.exception("Jadval aylanishida xato")
            await asyncio.sleep(30)

    task = asyncio.create_task(loop())
    mode = "SINOV (DRY_RUN=1)" if cfg.dry_run else "ISHCHI"
    await notifier.say(f"🤖 Bot ishga tushdi, rejim: {mode}.\n{service.status_text()}")
    try:
        await dp.start_polling(bot)
    finally:
        task.cancel()
        await runner.cleanup()
        await bot.session.close()


async def check(cfg: Config) -> int:
    db = DB(cfg.db_path)
    ig = build_ig(cfg, db)
    try:
        me = await ig.me()
        print("Akkaunt:", me)
        if hasattr(ig, "publishing_limit"):
            print("Joylash limiti:", await ig.publishing_limit())
            print("Statistika:", (await ig.account()))
    except Exception as e:  # noqa: BLE001
        print("XATO:", e)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="autopost")
    parser.add_argument("--env", default=".env", help=".env fayl yo'li")
    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("run")
    a = sub.add_parser("add")
    a.add_argument("files", nargs="+")
    a.add_argument("--caption", default="")
    a.add_argument("--caption-file")
    sub.add_parser("list")
    sub.add_parser("check")
    args = parser.parse_args(argv)

    load_dotenv(args.env)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cmd = args.cmd or "run"

    if cmd == "run":
        asyncio.run(run(Config.from_env()))
        return 0
    if cmd == "check":
        return asyncio.run(check(Config.from_env(require_bot=False)))
    cfg = Config.from_env(require_bot=False)
    db = DB(cfg.db_path)
    if cmd == "add":
        from .service import add_post_sync
        caption = Path(args.caption_file).read_text(encoding="utf-8") if args.caption_file else args.caption
        post, warns = add_post_sync(cfg, db, [Path(f) for f in args.files], caption)
        print(f"Qo'shildi: post #{post.id} ({post.kind}), {len(post.media)} ta fayl")
        for w in warns:
            print("Ogohlantirish:", w)
        return 0
    if cmd == "list":
        for p in db.by_status("pending", "approved", "queued"):
            print(f"#{p.id} {p.status:9} {p.kind:8} {(p.caption.splitlines() or [''])[0][:60]}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
