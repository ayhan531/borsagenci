import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from app.publishers.base import BasePublisher, PublishResult
from app.publishers.x_twitter import _fit_tweet_length

logger = logging.getLogger(__name__)

BUFFER_GQL_URL = "https://api.buffer.com/graphql"

CREATE_POST_MUTATION = """
mutation CreatePost($input: CreatePostInput!) {
  createPost(input: $input) {
    ... on PostActionSuccess {
      post {
        id
        status
        channelService
      }
    }
    ... on InvalidInputError { message }
    ... on LimitReachedError { message }
    ... on UnexpectedError { message }
    ... on RestProxyError { message }
    ... on UnauthorizedError { message }
    ... on NotFoundError { message }
  }
}
"""


class BufferPublisher(BasePublisher):
    """
    Direct Buffer GraphQL API publisher (`https://api.buffer.com/graphql`).
    Auto-discovers all connected Buffer channels (Instagram, X/Twitter, Facebook Page)
    and publishes immediately (`shareNow`) without Make.com/Zapier middlemen.
    """

    def __init__(self, api_key: str, public_base_url: str):
        self.api_key = api_key.strip()
        self.public_base_url = public_base_url.rstrip("/")
        self._org_id: Optional[str] = None
        self._channels_cache: List[Dict[str, Any]] = []
        self._channels_fetched_at: float = 0.0

    def _media_url(self, file_path: Path) -> str:
        return f"{self.public_base_url}/media/{file_path.name}"

    def _gql(self, query: str, variables: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not self.api_key:
            raise RuntimeError("BUFFER_API_KEY is not configured")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload: Dict[str, Any] = {"query": query}
        if variables:
            payload["variables"] = variables

        last_err = ""
        for attempt in range(3):
            try:
                with httpx.Client(timeout=30.0) as client:
                    resp = client.post(BUFFER_GQL_URL, headers=headers, json=payload)
                    if resp.status_code == 200:
                        return resp.json()
                    last_err = f"HTTP {resp.status_code}: {resp.text[:250]}"
            except Exception as exc:
                last_err = str(exc)
            time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"Buffer GraphQL request failed: {last_err}")

    def _get_channels(self, force_refresh: bool = False) -> List[Dict[str, Any]]:
        now = time.time()
        if not force_refresh and self._channels_cache and (now - self._channels_fetched_at) < 300:
            return self._channels_cache

        acc_res = self._gql("query { account { id organizations { id name } } }")
        orgs = ((acc_res.get("data") or {}).get("account") or {}).get("organizations") or []
        if not orgs:
            raise RuntimeError(f"No Buffer organizations found: {acc_res}")
        self._org_id = orgs[0]["id"]

        ch_res = self._gql(
            """
            query($orgId: OrganizationId!) {
              channels(input: { organizationId: $orgId }) {
                id name service displayName type isDisconnected
              }
            }
            """,
            {"orgId": self._org_id},
        )
        all_ch = (ch_res.get("data") or {}).get("channels") or []
        self._channels_cache = [c for c in all_ch if not c.get("isDisconnected")]
        self._channels_fetched_at = now
        return self._channels_cache

    def verify_connection(self) -> Dict[str, Any]:
        if not self.api_key:
            return {"ok": False, "error": "BUFFER_API_KEY missing"}
        try:
            channels = self._get_channels(force_refresh=True)
            ids = [c["id"] for c in channels]
            limits = {}
            if ids:
                lim_res = self._gql(
                    """
                    query($ids: [ChannelId!]!) {
                      dailyPostingLimits(input: { channelIds: $ids }) {
                        channelId isAtLimit limit scheduled sent
                      }
                    }
                    """,
                    {"ids": ids},
                )
                for row in (lim_res.get("data") or {}).get("dailyPostingLimits") or []:
                    limits[row["channelId"]] = row
            return {
                "ok": True,
                "organization_id": self._org_id,
                "channels": [
                    {
                        "id": c["id"],
                        "service": c["service"],
                        "name": c["name"],
                        "type": c.get("type"),
                        "limits": limits.get(c["id"]),
                    }
                    for c in channels
                ],
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _create_post(
        self,
        channel: Dict[str, Any],
        text: str,
        assets: List[Dict[str, Any]],
        metadata: Optional[Dict[str, Any]] = None,
    ) -> PublishResult:
        service = channel["service"]
        post_input: Dict[str, Any] = {
            "channelId": channel["id"],
            "text": text,
            "assets": assets,
            "mode": "shareNow",
            "schedulingType": "automatic",
            "needsApproval": False,
        }
        if metadata:
            post_input["metadata"] = metadata

        try:
            res = self._gql(CREATE_POST_MUTATION, {"input": post_input})
            if res.get("errors"):
                return PublishResult(success=False, platform=f"buffer_{service}", error=str(res["errors"]))
            payload = (res.get("data") or {}).get("createPost") or {}
            post_obj = payload.get("post")
            if post_obj and post_obj.get("id"):
                return PublishResult(
                    success=True,
                    platform=f"buffer_{service}",
                    remote_id=str(post_obj["id"]),
                )
            return PublishResult(
                success=False,
                platform=f"buffer_{service}",
                error=str(payload.get("message") or payload),
            )
        except Exception as exc:
            return PublishResult(success=False, platform=f"buffer_{service}", error=str(exc))

    def publish_to_all(
        self,
        media_path: Path,
        caption: str,
        x_text: str = "",
        post_type: str = "feed",  # feed | story | reel
    ) -> List[PublishResult]:
        channels = self._get_channels()
        if not channels:
            return [PublishResult(success=False, platform="buffer", error="No connected Buffer channels")]

        is_video = media_path.suffix.lower() == ".mp4"
        media_url = self._media_url(media_path)
        fallback_img = media_path.with_suffix(".png")
        fallback_url = self._media_url(fallback_img) if (is_video and fallback_img.exists()) else None

        results: List[PublishResult] = []
        for ch in channels:
            svc = ch["service"]
            if post_type == "story" and svc not in ("instagram", "facebook", "twitter"):
                continue

            if svc == "twitter":
                if post_type == "story" and not (x_text or caption):
                    continue
                ch_text = _fit_tweet_length(x_text or caption, 275)
                assets = [{"video": {"url": media_url}}] if is_video else [{"image": {"url": media_url}}]
                res = self._create_post(ch, ch_text, assets)
                if not res.success and is_video and fallback_url:
                    res = self._create_post(ch, ch_text, [{"image": {"url": fallback_url}}])
                results.append(res)
            elif svc == "instagram":
                ig_type = "story" if post_type == "story" else ("reel" if is_video else "post")
                ig_text = "" if ig_type == "story" else caption
                meta = {"instagram": {"type": ig_type, "shouldShareToFeed": (ig_type != "story")}}
                assets = [{"video": {"url": media_url}}] if is_video else [{"image": {"url": media_url}}]
                res = self._create_post(ch, ig_text, assets, metadata=meta)
                if not res.success and is_video and fallback_url:
                    res = self._create_post(
                        ch,
                        caption,
                        [{"image": {"url": fallback_url}}],
                        metadata={"instagram": {"type": "post", "shouldShareToFeed": True}},
                    )
                results.append(res)
            elif svc == "facebook":
                if post_type == "story" and not caption:
                    continue
                fb_type = "reel" if is_video else "post"
                meta = {"facebook": {"type": fb_type}}
                assets = [{"video": {"url": media_url}}] if is_video else [{"image": {"url": media_url}}]
                res = self._create_post(ch, caption, assets, metadata=meta)
                if not res.success and is_video and fallback_url:
                    res = self._create_post(
                        ch,
                        caption,
                        [{"image": {"url": fallback_url}}],
                        metadata={"facebook": {"type": "post"}},
                    )
                results.append(res)
            else:
                assets = [{"video": {"url": media_url}}] if is_video else [{"image": {"url": media_url}}]
                results.append(self._create_post(ch, caption, assets))

        return results

    def publish_feed_photo(self, image_path: Path, caption: str) -> PublishResult:
        res_list = self.publish_to_all(image_path, caption, post_type="feed")
        ok = any(r.success for r in res_list)
        ids = ",".join(f"{r.platform}:{r.remote_id}" for r in res_list if r.remote_id)
        errs = "; ".join(f"{r.platform}:{r.error}" for r in res_list if not r.success)
        return PublishResult(success=ok, platform="buffer", remote_id=ids or None, error=errs or None)

    def publish_story(self, image_path: Path, caption: str = "") -> PublishResult:
        res_list = self.publish_to_all(image_path, caption, post_type="story")
        ok = any(r.success for r in res_list)
        ids = ",".join(f"{r.platform}:{r.remote_id}" for r in res_list if r.remote_id)
        errs = "; ".join(f"{r.platform}:{r.error}" for r in res_list if not r.success)
        return PublishResult(success=ok, platform="buffer_story", remote_id=ids or None, error=errs or None)

    def publish_reel(self, video_path: Path, caption: str) -> PublishResult:
        res_list = self.publish_to_all(video_path, caption, post_type="reel")
        ok = any(r.success for r in res_list)
        ids = ",".join(f"{r.platform}:{r.remote_id}" for r in res_list if r.remote_id)
        errs = "; ".join(f"{r.platform}:{r.error}" for r in res_list if not r.success)
        return PublishResult(success=ok, platform="buffer_reel", remote_id=ids or None, error=errs or None)
