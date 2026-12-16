from pathlib import Path
from unittest.mock import MagicMock, patch
import pandas as pd
from fastapi.testclient import TestClient

from app.ai_engine import GroqAIEngine
from app.config import Settings
from app.main import app
from app.market_data import TickerSnapshot, build_macro_summary, pick_spotlight_ticker
from app.media_generator import generate_post_card
from app.orchestrator import BotOrchestrator
from app.publishers.buffer_api import BufferPublisher
from app.publishers.webhook import WebhookPublisher
from app.publishers.x_twitter import _fit_tweet_length
from app.storage import Storage


def _dummy_snapshot(ticker: str = "THYAO.IS", name: str = "THYAO", cat: str = "BIST", price: float = 310.5) -> TickerSnapshot:
    dates = pd.date_range("2026-01-01", periods=30, freq="D")
    closes = [300.0 + i * 0.35 for i in range(30)]
    df = pd.DataFrame({"Close": closes, "Volume": [1_000_000] * 30}, index=dates)
    return TickerSnapshot(
        ticker=ticker,
        display_name=name,
        category=cat,
        price=price,
        change_1d_pct=2.15,
        change_5d_pct=4.80,
        rsi_14=61.2,
        sma_20=305.0,
        sma_50=298.0,
        support_20d=299.0,
        resistance_20d=314.0,
        volume_ratio=1.65,
        signal="BULLISH",
        history=df,
    )


def test_storage_story_arc_lifecycle(tmp_path: Path):
    db = Storage(tmp_path / "test.db")
    assert db.get_active_arc() is None

    arc_id = db.create_arc("THYAO.IS", "THYAO Takip", "setup", max_steps=4, initial_note="Setup")
    arc = db.get_active_arc()
    assert arc is not None
    assert arc["stage"] == "setup"

    db.advance_arc(arc_id, "entry", "Alım simülasyonu", entry_price=300.0)
    db.advance_arc(arc_id, "update", "Devam", pnl_pct=3.5)
    db.advance_arc(arc_id, "exit", "Kapanış", exit_price=315.0, pnl_pct=5.0, complete=True)

    assert db.get_active_arc() is None
    recent = db.get_recent_arcs(limit=1)
    assert recent[0]["status"] == "completed"
    assert recent[0]["pnl_pct"] == 5.0


def test_category_rotation_and_macro_summary():
    snaps = {
        "THYAO.IS": _dummy_snapshot("THYAO.IS", "THYAO", "BIST", 310.5),
        "BTC-USD": _dummy_snapshot("BTC-USD", "BTC", "KRIPTO", 95000.0),
        "GC=F": _dummy_snapshot("GC=F", "ONS ALTIN", "EMTIA", 2650.0),
        "USDTRY=X": _dummy_snapshot("USDTRY=X", "USD/TRY", "FX", 35.1),
    }
    picked_crypto = pick_spotlight_ticker(snaps, preferred_category="KRIPTO")
    assert picked_crypto is not None and picked_crypto.category == "KRIPTO"

    summary = build_macro_summary(snaps)
    assert "BTC" in summary and "ONS ALTIN" in summary and "USD/TRY" in summary


def test_media_and_ai_fallback(tmp_path: Path):
    snap = _dummy_snapshot()
    ai = GroqAIEngine(api_key="", persona_name="Tahtacı Masası (@Borsagenci)")
    post = ai.generate_arc_post(
        snap,
        stage="setup",
        arc_context=[],
        entry_price=None,
        headlines=["BIST pozitif"],
        macro_summary="BIST100: 10000 (+1.1%)",
    )
    assert "THYAO" in post.headline
    assert "silkeleme" in post.caption.lower() or "kademe" in post.caption.lower() or "stop" in post.caption.lower()

    feed_path = generate_post_card(
        snapshot=snap,
        headline=post.headline,
        subtext=post.subtext,
        badge=post.badge,
        output_dir=tmp_path,
        format_type="feed",
    )
    assert feed_path.exists()
    assert feed_path.stat().st_size > 10_000


