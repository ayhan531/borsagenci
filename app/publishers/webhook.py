import logging
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from app.publishers.base import BasePublisher, PublishResult

logger = logging.getLogger(__name__)


class WebhookPublisher(BasePublisher):
    """
    Pushes rich post payloads (with public media URLs) to Make.com / Zapier / n8n webhooks.
    Enables zero-cost OAuth publishing to Instagram, Facebook Pages, and X (via Buffer/Make)
    without requiring Meta Developer SMS verification or paid X API credits.
    """

    def __init__(self, webhook_url: str, public_base_url: str, webhook_secret: str = ""):
        self.webhook_url = webhook_url.strip()
        self.public_base_url = public_base_url.rstrip("/")
        self.webhook_secret = webhook_secret.strip()

    def _media_url(self, file_path: Path) -> str:
        return f"{self.public_base_url}/media/{file_path.name}"

    def _send(self, payload: Dict[str, Any]) -> PublishResult:
        if not self.webhook_url:
            return PublishResult(success=False, platform="webhook", error="WEBHOOK_URL is not configured")

        headers = {"Content-Type": "application/json"}
        if self.webhook_secret:
            headers["X-Webhook-Secret"] = self.webhook_secret

        last_err = ""
        for attempt in range(3):
            try:
                with httpx.Client(timeout=20.0) as client:
                    resp = client.post(self.webhook_url, json=payload, headers=headers)
                    if 200 <= resp.status_code < 300:
                        return PublishResult(
                            success=True,
                            platform="webhook",
                            remote_id=f"wh_{int(time.time())}",
                        )
                    last_err = f"HTTP {resp.status_code}: {resp.text[:200]}"
            except Exception as exc:
                last_err = str(exc)
            time.sleep(2.0 * (attempt + 1))

        logger.error("Webhook publish failed: %s", last_err)
        return PublishResult(success=False, platform="webhook", error=last_err)

    def publish_rich(
        self,
        post_type: str,
        media_path: Path,
        caption: str,
        x_text: str = "",
        ticker: str = "",
        category: str = "",
        stage: str = "",
        headline: str = "",
        subtext: str = "",
        poll_question: str = "",
        poll_options: Optional[List[str]] = None,
    ) -> PublishResult:
        payload = {
            "event": "publish_post",
            "post_type": post_type,  # feed | story | reel | poll
            "media_type": "video" if media_path.suffix.lower() == ".mp4" else "image",
            "media_url": self._media_url(media_path),
            "media_filename": media_path.name,
            "ticker": ticker,
            "category": category,
            "stage": stage,
            "headline": headline,
            "subtext": subtext,
            "caption": caption,
            "x_text": x_text or caption[:275],
            "poll_question": poll_question,
            "poll_options": poll_options or [],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        return self._send(payload)

    def publish_feed_photo(self, image_path: Path, caption: str) -> PublishResult:
        return self.publish_rich(post_type="feed", media_path=image_path, caption=caption)

    def publish_story(self, image_path: Path, caption: str = "") -> PublishResult:
        return self.publish_rich(post_type="story", media_path=image_path, caption=caption)

    def publish_reel(self, video_path: Path, caption: str) -> PublishResult:
        return self.publish_rich(post_type="reel", media_path=video_path, caption=caption)
