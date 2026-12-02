import logging
from dataclasses import dataclass
from typing import Dict, List, Optional

import feedparser
import numpy as np
import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)

RSS_FEEDS = [
    "https://news.google.com/rss/search?q=BIST+100+OR+Borsa+Istanbul&hl=tr&gl=TR&ceid=TR:tr",
    "https://news.google.com/rss/search?q=THYAO+OR+ASELS+OR+hisse&hl=tr&gl=TR&ceid=TR:tr",
]


@dataclass
class TickerSnapshot:
    ticker: str
    display_name: str
    price: float
    change_1d_pct: float
    change_5d_pct: float
    rsi_14: float
    sma_20: float
    sma_50: float
    volume_ratio: float
    signal: str  # BULLISH | BEARISH | NEUTRAL
    history: pd.DataFrame


def _compute_rsi(series: pd.Series, period: int = 14) -> float:
    if len(series) < period + 1:
        return 50.0
    delta = series.diff()
    gain = delta.clip(lower=0).rolling(window=period).mean()
    loss = (-delta.clip(upper=0)).rolling(window=period).mean()
    last_loss = float(loss.iloc[-1])
    if last_loss == 0:
        return 100.0
    rs = float(gain.iloc[-1]) / last_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def _clean_name(ticker: str) -> str:
    return ticker.replace(".IS", "").replace("=X", "").replace("-USD", "")


def fetch_ticker_snapshot(ticker: str, period: str = "3mo") -> Optional[TickerSnapshot]:
    """Fetch OHLCV data and compute technical indicators for a single ticker."""
    try:
        df = yf.download(ticker, period=period, interval="1d", progress=False, auto_adjust=True)
        if df is None or df.empty or len(df) < 15:
            return None

        # Flatten MultiIndex columns if yfinance returns them
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)

        close = df["Close"].dropna()
        volume = df["Volume"].dropna() if "Volume" in df.columns else pd.Series([1.0] * len(close))

        price = float(close.iloc[-1])
        prev_1d = float(close.iloc[-2]) if len(close) >= 2 else price
        prev_5d = float(close.iloc[-6]) if len(close) >= 6 else float(close.iloc[0])

        change_1d = ((price - prev_1d) / prev_1d) * 100.0 if prev_1d else 0.0
        change_5d = ((price - prev_5d) / prev_5d) * 100.0 if prev_5d else 0.0

        sma_20 = float(close.rolling(20).mean().iloc[-1]) if len(close) >= 20 else float(close.mean())
        sma_50 = float(close.rolling(50).mean().iloc[-1]) if len(close) >= 50 else float(close.mean())
        rsi_14 = _compute_rsi(close, 14)

        avg_vol = float(volume.tail(20).mean()) if len(volume) >= 20 else float(volume.mean())
        last_vol = float(volume.iloc[-1]) if len(volume) else 1.0
        vol_ratio = round(last_vol / avg_vol, 2) if avg_vol > 0 else 1.0

        if price > sma_20 and rsi_14 < 70 and change_1d > 0.3:
            signal = "BULLISH"
        elif price < sma_20 and rsi_14 > 30 and change_1d < -0.3:
            signal = "BEARISH"
        else:
            signal = "NEUTRAL"

        return TickerSnapshot(
            ticker=ticker,
            display_name=_clean_name(ticker),
            price=round(price, 2),
            change_1d_pct=round(change_1d, 2),
            change_5d_pct=round(change_5d, 2),
            rsi_14=rsi_14,
            sma_20=round(sma_20, 2),
            sma_50=round(sma_50, 2),
            volume_ratio=vol_ratio,
            signal=signal,
            history=df.tail(45).copy(),
        )
    except Exception as exc:
        logger.warning("Failed fetching %s: %s", ticker, exc)
        return None


def scan_market(tickers: List[str]) -> Dict[str, TickerSnapshot]:
    """Scan all configured tickers and return snapshots keyed by ticker."""
    results: Dict[str, TickerSnapshot] = {}
    for ticker in tickers:
        snap = fetch_ticker_snapshot(ticker)
        if snap:
            results[ticker] = snap
    return results


def pick_spotlight_ticker(snapshots: Dict[str, TickerSnapshot]) -> Optional[TickerSnapshot]:
    """Pick the most interesting stock for a new storyline (preferring BIST equities with strong momentum)."""
    if not snapshots:
        return None
    bist_candidates = [s for t, s in snapshots.items() if t.endswith(".IS") and not t.startswith("XU100")]
    pool = bist_candidates if bist_candidates else list(snapshots.values())

    # Score by absolute 1d change + volume spike + bullish bias
    def _score(s: TickerSnapshot) -> float:
        bull_bonus = 1.5 if s.signal == "BULLISH" else 0.0
        return abs(s.change_1d_pct) + (s.volume_ratio * 0.8) + bull_bonus

    return max(pool, key=_score)


def fetch_market_headlines(limit: int = 6) -> List[str]:
    """Fetch recent Turkish finance/BIST headlines via Google News RSS."""
    headlines: List[str] = []
    for url in RSS_FEEDS:
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries[:4]:
                title = getattr(entry, "title", "").strip()
                if title and title not in headlines:
                    headlines.append(title)
        except Exception as exc:
            logger.warning("RSS fetch error for %s: %s", url, exc)
    return headlines[:limit]