def test_orchestrator_daily_poll_dry_run(tmp_path: Path):
    cfg = Settings(
        dry_run=True,
        data_dir=tmp_path / "data",
        output_dir=tmp_path / "output",
    )
    storage = Storage(cfg.db_path)
    orch = BotOrchestrator(cfg, storage)
    res = orch.run_daily_chat_poll()
    assert res["status"] == "ok"
    assert len(storage.get_recent_posts()) == 1


def test_x_tweet_formatting_and_engagement_dedup(tmp_path: Path):
    long_text = " ".join(["THYAO yükseliş trendinde"] * 20)
    fitted = _fit_tweet_length(long_text, limit=275)
    assert len(fitted) <= 275

    db = Storage(tmp_path / "eng.db")
    assert not db.has_engaged("x_reply", "12345")
    db.log_engagement("x_reply", target_user="ali", target_media_id="12345")
    assert db.has_engaged("x_reply", "12345")


def test_webhook_publisher_and_rss_endpoint(tmp_path: Path):
    img = tmp_path / "sample.png"
    img.write_bytes(b"PNGDATA")

    mock_resp = MagicMock(status_code=200, text="Accepted")
    with patch("app.publishers.webhook.httpx.Client") as mock_client_cls:
        mock_client = mock_client_cls.return_value.__enter__.return_value
        mock_client.post.return_value = mock_resp

        pub = WebhookPublisher(
            webhook_url="https://hook.eu2.make.com/test123",
            public_base_url="https://borsagenci.onrender.com",
            webhook_secret="sec",
        )
        res = pub.publish_rich(
            post_type="feed",
            media_path=img,
            caption="Test IG caption",
            x_text="Test X tweet",
            ticker="THYAO.IS",
            category="BIST",
        )
        assert res.success is True
        sent_json = mock_client.post.call_args.kwargs["json"]
        assert sent_json["media_url"] == "https://borsagenci.onrender.com/media/sample.png"
        assert sent_json["x_text"] == "Test X tweet"

    client = TestClient(app)
    r = client.get("/rss.xml")
    assert r.status_code == 200
    assert "<rss version=\"2.0\">" in r.text
    rx = client.get("/rss/x.xml")
    assert rx.status_code == 200
    assert "(X)" in rx.text
    dash = client.get("/dashboard")
    assert dash.status_code == 200
    assert "BorsaGenç" in dash.text


def test_buffer_publisher_channels_and_create_post(tmp_path: Path):
    img = tmp_path / "chart.png"
    img.write_bytes(b"PNG")
    pub = BufferPublisher(api_key="buf_test", public_base_url="https://borsagenci.onrender.com")

    gql_responses = [
        MagicMock(status_code=200, json=lambda: {"data": {"account": {"id": "acc1", "organizations": [{"id": "org1", "name": "Org"}]}}}),
        MagicMock(status_code=200, json=lambda: {"data": {"channels": [
            {"id": "ch_x", "name": "Borsagenci", "service": "twitter", "type": "profile", "isDisconnected": False},
            {"id": "ch_ig", "name": "borsasayim", "service": "instagram", "type": "business", "isDisconnected": False},
        ]}}),
        MagicMock(status_code=200, json=lambda: {"data": {"createPost": {"post": {"id": "p_x", "status": "sent", "channelService": "twitter"}}}}),
        MagicMock(status_code=200, json=lambda: {"data": {"createPost": {"post": {"id": "p_ig", "status": "sent", "channelService": "instagram"}}}}),
    ]
    with patch("app.publishers.buffer_api.httpx.Client") as mock_cls:
        mock_client = mock_cls.return_value.__enter__.return_value
        mock_client.post.side_effect = gql_responses
        res = pub.publish_to_all(img, caption="Uzun IG açıklaması", x_text="Kısa X tweeti", post_type="feed")
        assert len(res) == 2
        assert all(r.success for r in res)
        assert res[0].remote_id == "p_x"
        assert res[1].remote_id == "p_ig"
