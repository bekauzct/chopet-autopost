"""Instagram API (Instagram Login) orqali post joylash.

Rasmiy oqim: 1) /{ig-user-id}/media bilan konteyner yaratish (fayl ochiq https manzilda bo'ladi),
2) konteyner status_code FINISHED bo'lishini kutish, 3) /{ig-user-id}/media_publish.
Hujjat: developers.facebook.com/docs/instagram-platform/content-publishing
"""
from __future__ import annotations

import asyncio
import logging
from typing import Awaitable, Callable

import httpx

log = logging.getLogger(__name__)

GRAPH = "https://graph.instagram.com"
FB_GRAPH = "https://graph.facebook.com"


class IGError(Exception):
    pass


class InstagramClient:
    def __init__(
        self,
        user_id: str,
        get_token: Callable[[], str],
        version: str = "v25.0",
        http: httpx.AsyncClient | None = None,
        poll_interval: float = 15.0,
        poll_timeout: float = 600.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        fb_tokens: Callable[[], list[str]] | None = None,
        fb_version: str = "v25.0",
    ):
        self.user_id = user_id
        self.get_token = get_token
        self.version = version
        self.http = http or httpx.AsyncClient(timeout=120)
        self.poll_interval = poll_interval
        self.poll_timeout = poll_timeout
        self.sleep = sleep
        # Facebook Login tokenlari (sahifa tokeni, foydalanuvchi tokeni): faqat postni o'chirish uchun
        self.fb_tokens = fb_tokens
        self.fb_version = fb_version

    @property
    def can_delete_media(self) -> bool:
        return bool(self.fb_tokens and [t for t in self.fb_tokens() if t])

    async def delete_media(self, media_id: str) -> None:
        """Postni (rasm, video, Reels, story yoki butun karusel) o'chiradi. Faqat Facebook Login orqali ishlaydi."""
        tokens = [t for t in (self.fb_tokens() if self.fb_tokens else []) if t]
        if not tokens:
            raise IGError("Postni o'chirish uchun Facebook ulanishi sozlanmagan (install.sh, Facebook qadami).")
        last: IGError | None = None
        for tok in tokens:
            resp = await self.http.delete(f"{FB_GRAPH}/{self.fb_version}/{media_id}", params={"access_token": tok})
            try:
                self._check(resp)
                return
            except IGError as e:
                last = e
        raise last

    def _url(self, path: str) -> str:
        return f"{GRAPH}/{self.version}/{path.lstrip('/')}"

    @staticmethod
    def _check(resp: httpx.Response) -> dict:
        try:
            data = resp.json()
        except ValueError:
            raise IGError(f"HTTP {resp.status_code}: {resp.text[:300]}")
        if resp.status_code >= 400 or "error" in data:
            err = data.get("error", {})
            msg = err.get("error_user_msg") or err.get("message") or resp.text[:300]
            code = err.get("code")
            raise IGError(f"Instagram xatosi ({code}): {msg}")
        return data

    async def _post(self, path: str, data: dict) -> dict:
        data = {**data, "access_token": self.get_token()}
        return self._check(await self.http.post(self._url(path), data=data))

    async def _get(self, path: str, params: dict | None = None) -> dict:
        params = {**(params or {}), "access_token": self.get_token()}
        return self._check(await self.http.get(self._url(path), params=params))

    # ---- konteynerlar ----
    async def create_image(self, url: str, caption: str | None = None, carousel_item: bool = False) -> str:
        data = {"image_url": url}
        if carousel_item:
            data["is_carousel_item"] = "true"
        elif caption:
            data["caption"] = caption
        return (await self._post(f"{self.user_id}/media", data))["id"]

    async def create_video(self, url: str, caption: str | None = None, carousel_item: bool = False) -> str:
        if carousel_item:
            data = {"media_type": "VIDEO", "video_url": url, "is_carousel_item": "true"}
        else:
            data = {"media_type": "REELS", "video_url": url, "share_to_feed": "true"}
            if caption:
                data["caption"] = caption
        return (await self._post(f"{self.user_id}/media", data))["id"]

    async def create_story(self, mkind: str, url: str) -> str:
        key = "image_url" if mkind == "IMAGE" else "video_url"
        return (await self._post(f"{self.user_id}/media", {"media_type": "STORIES", key: url}))["id"]

    async def create_carousel(self, children: list[str], caption: str) -> str:
        data = {"media_type": "CAROUSEL", "children": ",".join(children)}
        if caption:
            data["caption"] = caption
        return (await self._post(f"{self.user_id}/media", data))["id"]

    async def wait_ready(self, container_id: str) -> None:
        waited = 0.0
        while True:
            data = await self._get(container_id, {"fields": "status_code,status"})
            code = data.get("status_code")
            if code == "FINISHED":
                return
            if code in ("ERROR", "EXPIRED"):
                raise IGError(f"Instagram faylni qayta ishlay olmadi ({code}): {data.get('status', '')}")
            if code == "PUBLISHED":
                return
            if waited >= self.poll_timeout:
                raise IGError("Instagram faylni juda uzoq qayta ishlayapti, keyinroq qayta urinib ko'ring.")
            await self.sleep(self.poll_interval)
            waited += self.poll_interval

    async def publish(self, container_id: str) -> str:
        return (await self._post(f"{self.user_id}/media_publish", {"creation_id": container_id}))["id"]

    async def permalink(self, media_id: str) -> str | None:
        try:
            return (await self._get(media_id, {"fields": "permalink"})).get("permalink")
        except IGError:
            return None

    async def publishing_limit(self) -> dict:
        data = await self._get(f"{self.user_id}/content_publishing_limit", {"fields": "quota_usage,config"})
        return (data.get("data") or [{}])[0]

    async def me(self) -> dict:
        return await self._get("me", {"fields": "user_id,username,account_type"})

    async def refresh_token(self, token: str) -> tuple[str, int]:
        """Uzoq muddatli tokenni yana 60 kunga uzaytiradi. Token kamida 24 soatlik bo'lishi kerak."""
        resp = await self.http.get(
            f"{GRAPH}/refresh_access_token",
            params={"grant_type": "ig_refresh_token", "access_token": token},
        )
        data = self._check(resp)
        return data["access_token"], int(data.get("expires_in", 0))

    # ---- postlar ro'yxati, statistika, izohlar ----
    async def list_media(self, limit: int = 25) -> list[dict]:
        data = await self._get(f"{self.user_id}/media", {
            "fields": "id,caption,media_type,media_product_type,timestamp,permalink,comments_count,like_count,"
                      "is_comment_enabled",
            "limit": str(limit),
        })
        return data.get("data", [])

    async def account(self) -> dict:
        return await self._get(self.user_id, {"fields": "username,followers_count,media_count"})

    async def media_insights(self, media_id: str, metrics: list[str]) -> dict[str, float]:
        """Metrikalarni bitta so'rovda oladi; bittasi mos kelmasa, birma-bir urinib ko'radi."""
        def parse(data: dict) -> dict[str, float]:
            out = {}
            for item in data.get("data", []):
                vals = item.get("values") or []
                if vals and "value" in vals[0]:
                    out[item["name"]] = vals[0]["value"]
                elif isinstance(item.get("total_value"), dict):
                    out[item["name"]] = item["total_value"].get("value")
            return out
        try:
            return parse(await self._get(f"{media_id}/insights", {"metric": ",".join(metrics)}))
        except IGError:
            out = {}
            for m in metrics:
                try:
                    out.update(parse(await self._get(f"{media_id}/insights", {"metric": m})))
                except IGError:
                    pass
            return out

    async def comments(self, media_id: str) -> list[dict]:
        data = await self._get(f"{media_id}/comments", {"fields": "id,text,username,timestamp", "limit": "50"})
        return data.get("data", [])

    async def reply_comment(self, comment_id: str, message: str) -> str:
        return (await self._post(f"{comment_id}/replies", {"message": message}))["id"]

    async def hide_comment(self, comment_id: str, hide: bool = True) -> None:
        await self._post(comment_id, {"hide": "true" if hide else "false"})

    async def delete_comment(self, comment_id: str) -> None:
        params = {"access_token": self.get_token()}
        self._check(await self.http.delete(self._url(comment_id), params=params))

    async def set_comments_enabled(self, media_id: str, enabled: bool) -> None:
        await self._post(media_id, {"comment_enabled": "true" if enabled else "false"})

    # ---- Direct xabarlar (Conversations API, webhook kerak emas) ----
    async def conversations(self, limit: int = 20) -> list[dict]:
        data = await self._get("me/conversations", {"platform": "instagram", "limit": str(limit)})
        return data.get("data", [])

    async def conversation_message_ids(self, conv_id: str) -> list[str]:
        data = await self._get(conv_id, {"fields": "messages"})
        return [m["id"] for m in (data.get("messages") or {}).get("data", [])]

    async def message(self, message_id: str) -> dict:
        return await self._get(message_id, {"fields": "id,created_time,from,to,message"})

    async def send_message(self, recipient_id: str, text: str) -> str:
        resp = await self.http.post(
            self._url("me/messages"),
            params={"access_token": self.get_token()},
            json={"recipient": {"id": recipient_id}, "message": {"text": text}},
        )
        return self._check(resp).get("message_id", "")

    # ---- to'liq post ----
    async def publish_post(self, kind: str, items: list[tuple[str, str]], caption: str) -> tuple[str, str | None]:
        """items: [(IMAGE|VIDEO, https url)]. Qaytaradi: (media id, permalink)."""
        if kind == "IMAGE":
            cid = await self.create_image(items[0][1], caption)
        elif kind == "REELS":
            cid = await self.create_video(items[0][1], caption)
        elif kind == "STORY":
            cid = await self.create_story(items[0][0], items[0][1])
        elif kind == "CAROUSEL":
            children = []
            for mkind, url in items:
                if mkind == "IMAGE":
                    c = await self.create_image(url, carousel_item=True)
                else:
                    c = await self.create_video(url, carousel_item=True)
                children.append(c)
            for c in children:
                await self.wait_ready(c)
            cid = await self.create_carousel(children, caption)
        else:
            raise IGError(f"Noma'lum post turi: {kind}")
        await self.wait_ready(cid)
        media_id = await self.publish(cid)
        return media_id, await self.permalink(media_id)


class DryRunInstagram:
    """DRY_RUN=1 bo'lganda: Instagram'ga hech narsa yubormaydi, faqat jurnalga yozadi."""

    def __init__(self):
        self.calls: list[tuple[str, list, str]] = []

    async def publish_post(self, kind, items, caption):
        self.calls.append((kind, items, caption))
        log.info("DRY_RUN: %s %s", kind, [u for _, u in items])
        return f"dry-{len(self.calls)}", None

    async def refresh_token(self, token):
        return token, 60 * 24 * 3600

    async def me(self):
        return {"username": "(sinov rejimi)"}

    async def account(self):
        return {"username": "(sinov rejimi)", "followers_count": 0, "media_count": 0}

    async def list_media(self, limit=25):
        return []
