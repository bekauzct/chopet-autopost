from datetime import timedelta

import pytest

from autopost.db import APPROVED, DELETED, FAILED, PENDING, PUBLISHED, PUBLISHING, QUEUED
from autopost.service import AutoPost, add_post_sync

from .conftest import Clock, FakeIG, FakeNotifier, local, make_image


def setup(cfg, db, tmp_path, n=2, fail=False, start=None):
    clock = Clock(start or local(2026, 12, 14, 7, 0))
    ig, notif = FakeIG(fail=fail), FakeNotifier()
    svc = AutoPost(cfg, db, ig, notif, clock=clock)
    db.set("last_offered_slot", None)
    posts = []
    for i in range(n):
        img = make_image(tmp_path / f"src{i}" / "a.png")
        posts.append(add_post_sync(cfg, db, [img], f"Post {i} #chopet")[0])
    return svc, clock, ig, notif, posts


async def test_full_day_approved(cfg, db, tmp_path):
    svc, clock, ig, notif, posts = setup(cfg, db, tmp_path)
    db.set("last_offered_slot", None)
    await svc.tick()                       # 07:00 — hali erta
    assert notif.asks == []
    clock.now = local(2026, 12, 14, 8, 0)  # 09:00 dan 60 daqiqa oldin
    await svc.tick()
    assert len(notif.asks) == 1 and notif.asks[0][0] == posts[0].id
    assert db.get_post(posts[0].id).status == PENDING
    await svc.tick()                        # takror so'ramaydi
    assert len(notif.asks) == 1

    clock.now = local(2026, 12, 14, 8, 30)
    assert await svc.approve(posts[0].id) == "Tasdiqlandi"
    assert db.get_post(posts[0].id).status == APPROVED
    clock.now = local(2026, 12, 14, 8, 59)
    await svc.tick()
    assert ig.calls == []
    clock.now = local(2026, 12, 14, 9, 0)
    await svc.tick()
    await svc.wait_publishing()
    p = db.get_post(posts[0].id)
    assert p.status == PUBLISHED and p.ig_media_id == "ig1"
    kind, items, caption = ig.calls[0]
    assert kind == "IMAGE" and caption == "Post 0 #chopet"
    assert items[0][1] == f"https://post.example.uz/m/{p.token}/01.jpg"
    assert "Instagram'ga joylandi" in notif.marks[-1][1]


async def test_never_publishes_without_approval(cfg, db, tmp_path):
    svc, clock, ig, notif, posts = setup(cfg, db, tmp_path, start=local(2026, 12, 14, 8, 0))
    await svc.tick()
    assert db.get_post(posts[0].id).status == PENDING
    for h in (9, 10, 11):
        clock.now = local(2026, 12, 14, h, 0)
        await svc.tick()
    assert ig.calls == []
    # 09:00 + 120 daqiqa o'tdi -> navbatga qaytadi
    assert db.get_post(posts[0].id).status == QUEUED
    assert "Tasdiqlanmadi" in notif.marks[-1][1]
    clock.now = local(2026, 12, 14, 13, 0)  # 14:00 uchun so'rov: yana o'sha post
    await svc.tick()
    assert notif.asks[-1][0] == posts[0].id
    assert db.get_post(posts[0].id).slot_at == local(2026, 12, 14, 14, 0)


async def test_late_approval_publishes_now(cfg, db, tmp_path):
    svc, clock, ig, notif, posts = setup(cfg, db, tmp_path, start=local(2026, 12, 14, 8, 0))
    await svc.tick()
    clock.now = local(2026, 12, 14, 9, 40)
    await svc.tick()
    assert db.get_post(posts[0].id).status == PENDING
    assert await svc.approve(posts[0].id) == "Joylanmoqda…"
    await svc.wait_publishing()
    assert db.get_post(posts[0].id).status == PUBLISHED


async def test_later_offers_next_post(cfg, db, tmp_path):
    svc, clock, ig, notif, posts = setup(cfg, db, tmp_path, start=local(2026, 12, 14, 8, 0))
    await svc.tick()
    await svc.later(posts[0].id)
    assert db.get_post(posts[0].id).status == QUEUED
    assert notif.asks[-1][0] == posts[1].id
    assert db.queue()[-1].id == posts[0].id


