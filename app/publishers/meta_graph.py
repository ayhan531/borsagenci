import logging
import time
from pathlib import Path
from typing import Dict, Optional

import httpx

from app.publishers.base import BasePublisher, PublishResult

logger = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.facebook.com/v21.0"


class MetaGraphPublisher(BasePublisher):
    """
    Hardened Meta Graph API v21.0 publisher for Instagram Business + Facebook Page.
    Polls IG container status before publishing and retries transient network errors.
    """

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

    def verify_connection(self) -> Dict:
        """Check if Meta Page & IG Business tokens are valid and reachable."""
        if not self.access_token:
            return {"ok": False, "error": "META_PAGE_ACCESS_TOKEN missing"}
        result: Dict = {"ok": True}
        try:
            with httpx.Client(timeout=15.0) as client:
                if self.page_id:
                    fb = client.get(
                        f"{GRAPH_BASE}/{self.page_id}",
                        params={"fields": "id,name", "access_token": self.access_token},
                    ).json()
                    result["facebook_page"] = fb
                if self.ig_account_id:
                    ig = client.get(
                        f"{GRAPH_BASE}/{self.ig_account_id}",
                        params={"fields": "id,username", "access_token": self.access_token},
                    ).json()
                    result["instagram_account"] = ig
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        return result

    def _wait_for_container(self, client: httpx.Client, creation_id: str, timeout_sec: int = 60) -> bool:
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            resp = client.get(
                f"{GRAPH_BASE}/{creation_id}",
                params={"fields": "status_code", "access_token": self.access_token},
            )
            status = resp.json().get("status_code")
            if status in ("FINISHED", "PUBLISHED"):
                return True
            if status in ("ERROR", "EXPIRED"):
                logger.error("IG container %s failed with status=%s (%s)", creation_id, status, resp.text)
                return False
            time.sleep(3)
        return True  # Attempt publish if status polling timed out

    def _ig_create_and_publish(self, params: dict) -> PublishResult:
        if not self.ig_account_id or not self.access_token:
            return PublishResult(success=False, platform="instagram_graph", error="Missing IG_BUSINESS_ACCOUNT_ID or token")

        last_error = ""
        for attempt in range(2):
            try:
                with httpx.Client(timeout=45.0) as client:
                    create_resp = client.post(
                        f"{GRAPH_BASE}/{self.ig_account_id}/media",
                        data={**params, "access_token": self.access_token},
                    )
                    create_data = create_resp.json()
                    creation_id = create_data.get("id")
                    if not creation_id:
                        last_error = str(create_data)
                        time.sleep(2)
                        continue

                    wait_sec = 75 if params.get("media_type") == "REELS" else 25
                    if not self._wait_for_container(client, creation_id, timeout_sec=wait_sec):
                        last_error = f"Container {creation_id} processing failed"
                        continue

                    pub_resp = client.post(
                        f"{GRAPH_BASE}/{self.ig_account_id}/media_publish",
                        data={"creation_id": creation_id, "access_token": self.access_token},
                    )
                    pub_data = pub_resp.json()
                    if "id" in pub_data:
                        return PublishResult(success=True, platform="instagram_graph", remote_id=pub_data["id"])
                    last_error = str(pub_data)
            except Exception as exc:
                last_error = str(exc)
                time.sleep(2 * (attempt + 1))

        return PublishResult(success=False, platform="instagram_graph", error=last_error)

    def _fb_post_photo(self, image_url: str, caption: str) -> Optional[str]:
        if not self.page_id or not self.access_token:
            return None
        try:
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(
                    f"{GRAPH_BASE}/{self.page_id}/photos",
                    data={"url": image_url, "caption": caption, "access_token": self.access_token},
                )
                data = resp.json()
                if "id" not in data:
                    logger.warning("Facebook page photo response: %s", data)
                return data.get("id")
        except Exception as exc:
            logger.warning("Facebook page photo failed: %s", exc)
            return None

    def _fb_post_video(self, video_url: str, description: str) -> Optional[str]:
        if not self.page_id or not self.access_token:
            return None
        try:
            with httpx.Client(timeout=60.0) as client:
                resp = client.post(
                    f"{GRAPH_BASE}/{self.page_id}/videos",
                    data={"file_url": video_url, "description": description, "access_token": self.access_token},
                )
                data = resp.json()
                if "id" not in data:
                    logger.warning("Facebook page video response: %s", data)
                return data.get("id")
        except Exception as exc:
            logger.warning("Facebook page video failed: %s", exc)
            return None

    def publish_feed_photo(self, image_path: Path, caption: str) -> PublishResult:
        url = self._media_url(image_path)
        ig_res = self._ig_create_and_publish({"image_url": url, "caption": caption})
        fb_id = self._fb_post_photo(url, caption)
        if fb_id:
            logger.info("Published photo to Facebook Page: %s", fb_id)
        return ig_res

    def publish_story(self, image_path: Path, caption: str = "") -> PublishResult:
        url = self._media_url(image_path)
        ig_res = self._ig_create_and_publish({"image_url": url, "media_type": "STORIES"})
        if caption:
            # Also share story highlight/update to Facebook Page feed if caption provided
            self._fb_post_photo(url, caption)
        return ig_res

    def publish_reel(self, video_path: Path, caption: str) -> PublishResult:
        url = self._media_url(video_path)
        ig_res = self._ig_create_and_publish({"video_url": url, "caption": caption, "media_type": "REELS"})
        fb_id = self._fb_post_video(url, caption)
        if fb_id:
            logger.info("Published video/reel to Facebook Page: %s", fb_id)
        return ig_res

    def run_engagement_cycle(self, ai_engine, storage) -> dict:
        """Reply to unanswered comments on recent Instagram Business posts & Facebook Page posts."""
        if not self.ig_account_id or not self.access_token:
            return {"replied": 0, "reason": "No IG Graph credentials"}

        replied = 0
        try:
            with httpx.Client(timeout=25.0) as client:
                media_resp = client.get(
                    f"{GRAPH_BASE}/{self.ig_account_id}/media",
                    params={"fields": "id", "limit": 4, "access_token": self.access_token},
                )
                for item in media_resp.json().get("data", []):
                    comments_resp = client.get(
                        f"{GRAPH_BASE}/{item['id']}/comments",
                        params={"fields": "id,text,username,replies", "limit": 6, "access_token": self.access_token},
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
                            storage.log_engagement(
                                "comment_reply", target_user=c.get("username", ""), target_media_id=item["id"]
                            )
        except Exception as exc:
            logger.warning("Graph comment reply cycle error: %s", exc)
        return {"replied": replied}
