from autopost import inbox
from autopost.service import AutoPost

from .conftest import FakeIG, FakeNotifier, make_image


async def test_inbox_folder_import(cfg, db):
    box = cfg.inbox_dir / "2026-12-15-vizitka"
    make_image(box / "01.png")
    make_image(box / "02.png")
    (box / "caption.txt").write_text("Vizitka 1000 dona #chopet", encoding="utf-8")
    notif = FakeNotifier()
    svc = AutoPost(cfg, db, FakeIG(), notif)
    assert await inbox.scan(svc, cfg.inbox_dir, min_age=60) == 0   # hali yangi, kutadi
    assert await inbox.scan(svc, cfg.inbox_dir, min_age=0) == 1
    p = db.queue()[0]
    assert p.kind == "CAROUSEL" and p.caption == "Vizitka 1000 dona #chopet" and len(p.media) == 2
    assert not box.exists() and (cfg.inbox_dir / "_olindi").is_dir()
    assert "navbatga qo'shildi" in notif.says[-1]
