import html
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.responses import FileResponse

from app.config import settings
from app.orchestrator import BotOrchestrator
from app.publishers.meta_graph import MetaGraphPublisher
from app.publishers.webhook import WebhookPublisher
from app.publishers.x_twitter import XTwitterPublisher
from app.scheduler import create_scheduler
from app.storage import Storage

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

storage = Storage(settings.db_path)
orchestrator = BotOrchestrator(settings=settings, storage=storage)
scheduler = create_scheduler(orchestrator, timezone_name=settings.timezone)


@asynccontextmanager
async def lifespan(_: FastAPI):
    scheduler.start()
    yield
    scheduler.shutdown(wait=False)


app = FastAPI(title="BorsaGenç AI Social Manager", version="1.3.0", lifespan=lifespan)


def _check_admin(x_admin_token: str | None) -> None:
    if settings.admin_token and x_admin_token != settings.admin_token:
        raise HTTPException(status_code=401, detail="Invalid X-Admin-Token")


@app.get("/")
def root():
    return {
        "service": "BorsaGenç AI Social Manager",
        "persona": settings.persona_name,
        "dry_run": settings.dry_run,
        "publish_mode": settings.publish_mode,
        "platforms": ["Instagram", "Facebook", "X (Twitter)"],
        "markets": ["BIST", "FX", "EMTIA", "KRIPTO"],
    }


@app.get("/health")
def health():
    return {"status": "ok", "scheduler_running": scheduler.running}


@app.get("/health/meta")
def health_meta():
    """Verify Meta Graph API connection for Instagram Business and Facebook Page."""
    for pub in orchestrator.publishers:
        if isinstance(pub, MetaGraphPublisher):
            return pub.verify_connection()
    return {"ok": False, "reason": "DRY_RUN=true or MetaGraphPublisher not active"}


@app.get("/health/social")
def health_social():
    """Verify all configured social media connections (Webhook, Meta Graph, X/Twitter)."""
    if settings.dry_run:
        return {"dry_run": True, "note": "Set DRY_RUN=false to activate live publishers"}
    report = {}
    for pub in orchestrator.publishers:
        if isinstance(pub, WebhookPublisher):
            report["webhook"] = {"ok": bool(pub.webhook_url), "configured": True}
        elif isinstance(pub, MetaGraphPublisher):
            report["meta"] = pub.verify_connection()
        elif isinstance(pub, XTwitterPublisher):
            report["x_twitter"] = pub.verify_connection()
    return report


@app.get("/status")
def status():
    return {
        "active_arc": storage.get_active_arc(),
        "recent_arcs": storage.get_recent_arcs(limit=5),
        "recent_posts": storage.get_recent_posts(limit=10),
        "jobs": [
            {"id": j.id, "next_run": str(j.next_run_time)}
            for j in scheduler.get_jobs()
        ],
    }


@app.get("/rss.xml")
def rss_feed():
    """RSS 2.0 feed of recent generated posts & media URLs for Zapier/Make/Buffer bridges."""
    base = settings.public_base_url.rstrip("/")
    posts = storage.get_recent_posts(limit=15)
    items_xml = []
    for p in posts:
        pid = p["id"]
        caption = html.escape(p["caption"] or "")
        title = html.escape((p["ticker"] or "Piyasa") + " - " + (p["post_type"] or "post"))
        dt = datetime.fromisoformat(p["created_at"]) if p.get("created_at") else datetime.now(timezone.utc)
        pub_date = format_datetime(dt)
        enclosure = ""
        if p.get("media_path"):
            fname = Path(p["media_path"]).name
            media_url = f"{base}/media/{fname}"
            mime = "video/mp4" if fname.endswith(".mp4") else "image/png"
            enclosure = f'<enclosure url="{html.escape(media_url)}" type="{mime}" length="0"/>'
        items_xml.append(
            f"<item><title>{title}</title><description>{caption}</description>"
            f"<guid isPermaLink=\"false\">borsagenci-{pid}</guid><pubDate>{pub_date}</pubDate>{enclosure}</item>"
        )

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0"><channel>'
        f"<title>{html.escape(settings.persona_name)}</title>"
        f"<link>{html.escape(base)}</link>"
        "<description>BIST, FX, Emtia ve Kripto Otomatik Paylaşımları</description>"
        + "".join(items_xml)
        + "</channel></rss>"
    )
    return Response(content=xml, media_type="application/rss+xml")


@app.get("/media/{filename}")
def serve_media(filename: str):
    safe_name = Path(filename).name
    file_path = settings.output_dir / safe_name
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Media not found")
    return FileResponse(file_path)


@app.post("/trigger/{job_name}")
def trigger_job(job_name: str, x_admin_token: str | None = Header(default=None)):
    _check_admin(x_admin_token)
    if job_name == "storyline":
        return orchestrator.run_storyline_step(as_reel=False)
    if job_name == "reel":
        return orchestrator.run_storyline_step(as_reel=True)
    if job_name == "poll":
        return orchestrator.run_daily_chat_poll()
    if job_name == "engagement":
        return orchestrator.run_engagement()
    raise HTTPException(status_code=404, detail="Unknown job_name (use storyline, reel, poll, engagement)")
