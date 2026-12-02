import logging
from pathlib import Path
from typing import Dict, List, Optional

import tweepy

from app.publishers.base import BasePublisher, PublishResult

logger = logging.getLogger(__name__)


def _fit_tweet_length(text: str, limit: int = 275) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    truncated = clean[: limit - 1].rsplit(" ", 1)[0]
    return f"{truncated}…"


class XTwitterPublisher(BasePublisher):
    """Official X (Twitter) API v2 + v1.1 media publisher using OAuth 1.0a credentials."""

    def __init__(
        self,
        api_key: str,
        api_secret: str,
        access_token: str,
        access_token_secret: str,
        bearer_token: str = "",
        max_daily_replies: int = 12,
    ):
        self.api_key = api_key
        self.api_secret = api_secret
        self.access_token = access_token
        self.access_token_secret = access_token_secret
        self.bearer_token = bearer_token
        self.max_daily_replies = max_daily_replies

    def _is_configured(self) -> bool:
        return bool(
            self.api_key
            and self.api_secret
            and self.access_token
            and self.access_token_secret
        )

    def _clients(self) -> tuple[tweepy.Client, tweepy.API]:
        if not self._is_configured():
            raise RuntimeError("Missing X API credentials (X_API_KEY / SECRET / ACCESS_TOKEN / ACCESS_TOKEN_SECRET)")
        auth = tweepy.OAuth1UserHandler(
            self.api_key,
            self.api_secret,
            self.access_token,
            self.access_token_secret,
        )
        api_v1 = tweepy.API(auth)
        client_v2 = tweepy.Client(
            bearer_token=self.bearer_token or None,
            consumer_key=self.api_key,
            consumer_secret=self.api_secret,
            access_token=self.access_token,
            access_token_secret=self.access_token_secret,
        )
        return client_v2, api_v1

    def verify_connection(self) -> Dict:
        if not self._is_configured():
            return {"ok": False, "error": "X API credentials missing"}
        try:
            client, _ = self._clients()
            me = client.get_me()
            if me and me.data:
                return {"ok": True, "username": me.data.username, "id": str(me.data.id)}
            return {"ok": False, "error": "Could not fetch authenticated X user"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def publish_feed_photo(self, image_path: Path, caption: str) -> PublishResult:
        try:
            client, api_v1 = self._clients()
            media = api_v1.media_upload(filename=str(image_path))
            resp = client.create_tweet(
                text=_fit_tweet_length(caption),
                media_ids=[media.media_id],
            )
            tweet_id = str(resp.data["id"]) if resp and resp.data else None
            return PublishResult(success=bool(tweet_id), platform="x_twitter", remote_id=tweet_id)
        except Exception as exc:
            logger.error("X photo tweet failed: %s", exc)
            return PublishResult(success=False, platform="x_twitter", error=str(exc))

    def publish_story(
        self,
        image_path: Path,
        caption: str = "",
        poll_options: Optional[List[str]] = None,
    ) -> PublishResult:
        """On X, publish daily chat/poll tweets (with native X poll if options provided, otherwise chart image)."""
        if not caption and not poll_options:
            # Skip silent IG-only story mirror unless there is text/poll for X
            return PublishResult(success=True, platform="x_twitter", remote_id="skipped_silent_story")
        try:
            client, api_v1 = self._clients()
            if poll_options and len(poll_options) >= 2:
                opts = [o.strip()[:25] for o in poll_options[:4] if o.strip()]
                resp = client.create_tweet(
                    text=_fit_tweet_length(caption),
                    poll_options=opts,
                    poll_duration_minutes=720,
                )
            else:
                media = api_v1.media_upload(filename=str(image_path))
                resp = client.create_tweet(
                    text=_fit_tweet_length(caption),
                    media_ids=[media.media_id],
                )
            tweet_id = str(resp.data["id"]) if resp and resp.data else None
            return PublishResult(success=bool(tweet_id), platform="x_twitter", remote_id=tweet_id)
        except Exception as exc:
            logger.error("X poll/story tweet failed: %s", exc)
            return PublishResult(success=False, platform="x_twitter", error=str(exc))

    def publish_reel(self, video_path: Path, caption: str) -> PublishResult:
        try:
            client, api_v1 = self._clients()
            media = api_v1.media_upload(
                filename=str(video_path),
                media_category="tweet_video",
                chunked=True,
            )
            resp = client.create_tweet(
                text=_fit_tweet_length(caption),
                media_ids=[media.media_id],
            )
            tweet_id = str(resp.data["id"]) if resp and resp.data else None
            return PublishResult(success=bool(tweet_id), platform="x_twitter", remote_id=tweet_id)
        except Exception as exc:
            logger.error("X video tweet failed: %s", exc)
            return PublishResult(success=False, platform="x_twitter", error=str(exc))

    def run_engagement_cycle(self, ai_engine, storage) -> dict:
        """Reply politely to unanswered mentions on X within daily limits."""
        if not self._is_configured():
            return {"x_replied": 0, "reason": "No X API credentials"}
        replied = 0
        try:
            client, _ = self._clients()
            me = client.get_me()
            if not me or not me.data:
                return {"x_replied": 0, "reason": "Could not resolve X user"}
            mentions = client.get_users_mentions(
                id=me.data.id,
                max_results=5,
                expansions=["author_id"],
            )
            users_map = {}
            if mentions.includes and "users" in mentions.includes:
                users_map = {u.id: u.username for u in mentions.includes["users"]}

            for tw in mentions.data or []:
                if storage.count_today_actions("x_reply") >= self.max_daily_replies:
                    break
                if storage.has_engaged("x_reply", str(tw.id)):
                    continue
                username = users_map.get(tw.author_id, "dostum")
                reply_text = _fit_tweet_length(ai_engine.generate_comment_reply(tw.text, username), 260)
                client.create_tweet(text=reply_text, in_reply_to_tweet_id=tw.id)
                storage.log_engagement("x_reply", target_user=username, target_media_id=str(tw.id))
                replied += 1
        except Exception as exc:
            logger.warning("X engagement cycle error: %s", exc)
            return {"x_replied": replied, "error": str(exc)}
        return {"x_replied": replied}
