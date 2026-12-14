import html
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from typing import List

from fastapi import FastAPI, Header, HTTPException, Response
from fastapi.responses import FileResponse, HTMLResponse

from app.config import settings
from app.orchestrator import BotOrchestrator
from app.publishers.buffer_api import BufferPublisher
from app.publishers.meta_graph import MetaGraphPublisher
from app.publishers.webhook import WebhookPublisher
from app.publishers.x_twitter import XTwitterPublisher, _fit_tweet_length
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


app = FastAPI(title="BorsaGenç AI Social Manager", version="1.4.0", lifespan=lifespan)


def _check_admin(x_admin_token: str | None) -> None:
    if settings.admin_token and x_admin_token != settings.admin_token:
        raise HTTPException(status_code=401, detail="Invalid X-Admin-Token")


def _build_rss(posts: List[dict], title_suffix: str, trim_for_x: bool = False) -> Response:
    base = settings.public_base_url.rstrip("/")
    items_xml = []
    for p in posts:
        pid = p["id"]
        raw_caption = p["caption"] or ""
        caption_text = _fit_tweet_length(raw_caption, 275) if trim_for_x else raw_caption
        caption = html.escape(caption_text)
        title = html.escape((p["ticker"] or "Piyasa") + " - " + (p["post_type"] or "post"))
        dt = datetime.fromisoformat(p["created_at"]) if p.get("created_at") else datetime.now(timezone.utc)
        pub_date = format_datetime(dt)
        enclosure = ""
        if p.get("media_path"):
            fname = Path(p["media_path"]).name
            media_url = f"{base}/media/{fname}"
            mime = "video/mp4" if fname.endswith(".mp4") else "image/png"
            enclosure = f'<enclosure url="{html.escape(media_url)}" type="{mime}" length="0"/>'
        guid_tag = f"borsagenci-x-{pid}" if trim_for_x else f"borsagenci-{pid}"
        items_xml.append(
            f"<item><title>{title}</title><description>{caption}</description>"
            f'<guid isPermaLink="false">{guid_tag}</guid><pubDate>{pub_date}</pubDate>{enclosure}</item>'
        )

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0"><channel>'
        f"<title>{html.escape(settings.persona_name + title_suffix)}</title>"
        f"<link>{html.escape(base)}</link>"
        "<description>BIST, FX, Emtia ve Kripto Otomatik Paylaşımları</description>"
        + "".join(items_xml)
        + "</channel></rss>"
    )
    return Response(content=xml, media_type="application/rss+xml")


def _publishable_posts(limit: int = 15) -> List[dict]:
    # Exclude duplicate 'story' mirror rows so RSS bridges publish each post once cleanly
    return [
        p for p in storage.get_recent_posts(limit=limit * 3)
        if p.get("post_type") in ("feed", "reel", "poll_story")
    ][:limit]


@app.get("/")
def root():
    return {
        "service": "BorsaGenç AI Social Manager",
        "persona": settings.persona_name,
        "dry_run": settings.dry_run,
        "publish_mode": settings.publish_mode,
        "platforms": ["Instagram", "Facebook", "X (Twitter)"],
        "markets": ["BIST", "FX", "EMTIA", "KRIPTO"],
        "feeds": {
            "ig_fb": f"{settings.public_base_url.rstrip('/')}/rss.xml",
            "x_twitter": f"{settings.public_base_url.rstrip('/')}/rss/x.xml",
            "dashboard": f"{settings.public_base_url.rstrip('/')}/dashboard",
        },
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
    """Verify all configured social media connections (Buffer API, Webhook, Meta Graph, X/Twitter)."""
    if settings.dry_run:
        return {"dry_run": True, "note": "Set DRY_RUN=false to activate live publishers"}
    report = {}
    for pub in orchestrator.publishers:
        if isinstance(pub, BufferPublisher):
            report["buffer"] = pub.verify_connection()
        elif isinstance(pub, WebhookPublisher):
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
    """Deduplicated RSS 2.0 feed (feed, reel, poll_story) for IG/FB bridges."""
    return _build_rss(_publishable_posts(15), "", trim_for_x=False)


@app.get("/rss/x.xml")
def rss_feed_x():
    """Deduplicated RSS 2.0 feed trimmed to <=275 chars for X/Twitter bridges."""
    return _build_rss(_publishable_posts(15), " (X)", trim_for_x=True)


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard():
    """Live web dashboard showing generated posts, active storyline, and RSS bridge URLs."""
    base = settings.public_base_url.rstrip("/")
    arc = storage.get_active_arc()
    posts = _publishable_posts(12)
    cards_html = []
    for p in posts:
        media_tag = ""
        if p.get("media_path"):
            fname = Path(p["media_path"]).name
            if fname.endswith(".mp4"):
                media_tag = f'<video src="/media/{html.escape(fname)}" controls style="max-width:100%;border-radius:8px;margin-top:8px;"></video>'
            else:
                media_tag = f'<img src="/media/{html.escape(fname)}" style="max-width:100%;border-radius:8px;margin-top:8px;"/>'
        cards_html.append(
            f'<div style="background:#111827;border:1px solid #1f2937;border-radius:12px;padding:16px;margin-bottom:16px;">'
            f'<div style="color:#22c55e;font-weight:bold;font-size:13px;">{html.escape(p.get("ticker") or "MAKRO")} • {html.escape(p.get("post_type") or "")} • {html.escape(p.get("created_at") or "")}</div>'
            f'<p style="color:#e5e7eb;white-space:pre-wrap;line-height:1.5;">{html.escape(p.get("caption") or "")}</p>'
            f'{media_tag}</div>'
        )
    arc_info = (
        f'{html.escape(arc["title"])} — aşama: <b>{html.escape(arc["stage"])}</b> (giriş: {arc.get("entry_price")})'
        if arc else "Yeni seri bekleniyor"
    )
    page = f"""<!doctype html><html lang="tr"><head><meta charset="utf-8"><title>BorsaGenç Panel</title></head>
    <body style="background:#030712;color:#f3f4f6;font-family:system-ui,sans-serif;max-width:760px;margin:0 auto;padding:24px;">
      <h1 style="margin:0 0 8px;">BorsaGenç 7/24 Otomasyon Paneli</h1>
      <p style="color:#9ca3af;margin:0 0 20px;">Aktif Seri: {arc_info}</p>
      <div style="background:#0f172a;border:1px solid #334155;border-radius:10px;padding:14px;margin-bottom:24px;font-size:14px;">
        <div><b>IG/FB RSS:</b> <code>{html.escape(base)}/rss.xml</code></div>
        <div style="margin-top:6px;"><b>X (Twitter) RSS:</b> <code>{html.escape(base)}/rss/x.xml</code></div>
      </div>
      {''.join(cards_html) or '<p>Henüz gönderi yok.</p>'}
    </body></html>"""
    return HTMLResponse(content=page)


@app.get("/media/{filename}")
def serve_media(filename: str):
    safe_name = Path(filename).name
    file_path = settings.output_dir / safe_name
    if not file_path.exists():
        legacy_path = Path("output") / safe_name
        if legacy_path.exists():
            file_path = legacy_path
        else:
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
