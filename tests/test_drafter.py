import json

import httpx

from autopost.drafter import GeminiDrafter, make_drafter


def client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_gemini_draft_ok():
    seen = {}

    def handler(req: httpx.Request):
        seen["url"] = str(req.url)
        seen["key"] = req.headers.get("x-goog-api-key")
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"text": "o'ylash", "thought": True}, {"text": "Rahmat! Batafsil Direct'ga yozing 🙂"}]}}]})

    d = GeminiDrafter("k123", "Chop.et", "gemini-test", http=client(handler))
    out = await d.draft("Vizitka", "ali", "Narxi qancha?")
    assert out == "Rahmat! Batafsil Direct'ga yozing 🙂"
    assert seen["url"].endswith("/models/gemini-test:generateContent")
    assert seen["key"] == "k123"
    assert "Chop.et" in seen["body"]["systemInstruction"]["parts"][0]["text"]
    assert "Narxi qancha?" in seen["body"]["contents"][0]["parts"][0]["text"]


async def test_gemini_skip_and_errors():
    d = GeminiDrafter("k", "b", http=client(lambda r: httpx.Response(
        200, json={"candidates": [{"content": {"parts": [{"text": "SKIP"}]}}]})))
    assert await d.draft("", "x", "spam") is None
    d = GeminiDrafter("k", "b", http=client(lambda r: httpx.Response(429, json={"error": {"message": "quota"}})))
    assert await d.draft("", "x", "salom") is None
    d = GeminiDrafter("k", "b", http=client(lambda r: httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})))
    assert await d.draft("", "x", "salom") is None


def test_make_drafter_needs_key():
    assert make_drafter("", "b", "m") is None
    assert isinstance(make_drafter("k", "b", ""), GeminiDrafter)
