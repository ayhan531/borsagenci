import logging
import random
import time
from pathlib import Path
from typing import Optional

from app.publishers.base import BasePublisher, PublishResult

logger = logging.getLogger(__name__)


class InstagrapiPublisher(BasePublisher):
    """
    Optional unofficial Instagram Private API publisher.
    NOTE: Cloud IPs (like Render) can trigger Instagram checkpoints/2FA.
    Session cookies are persisted to data/ig_session.json to reduce re-logins.
    """

    def __init__(
        self,
        username: str,
        password: str,
        session_path: Path,
        max_daily_follows: int = 15,
        max_daily_comments: int = 12,
    ):
        self.username = username
        self.password = password
        self.session_path = session_path
        self.max_daily_follows = max_daily_follows
        self.max_daily_comments = max_daily_comments
        self._client = None

    def _get_client(self):
        if self._client is not None:
            return self._client
        if not self.username or not self.password:
            raise RuntimeError("IG_USERNAME or IG_PASSWORD is not set.")

        from instagrapi import Client

        cl = Client()
        cl.delay_range = [2, 5]
        if self.session_path.exists():
            try:
                cl.load_settings(self.session_path)
            except Exception as exc:
                logger.warning("Could not load existing IG session: %s", exc)

        cl.login(self.username, self.password)
        self.session_path.parent.mkdir(parents=True, exist_ok=True)
        cl.dump_settings(self.session_path)
        self._client = cl
        return cl

    def publish_feed_photo(self, image_path: Path, caption: str) -> PublishResult:
        try:
            cl = self._get_client()
            media = cl.photo_upload(image_path, caption=caption)
            return PublishResult(success=True, platform="instagrapi", remote_id=str(media.pk))
        except Exception as exc:
            logger.error("Instagrapi feed upload failed: %s", exc)
            return PublishResult(success=False, platform="instagrapi", error=str(exc))

    def publish_story(self, image_path: Path, caption: str = "") -> PublishResult:
        try:
            cl = self._get_client()
            media = cl.photo_upload_to_story(image_path, caption=caption)
            return PublishResult(success=True, platform="instagrapi", remote_id=str(media.pk))
        except Exception as exc:
            logger.error("Instagrapi story upload failed: %s", exc)
            return PublishResult(success=False, platform="instagrapi", error=str(exc))

    def publish_reel(self, video_path: Path, caption: str) -> PublishResult:
        try:
            cl = self._get_client()
            media = cl.clip_upload(video_path, caption=caption)
            return PublishResult(success=True, platform="instagrapi", remote_id=str(media.pk))
        except Exception as exc:
            logger.error("Instagrapi reel upload failed: %s", exc)
            return PublishResult(success=False, platform="instagrapi", error=str(exc))

    def run_engagement_cycle(self, ai_engine, storage) -> dict:
        """Rate-limited organic engagement on #bist100 / #borsa hashtags."""
        stats = {"followed": 0, "commented": 0}
        try:
            cl = self._get_client()
            medias = cl.hashtag_medias_recent("bist100", amount=6)
            for m in medias:
                if storage.count_today_actions("follow") < self.max_daily_follows:
                    cl.user_follow(m.user.pk)
                    storage.log_engagement("follow", target_user=m.user.username, target_media_id=str(m.pk))
                    stats["followed"] += 1
                    time.sleep(random.uniform(8, 16))

                if storage.count_today_actions("comment") < self.max_daily_comments:
                    reply = ai_engine.generate_comment_reply("Güzel paylaşım", m.user.username)
                    cl.media_comment(m.id, reply)
                    storage.log_engagement("comment", target_user=m.user.username, target_media_id=str(m.pk))
                    stats["commented"] += 1
                    time.sleep(random.uniform(10, 20))
                break  # 1-2 interactions per cycle to stay safe
        except Exception as exc:
            logger.warning("Instagrapi engagement cycle halted: %s", exc)
            stats["error"] = str(exc)
        return stats
