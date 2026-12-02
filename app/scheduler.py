import logging
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app.orchestrator import BotOrchestrator

logger = logging.getLogger(__name__)


def create_scheduler(orchestrator: BotOrchestrator, timezone_name: str = "Europe/Istanbul") -> BackgroundScheduler:
    """Create 24/7 APScheduler with BIST-aligned posting & engagement jobs."""
    tz = ZoneInfo(timezone_name)
    scheduler = BackgroundScheduler(timezone=tz)

    # 10:15 - Morning market setup / entry post + story (Mon-Fri)
    scheduler.add_job(
        orchestrator.run_storyline_step,
        CronTrigger(day_of_week="mon-fri", hour=10, minute=15, timezone=tz),
        id="morning_storyline",
        kwargs={"as_reel": False},
        replace_existing=True,
    )

    # 14:30 - Midday casual chat or interactive poll story (Daily)
    scheduler.add_job(
        orchestrator.run_daily_chat_poll,
        CronTrigger(hour=14, minute=30, timezone=tz),
        id="midday_poll",
        replace_existing=True,
    )

    # 18:20 - Market close update / exit Reel + story (Mon-Fri)
    scheduler.add_job(
        orchestrator.run_storyline_step,
        CronTrigger(day_of_week="mon-fri", hour=18, minute=20, timezone=tz),
        id="evening_reel",
        kwargs={"as_reel": True},
        replace_existing=True,
    )

    # Weekend summary / next-week watchlist (Sat & Sun 13:00)
    scheduler.add_job(
        orchestrator.run_storyline_step,
        CronTrigger(day_of_week="sat,sun", hour=13, minute=0, timezone=tz),
        id="weekend_watchlist",
        kwargs={"as_reel": False},
        replace_existing=True,
    )

    # Every 3 hours: safe engagement / comment replies (if enabled)
    scheduler.add_job(
        orchestrator.run_engagement,
        CronTrigger(hour="*/3", minute=5, timezone=tz),
        id="engagement_cycle",
        replace_existing=True,
    )

    logger.info("Scheduler configured in timezone %s", timezone_name)
    return scheduler
