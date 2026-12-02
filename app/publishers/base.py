from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class PublishResult:
    success: bool
    platform: str
    remote_id: Optional[str] = None
    error: Optional[str] = None


class BasePublisher(ABC):
    @abstractmethod
    def publish_feed_photo(self, image_path: Path, caption: str) -> PublishResult:
        ...

    @abstractmethod
    def publish_story(self, image_path: Path, caption: str = "") -> PublishResult:
        ...

    @abstractmethod
    def publish_reel(self, video_path: Path, caption: str) -> PublishResult:
        ...

    def run_engagement_cycle(self, ai_engine, storage) -> dict:
        """Optional engagement cycle (replying to comments, safe follow/unfollow)."""
        return {"skipped": True, "reason": "Not implemented for this publisher"}
