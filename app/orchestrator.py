import logging
import time
from typing import Dict, List

from app.ai_engine import ARC_STAGES, GroqAIEngine
from app.config import Settings
from app.market_data import (
    build_macro_summary,
    fetch_market_headlines,
    fetch_ticker_snapshot,
    pick_spotlight_ticker,
    scan_market,
)
from app.media_generator import generate_post_card, image_to_reel_mp4
from app.publishers import (
    BasePublisher,
    BufferPublisher,
    DryRunPublisher,
    InstagrapiPublisher,
    MetaGraphPublisher,
    WebhookPublisher,
    XTwitterPublisher,
)
from app.storage import Storage

logger = logging.getLogger(__name__)

CATEGORY_ROTATION = ["BIST", "KRIPTO", "EMTIA", "FX"]


class BotOrchestrator:
    """Coordinates multi-market scanning, AI storyline progression, media rendering, and publishing."""

    def __init__(self, settings: Settings, storage: Storage):
        self.settings = settings
        self.storage = storage
        self.ai = GroqAIEngine(
            api_key=settings.groq_api_key,
            model=settings.groq_model,
            persona_name=settings.persona_name,
        )
        self.publishers = self._build_publishers()

    def _build_publishers(self) -> List[BasePublisher]:
        if self.settings.dry_run:
            return [DryRunPublisher()]

        pubs: List[BasePublisher] = []
        mode = self.settings.publish_mode.lower()
        use_buffer = self.settings.enable_buffer or mode in ("all", "buffer")
        use_meta = self.settings.enable_meta_graph or mode in ("all", "meta_graph", "both")
        use_x = self.settings.enable_x or mode in ("all", "x")
        use_webhook = self.settings.enable_webhook or mode in ("all", "webhook")
        use_ig_unofficial = self.settings.enable_instagrapi or mode in ("instagrapi", "both")

        if use_buffer and self.settings.buffer_api_key:
            pubs.append(
                BufferPublisher(
                    api_key=self.settings.buffer_api_key,
                    public_base_url=self.settings.public_base_url,
                )
            )
        if use_webhook and self.settings.webhook_url:
            pubs.append(
                WebhookPublisher(
                    webhook_url=self.settings.webhook_url,
                    public_base_url=self.settings.public_base_url,
                    webhook_secret=self.settings.webhook_secret,
                )
            )
        if use_meta and self.settings.meta_page_access_token:
            pubs.append(
                MetaGraphPublisher(
                    access_token=self.settings.meta_page_access_token,
                    page_id=self.settings.meta_page_id,
                    ig_account_id=self.settings.ig_business_account_id,
                    public_base_url=self.settings.public_base_url,
                )
            )
        if use_x and self.settings.x_api_key and self.settings.x_access_token:
            pubs.append(
                XTwitterPublisher(
                    api_key=self.settings.x_api_key,
                    api_secret=self.settings.x_api_secret,
                    access_token=self.settings.x_access_token,
                    access_token_secret=self.settings.x_access_token_secret,
                    bearer_token=self.settings.x_bearer_token,
                    max_daily_replies=self.settings.max_daily_comments,
                )
            )
        if use_ig_unofficial and self.settings.ig_username and self.settings.ig_password:
            pubs.append(
                InstagrapiPublisher(
                    username=self.settings.ig_username,
                    password=self.settings.ig_password,
                    session_path=self.settings.data_dir / "ig_session.json",
                    max_daily_follows=self.settings.max_daily_follows,
                    max_daily_comments=self.settings.max_daily_comments,
                )
            )
        return pubs or [DryRunPublisher()]

    def cleanup_old_media(self) -> int:
        cutoff = time.time() - (self.settings.media_retention_hours * 3600)
        removed = 0
        for p in self.settings.output_dir.glob("*"):
            try:
                if p.is_file() and p.stat().st_mtime < cutoff:
                    p.unlink()
                    removed += 1
            except Exception as exc:
                logger.warning("Cleanup failed for %s: %s", p, exc)
        return removed

    def _next_preferred_category(self) -> str:
        last_cat = self.storage.get_memory("last_arc_category", "")
        if last_cat in CATEGORY_ROTATION:
            idx = (CATEGORY_ROTATION.index(last_cat) + 1) % len(CATEGORY_ROTATION)
            next_cat = CATEGORY_ROTATION[idx]
        else:
            next_cat = CATEGORY_ROTATION[0]
        self.storage.set_memory("last_arc_category", next_cat)
        return next_cat

    def run_storyline_step(self, as_reel: bool = False) -> Dict:
        """Advance an active 4-step storyline arc or start a new one across IG, FB, and X."""
        self.cleanup_old_media()
        headlines = fetch_market_headlines()
        snapshots = scan_market(self.settings.watchlist_tickers)
        macro_summary = build_macro_summary(snapshots)
        active_arc = self.storage.get_active_arc()

        if active_arc is None:
            preferred_cat = self._next_preferred_category()
            recent_tickers = [a["ticker"] for a in self.storage.get_recent_arcs(limit=3)]
            spotlight = pick_spotlight_ticker(
                snapshots,
                preferred_category=preferred_cat,
                exclude_tickers=recent_tickers,
            )
            if not spotlight:
                return {"status": "skipped", "reason": "No market data available"}

            stage = "setup"
            arc_id = self.storage.create_arc(
                ticker=spotlight.ticker,
                title=f"{spotlight.display_name} ({spotlight.category}) Takip Serisi",
                stage=stage,
                max_steps=4,
                entry_price=None,
                initial_note=f"Başlangıç taraması: {spotlight.price:.2f} ({spotlight.change_1d_pct:+.2f}%)",
            )
            arc_context = []
            entry_price = None
        else:
            arc_id = active_arc["id"]
            spotlight = snapshots.get(active_arc["ticker"]) or fetch_ticker_snapshot(active_arc["ticker"])
            if not spotlight:
                return {"status": "skipped", "reason": f"Could not refresh {active_arc['ticker']}"}

            step_idx = min(int(active_arc["step_count"]), len(ARC_STAGES) - 1)
            stage = ARC_STAGES[step_idx]
            entry_price = active_arc["entry_price"]
            arc_context = active_arc["context"]

            new_entry = spotlight.price if stage == "entry" and not entry_price else None
            exit_price = spotlight.price if stage == "exit" else None
            pnl_pct = (
                round(((spotlight.price - entry_price) / entry_price) * 100.0, 2)
                if entry_price and stage in ("update", "exit")
                else None
            )
            self.storage.advance_arc(
                arc_id=arc_id,
                next_stage=stage,
                note=f"{stage}: fiyat {spotlight.price:.2f}, pnl={pnl_pct}",
                entry_price=new_entry,
                exit_price=exit_price,
                pnl_pct=pnl_pct,
                complete=(stage == "exit"),
            )
            if new_entry:
                entry_price = new_entry

        post = self.ai.generate_arc_post(
            snapshot=spotlight,
            stage=stage,
            arc_context=arc_context,
            entry_price=entry_price,
            headlines=headlines,
            macro_summary=macro_summary,
        )

        feed_img = generate_post_card(
            snapshot=spotlight,
            headline=post.headline,
            subtext=post.subtext,
            badge=post.badge,
            output_dir=self.settings.output_dir,
            format_type="feed",
        )
        story_img = generate_post_card(
            snapshot=spotlight,
            headline=post.headline,
            subtext=post.subtext,
            badge=post.badge,
            output_dir=self.settings.output_dir,
            format_type="story",
        )

        results = []
        for pub in self.publishers:
            if isinstance(pub, BufferPublisher):
                mp4 = image_to_reel_mp4(story_img) if as_reel else None
                media = mp4 if mp4 else feed_img
                ptype = "reel" if mp4 else "feed"
                res_list = pub.publish_to_all(
                    media_path=media,
                    caption=post.caption,
                    x_text=post.x_text,
                    post_type=ptype,
                )
                for r in res_list:
                    self.storage.log_post(
                        ptype, r.platform, post.caption, "ok" if r.success else "error",
                        arc_id=arc_id, ticker=spotlight.ticker, media_path=str(media), remote_id=r.remote_id
                    )
                    results.append(r.__dict__)
                if not as_reel:
                    story_res = pub.publish_to_all(story_img, "", post_type="story")
                    for r in story_res:
                        self.storage.log_post(
                            "story", r.platform, post.headline, "ok" if r.success else "error",
                            arc_id=arc_id, ticker=spotlight.ticker, media_path=str(story_img), remote_id=r.remote_id
                        )
                continue

            if isinstance(pub, WebhookPublisher):
                mp4 = image_to_reel_mp4(story_img) if as_reel else None
                media = mp4 if mp4 else feed_img
                ptype = "reel" if mp4 else "feed"
                res = pub.publish_rich(
                    post_type=ptype,
                    media_path=media,
                    caption=post.caption,
                    x_text=post.x_text,
                    ticker=spotlight.ticker,
                    category=spotlight.category,
                    stage=stage,
                    headline=post.headline,
                    subtext=post.subtext,
                )
                self.storage.log_post(
                    ptype, res.platform, post.caption, "ok" if res.success else "error",
                    arc_id=arc_id, ticker=spotlight.ticker, media_path=str(media), remote_id=res.remote_id
                )
                results.append(res.__dict__)
                continue

            text_for_pub = (post.x_text or post.caption) if isinstance(pub, XTwitterPublisher) else post.caption
            if as_reel:
                mp4 = image_to_reel_mp4(story_img)
                if mp4:
                    res = pub.publish_reel(mp4, text_for_pub)
                    self.storage.log_post(
                        "reel", res.platform, text_for_pub, "ok" if res.success else "error",
                        arc_id=arc_id, ticker=spotlight.ticker, media_path=str(mp4), remote_id=res.remote_id
                    )
                    results.append(res.__dict__)
                    continue

            res = pub.publish_feed_photo(feed_img, text_for_pub)
            self.storage.log_post(
                "feed", res.platform, text_for_pub, "ok" if res.success else "error",
                arc_id=arc_id, ticker=spotlight.ticker, media_path=str(feed_img), remote_id=res.remote_id
            )
            results.append(res.__dict__)

            if not isinstance(pub, XTwitterPublisher):
                story_res = pub.publish_story(story_img)
                self.storage.log_post(
                    "story", story_res.platform, post.headline, "ok" if story_res.success else "error",
                    arc_id=arc_id, ticker=spotlight.ticker, media_path=str(story_img), remote_id=story_res.remote_id
                )

        return {
            "status": "ok",
            "arc_id": arc_id,
            "category": spotlight.category,
            "stage": stage,
            "ticker": spotlight.ticker,
            "results": results,
        }

    def run_daily_chat_poll(self) -> Dict:
        """Publish a cross-market community chat or interactive poll across IG, FB, and X."""
        headlines = fetch_market_headlines()
        snapshots = scan_market(self.settings.watchlist_tickers)
        macro_summary = build_macro_summary(snapshots)
        bist = snapshots.get("XU100.IS") or fetch_ticker_snapshot("XU100.IS")
        post = self.ai.generate_daily_chat_or_poll(headlines=headlines, market_summary=macro_summary)

        card = generate_post_card(
            snapshot=bist,
            headline=post.headline,
            subtext=post.subtext,
            badge=post.badge,
            output_dir=self.settings.output_dir,
            format_type="story",
        )
        results = []
        for pub in self.publishers:
            if isinstance(pub, BufferPublisher):
                res_list = pub.publish_to_all(
                    media_path=card,
                    caption=post.caption,
                    x_text=post.x_text,
                    post_type="story",
                )
                for r in res_list:
                    self.storage.log_post(
                        "poll_story", r.platform, post.caption, "ok" if r.success else "error",
                        media_path=str(card), remote_id=r.remote_id
                    )
                    results.append(r.__dict__)
                continue

            if isinstance(pub, WebhookPublisher):
                res = pub.publish_rich(
                    post_type="poll",
                    media_path=card,
                    caption=post.caption,
                    x_text=post.x_text,
                    ticker="XU100.IS",
                    category="MAKRO",
                    stage="chat_poll",
                    headline=post.headline,
                    subtext=post.subtext,
                    poll_question=post.poll_question,
                    poll_options=post.poll_options,
                )
            elif isinstance(pub, XTwitterPublisher):
                res = pub.publish_story(card, post.x_text or post.caption, poll_options=post.poll_options)
            else:
                res = pub.publish_story(card, post.caption)
            self.storage.log_post(
                "poll_story", res.platform, post.caption, "ok" if res.success else "error",
                media_path=str(card), remote_id=res.remote_id
            )
            results.append(res.__dict__)
        return {"status": "ok", "type": "chat_poll", "macro_summary": macro_summary, "results": results}

    def run_engagement(self) -> Dict:
        """Run safe, rate-limited comment/mention replies across configured platforms."""
        if not self.settings.enable_auto_engagement:
            return {"status": "disabled", "reason": "ENABLE_AUTO_ENGAGEMENT is false"}
        summary = []
        for pub in self.publishers:
            summary.append(pub.run_engagement_cycle(self.ai, self.storage))
        return {"status": "ok", "engagement": summary}