async def test_delete_and_empty_queue(cfg, db, tmp_path):
    svc, clock, ig, notif, posts = setup(cfg, db, tmp_path, n=1, start=local(2026, 12, 14, 8, 0))
    await svc.tick()
    await svc.delete(posts[0].id)
    assert db.get_post(posts[0].id).status == DELETED
    assert "navbatda post yo'q" in notif.says[-1]


async def test_caption_edit_requires_new_approval(cfg, db, tmp_path):
    svc, clock, ig, notif, posts = setup(cfg, db, tmp_path, start=local(2026, 12, 14, 8, 0))
    await svc.tick()
    await svc.approve(posts[0].id)
    await svc.set_caption(posts[0].id, "Yangi izoh")
    p = db.get_post(posts[0].id)
    assert p.status == PENDING and p.caption == "Yangi izoh"
    assert len(notif.asks) == 2


async def test_unapprove(cfg, db, tmp_path):
    svc, clock, ig, notif, posts = setup(cfg, db, tmp_path, start=local(2026, 12, 14, 8, 0))
    await svc.tick()
    await svc.approve(posts[0].id)
    await svc.unapprove(posts[0].id)
    clock.now = local(2026, 12, 14, 9, 0)
    await svc.tick()
    assert ig.calls == []


async def test_failure_and_retry(cfg, db, tmp_path):
    svc, clock, ig, notif, posts = setup(cfg, db, tmp_path, fail=True, start=local(2026, 12, 14, 8, 0))
    await svc.tick()
    clock.now = local(2026, 12, 14, 9, 0)
    await svc.approve(posts[0].id)
    await svc.wait_publishing()
    assert db.get_post(posts[0].id).status == FAILED
    assert any(b[0][1] == f"rt:{posts[0].id}" for b in [notif.marks[-1][2][0]])
    ig.fail = False
    await svc.retry(posts[0].id)
    await svc.wait_publishing()
    assert db.get_post(posts[0].id).status == PUBLISHED


async def test_first_start_after_slot_does_not_offer_past_slot(cfg, db, tmp_path):
    svc, clock, ig, notif, posts = setup(cfg, db, tmp_path, start=local(2026, 12, 14, 9, 30))
    await svc.tick()
    assert notif.asks == []
    clock.now = local(2026, 12, 14, 13, 0)
    await svc.tick()
    assert len(notif.asks) == 1


async def test_recover_marks_publishing_failed(cfg, db, tmp_path):
    svc, clock, ig, notif, posts = setup(cfg, db, tmp_path)
    db.update(posts[0].id, status=PUBLISHING)
    await svc.recover()
    assert db.get_post(posts[0].id).status == FAILED
    assert ig.calls == []


async def test_offer_now(cfg, db, tmp_path):
    svc, clock, ig, notif, posts = setup(cfg, db, tmp_path)
    p = await svc.offer_now()
    assert "darhol" in notif.asks[-1][1]
    await svc.approve(p.id)
    await svc.wait_publishing()
    assert db.get_post(p.id).status == PUBLISHED


async def test_token_refresh_weekly(cfg, db, tmp_path):
    svc, clock, ig, notif, posts = setup(cfg, db, tmp_path)
    svc.init_token()
    assert svc.get_token() == "tok"
    assert not await svc.maybe_refresh_token(clock.now + timedelta(days=1))
    assert await svc.maybe_refresh_token(clock.now + timedelta(days=8))
    assert svc.get_token() == "tok-new"
    # .env da yangi token qo'yilsa, o'shani oladi
    cfg.ig_access_token = "tok2"
    svc.init_token()
    assert svc.get_token() == "tok2"


async def test_tashkent_slots(cfg, db, tmp_path):
    svc, *_ = setup(cfg, db, tmp_path, n=0)
    slots = svc.slot_times(local(2026, 12, 14, 12, 0))
    hours = sorted({s.hour for s in slots})
    assert hours == [4, 9, 14]  # 09:00, 14:00, 19:00 Toshkent = 04, 09, 14 UTC
