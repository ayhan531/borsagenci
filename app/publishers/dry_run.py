import logging
from pathlib import Path
from uuid import uuid4

from app.publishers.base import BasePublisher, PublishResult

logger = logging.getLogger(__name__)


class DryRunPublisher(BasePublisher):
    """Simulates publishing locally without hitting external social media APIs."""

    def publish_feed_photo(self, image_path: Path, caption: str) -> PublishResult:
        logger.info("[DRY_RUN] Feed photo: %s | caption=%s...", image_path.name, caption[:80])
        return PublishResult(success=True, platform="dry_run", remote_id=f"dry_feed_{uuid4().hex[:8]}")

    def publish_story(self, image_path: Path, caption: str = "") -> PublishResult:
        logger.info("[DRY_RUN] Story: %s", image_path.name)
        return PublishResult(success=True, platform="dry_run", remote_id=f"dry_story_{uuid4().hex[:8]}")

    def publish_reel(self, video_path: Path, caption: str) -> PublishResult:
        logger.info("[DRY_RUN] Reel: %s | caption=%s...", video_path.name, caption[:80])
        return PublishResult(success=True, platform="dry_run", remote_id=f"dry_reel_{uuid4().hex[:8]}")
