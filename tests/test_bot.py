from autopost.bot import build_router, keyboard
from autopost.service import AutoPost, approval_buttons

from .conftest import FakeIG, FakeNotifier


def test_router_builds(cfg, db):
    svc = AutoPost(cfg, db, FakeIG(), FakeNotifier())
    assert build_router(svc, 1) is not None
    kb = keyboard(approval_buttons(5))
    assert kb.inline_keyboard[0][0].callback_data == "ap:5"
