import logging
from typing import Callable
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.orchestrator import BotOrchestrator

logger = logging.getLogger(__name__)


def _safe_job(name: str, fn: Callable, *args, **kwargs):
    """Wrap scheduled jobs so transient errors are logged and never break future runs."""
    try:
        res = fn(*args, **kwargs)
        logger.info("Scheduled job '%s' completed: %s", name, res)
    except Exception as exc:
        logger.exception("Scheduled job '%s' failed safely: %s", name, exc)


def create_scheduler(orchestrator: BotOrchestrator, timezone_name: str = "Europe/Istanbul") -> BackgroundScheduler:
    """Create resilient 24/7 APScheduler covering BIST, FX, Emtia, and 7/24 Crypto."""
    tz = ZoneInfo(timezone_name)
    scheduler = BackgroundScheduler(
        timezone=tz,
        job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 600},
    )

    # 10:15 - Morning market setup / entry post + story (Daily - covers BIST + Crypto/FX/Emtia)
    scheduler.add_job(
        _safe_job,
        CronTrigger(hour=10, minute=15, timezone=tz),
        id="morning_storyline",
        args=["morning_storyline", orchestrator.run_storyline_step],
        kwargs={"as_reel": False},
        replace_existing=True,
    )

    # 14:30 - Midday cross-market community chat / poll story (Daily)
    scheduler.add_job(
        _safe_job,
        CronTrigger(hour=14, minute=30, timezone=tz),
        id="midday_poll",
        args=["midday_poll", orchestrator.run_daily_chat_poll],
        replace_existing=True,
    )

    # 18:20 - Evening update / exit Reel + FB video (Daily)
    scheduler.add_job(
        _safe_job,
        CronTrigger(hour=18, minute=20, timezone=tz),
        id="evening_reel",
        args=["evening_reel", orchestrator.run_storyline_step],
        kwargs={"as_reel": True},
        replace_existing=True,
    )

    # 21:30 - Night crypto / global FX & Gold check-in (Daily)
    scheduler.add_job(
        _safe_job,
        CronTrigger(hour=21, minute=30, timezone=tz),
        id="night_global_storyline",
        args=["night_global_storyline", orchestrator.run_storyline_step],
        kwargs={"as_reel": False},
        replace_existing=True,
    )

    # Every 3 hours: comment replies / engagement (if enabled)
    scheduler.add_job(
        _safe_job,
        CronTrigger(hour="*/3", minute=5, timezone=tz),
        id="engagement_cycle",
        args=["engagement_cycle", orchestrator.run_engagement],
        replace_existing=True,
    )

    logger.info("Scheduler configured in timezone %s", timezone_name)
    return scheduler
