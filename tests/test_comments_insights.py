import csv

from autopost.comments import CommentWatcher
from autopost.db import get_comment
from autopost.insights import COLUMNS, CsvSink, InsightsCollector

from .conftest import FakeNotifier, local


class IGStub:
    def __init__(self):
        self.media = [{"id": "m1", "caption": "Vizitka chop etamiz\n#chopet", "comments_count": 1,
                       "media_product_type": "REELS", "media_type": "VIDEO", "permalink": "https://www.instagram.com/reel/a/",
                       "timestamp": "2026-12-14T04:00:00+0000", "like_count": 3},
                      {"id": "m2", "caption": "Karusel", "comments_count": 0, "media_product_type": "FEED",
                       "media_type": "CAROUSEL_ALBUM", "permalink": "https://www.instagram.com/p/b/",
                       "timestamp": "2026-12-13T14:00:00+0000"}]
        self.comments_by = {"m1": [{"id": "c1", "text": "Eski izoh", "username": "ali", "timestamp": "t"}], "m2": []}
        self.replies = []

    async def list_media(self, limit=25):
        return self.media

    async def comments(self, mid):
        return self.comments_by[mid]

    async def account(self):
        return {"username": "chop.et.uz", "followers_count": 120, "media_count": 2}

    async def reply_comment(self, cid, msg):
        self.replies.append((cid, msg))
        return "r1"

    async def media_insights(self, mid, metrics):
        if mid == "m1":
            return {"reach": 500, "views": 900, "saved": 12, "ig_reels_avg_watch_time": 4300}
        return {"reach": 80, "views": 100, "saved": 2, "total_interactions": 9}


class Drafter:
    async def draft(self, caption, user, text):
        return f"Rahmat, @{user}!"


async def test_comment_flow(db):
    ig, notif = IGStub(), FakeNotifier()
    w = CommentWatcher(db, ig, notif, Drafter())
    assert await w.poll() == 0              # birinchi marta: eski izohlar faqat eslab qolinadi
    assert notif.sent == []
    ig.media[0]["comments_count"] = 3
    ig.comments_by["m1"] += [
        {"id": "c2", "text": "Narxi qancha?", "username": "vali", "timestamp": "t"},
        {"id": "c3", "text": "Javobimiz", "username": "chop.et.uz", "timestamp": "t"},  # o'zimizniki
    ]
    assert await w.poll() == 1
    mid, text, buttons = notif.sent[0]
    assert "Narxi qancha?" in text and "Rahmat, @vali!" in text
    assert buttons[0][0][1].startswith("ca:")
    assert ig.replies == []                 # tasdiqsiz hech narsa chiqmaydi
    cid = int(buttons[0][0][1].split(":")[1])
    await w.set_draft(cid, "Narxlar Direct'da, yozing!")
    assert await w.approve(cid) == "Yuborildi"
    assert ig.replies == [("c2", "Narxlar Direct'da, yozing!")]
    assert get_comment(db, cid).status == "replied"
    assert await w.approve(cid) != "Yuborildi"   # ikki marta yuborilmaydi
    assert await w.poll() == 0


async def test_comment_skip_without_drafter(db):
    ig, notif = IGStub(), FakeNotifier()
    db.set("comments_initialized", "1")
    w = CommentWatcher(db, ig, notif, None)
    await w.poll()
    mid, text, buttons = notif.sent[0]
    assert all(not b[1].startswith("ca:") for row in buttons for b in row)
    cid = int(buttons[0][1][1].split(":")[1])
    assert await w.approve(cid) != "Yuborildi"
    assert await w.skip(cid) == "O'tkazildi"
    assert ig.replies == []


async def test_insights(cfg, db, tmp_path):
    sink = CsvSink(tmp_path / "ins.csv")
    col = InsightsCollector(cfg, db, IGStub(), FakeNotifier(), [sink])
    now = local(2026, 12, 14, 23, 31)
    assert col.due(now) and not col.due(local(2026, 12, 14, 22, 0))
    msg = await col.run(now)
    assert not col.due(now)
    rows = list(csv.reader(open(tmp_path / "ins.csv", encoding="utf-8")))
    assert rows[0] == COLUMNS and len(rows) == 3
    r = dict(zip(COLUMNS, rows[1]))
    assert r["turi"] == "REELS" and r["views"] == "900" and r["ortacha_korish_s"] == "4.3"
    assert r["obunachilar"] == "120" and r["joylangan"] == "2026-12-14 09:00"
    assert "Vizitka" in msg and "900" in msg
