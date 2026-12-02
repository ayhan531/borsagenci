import logging
import time
from pathlib import Path
from typing import Optional

import httpx

from app.publishers.base import BasePublisher, PublishResult

logger = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.facebook.com/v21.0"


class MetaGraphPublisher(BasePublisher):
    """Official Meta Graph API v21.0 publisher for Instagram Business + Facebook Page."""

    def __init__(
        self,
        access_token: str,
        page_id: str,
        ig_account_id: str,
        public_base_url: str,
    ):
        self.access_token = access_token
        self.page_id = page_id
        self.ig_account_id = ig_account_id
        self.public_base_url = public_base_url.rstrip("/")

    def _media_url(self, file_path: Path) -> str:
        return f"{self.public_base_url}/media/{file_path.name}"

    def _ig_create_and_publish(self, params: dict) -> PublishResult:
        if not self.ig_account_id or not self.access_token:
            return PublishResult(success=False, platform="instagram_graph", error="Missing IG_BUSINESS_ACCOUNT_ID or token")
        try:
            with httpx.Client(timeout=45.0) as client:
                create_resp = client.post(
                    f"{GRAPH_BASE}/{self.ig_account_id}/media",
                    data={**params, "access_token": self.access_token},
                )
                create_data = create_resp.json()
                creation_id = create_data.get("id")
                if not creation_id:
                    return PublishResult(success=False, platform="instagram_graph", error=str(create_data))

                # Wait briefly for container processing (especially for Reels)
                if params.get("media_type") == "REELS":
                    time.sleep(8)
                else:
                    time.sleep(2)

                pub_resp = client.post(
                    f"{GRAPH_BASE}/{self.ig_account_id}/media_publish",
                    data={"creation_id": creation_id, "access_token": self.access_token},
                )
                pub_data = pub_resp.json()
                if "id" in pub_data:
                    return PublishResult(success=True, platform="instagram_graph", remote_id=pub_data["id"])
                return PublishResult(success=False, platform="instagram_graph", error=str(pub_data))
        except Exception as exc:
            return PublishResult(success=False, platform="instagram_graph", error=str(exc))

    def _fb_post_photo(self, image_url: str, caption: str) -> Optional[str]:
        if not self.page_id or not self.access_token:
            return None
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(
                    f"{GRAPH_BASE}/{self.page_id}/photos",
                    data={"url": image_url, "caption": caption, "access_token": self.access_token},
                )
                return resp.json().get("id")
        except Exception as exc:
            logger.warning("Facebook page photo failed: %s", exc)
            return None

    def publish_feed_photo(self, image_path: Path, caption: str) -> PublishResult:
        url = self._media_url(image_path)
        ig_res = self._ig_create_and_publish({"image_url": url, "caption": caption})
        fb_id = self._fb_post_photo(url, caption)
        if fb_id:
            logger.info("Published to Facebook Page: %s", fb_id)
        return ig_res

    def publish_story(self, image_path: Path, caption: str = "") -> PublishResult:
        url = self._media_url(image_path)
        return self._ig_create_and_publish({"image_url": url, "media_type": "STORIES"})

    def publish_reel(self, video_path: Path, caption: str) -> PublishResult:
        url = self._media_url(video_path)
        return self._ig_create_and_publish({"video_url": url, "caption": caption, "media_type": "REELS"})

    def run_engagement_cycle(self, ai_engine, storage) -> dict:
        """Reply to unanswered comments on recent Instagram Business posts."""
        if not self.ig_account_id or not self.access_token:
            return {"replied": 0, "reason": "No IG Graph credentials"}

        replied = 0
        try:
            with httpx.Client(timeout=25.0) as client:
                media_resp = client.get(
                    f"{GRAPH_BASE}/{self.ig_account_id}/media",
                    params={"fields": "id", "limit": 3, "access_token": self.access_token},
                )
                for item in media_resp.json().get("data", []):
                    comments_resp = client.get(
                        f"{GRAPH_BASE}/{item['id']}/comments",
                        params={"fields": "id,text,username,replies", "limit": 5, "access_token": self.access_token},
                    )
                    for c in comments_resp.json().get("data", []):
                        if c.get("replies"):
                            continue
                        reply_text = ai_engine.generate_comment_reply(c.get("text", ""), c.get("username", "dostum"))
                        r = client.post(
                            f"{GRAPH_BASE}/{c['id']}/replies",
                            data={"message": reply_text, "access_token": self.access_token},
                        )
                        if r.status_code == 200:
                            replied += 1
                            storage.log_engagement("comment_reply", target_user=c.get("username", ""), target_media_id=item["id"])
        except Exception as exc:
            logger.warning("Graph comment reply cycle error: %s", exc)
        return {"replied": replied}
