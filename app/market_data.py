import logging
from dataclasses import dataclass
from typing import Dict, List, Optional

import feedparser
import pandas as pd
import yfinance as yf

logger = logging.getLogger(__name__)

RSS_FEEDS = [
    "https://news.google.com/rss/search?q=BIST+100+OR+Borsa+Istanbul&hl=tr&gl=TR&ceid=TR:tr",
    "https://news.google.com/rss/search?q=Dolar+OR+Alt%C4%B1n+OR+Bitcoin+piyasalar&hl=tr&gl=TR&ceid=TR:tr",
    "https://news.google.com/rss/search?q=THYAO+OR+ASELS+OR+TCMB+faiz&hl=tr&gl=TR&ceid=TR:tr",
]

ASSET_LABELS = {
    "XU100.IS": ("BIST100", "BIST"),
    "THYAO.IS": ("THYAO", "BIST"),
    "ASELS.IS": ("ASELS", "BIST"),
    "GARAN.IS": ("GARAN", "BIST"),
    "AKBNK.IS": ("AKBNK", "BIST"),
    "EREGL.IS": ("EREGL", "BIST"),
    "KCHOL.IS": ("KCHOL", "BIST"),
    "BIMAS.IS": ("BIMAS", "BIST"),
    "USDTRY=X": ("USD/TRY", "FX"),
    "EURTRY=X": ("EUR/TRY", "FX"),
    "DX-Y.NYB": ("DXY", "FX"),
    "GC=F": ("ONS ALTIN", "EMTIA"),
    "SI=F": ("GÜMÜŞ", "EMTIA"),
    "BZ=F": ("BRENT PETROL", "EMTIA"),
    "BTC-USD": ("BTC", "KRIPTO"),
    "ETH-USD": ("ETH", "KRIPTO"),
    "SOL-USD": ("SOL", "KRIPTO"),
}


@dataclass
class TickerSnapshot:
    ticker: str
    display_name: str
    category: str  # BIST | FX | EMTIA | KRIPTO
    price: float
    change_1d_pct: float
    change_5d_pct: float
    rsi_14: float
    sma_20: float
    sma_50: float
    support_20d: float
    resistance_20d: float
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


def _classify_ticker(ticker: str) -> tuple[str, str]:
    if ticker in ASSET_LABELS:
        return ASSET_LABELS[ticker]
    if ticker.endswith(".IS"):
        return ticker.replace(".IS", ""), "BIST"
    if ticker.endswith("=X") or "DX-Y" in ticker:
        return ticker.replace("=X", ""), "FX"
    if ticker.endswith("=F"):
        return ticker.replace("=F", ""), "EMTIA"
    if ticker.endswith("-USD"):
        return ticker.replace("-USD", ""), "KRIPTO"
    return ticker, "PIYASA"


def fetch_ticker_snapshot(ticker: str, period: str = "3mo") -> Optional[TickerSnapshot]:
    """Fetch OHLCV data and compute technical indicators + support/resistance for any asset class."""
    try:
        df = yf.download(ticker, period=period, interval="1d", progress=False, auto_adjust=True)
        if df is None or df.empty or len(df) < 15:
            return None

        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)

        close = df["Close"].dropna()
        high = df["High"].dropna() if "High" in df.columns else close
        low = df["Low"].dropna() if "Low" in df.columns else close
        volume = df["Volume"].dropna() if "Volume" in df.columns else pd.Series([1.0] * len(close))

        price = float(close.iloc[-1])
        prev_1d = float(close.iloc[-2]) if len(close) >= 2 else price
        prev_5d = float(close.iloc[-6]) if len(close) >= 6 else float(close.iloc[0])

        change_1d = ((price - prev_1d) / prev_1d) * 100.0 if prev_1d else 0.0
        change_5d = ((price - prev_5d) / prev_5d) * 100.0 if prev_5d else 0.0

        sma_20 = float(close.rolling(20).mean().iloc[-1]) if len(close) >= 20 else float(close.mean())
        sma_50 = float(close.rolling(50).mean().iloc[-1]) if len(close) >= 50 else float(close.mean())
        support_20d = float(low.tail(20).min())
        resistance_20d = float(high.tail(20).max())
        rsi_14 = _compute_rsi(close, 14)

        avg_vol = float(volume.tail(20).mean()) if len(volume) >= 20 else float(volume.mean())
        last_vol = float(volume.iloc[-1]) if len(volume) else 1.0
        vol_ratio = round(last_vol / avg_vol, 2) if avg_vol > 0 else 1.0

        if price > sma_20 and rsi_14 < 72 and change_1d > 0.25:
            signal = "BULLISH"
        elif price < sma_20 and rsi_14 > 28 and change_1d < -0.25:
            signal = "BEARISH"
        else:
            signal = "NEUTRAL"

        display_name, category = _classify_ticker(ticker)
        return TickerSnapshot(
            ticker=ticker,
            display_name=display_name,
            category=category,
            price=round(price, 2),
            change_1d_pct=round(change_1d, 2),
            change_5d_pct=round(change_5d, 2),
            rsi_14=rsi_14,
            sma_20=round(sma_20, 2),
            sma_50=round(sma_50, 2),
            support_20d=round(support_20d, 2),
            resistance_20d=round(resistance_20d, 2),
            volume_ratio=vol_ratio,
            signal=signal,
            history=df.tail(45).copy(),
        )
    except Exception as exc:
        logger.warning("Failed fetching %s: %s", ticker, exc)
        return None


def scan_market(tickers: List[str]) -> Dict[str, TickerSnapshot]:
    """Scan all configured tickers across BIST, FX, Emtia, and Crypto."""
    results: Dict[str, TickerSnapshot] = {}
    for ticker in tickers:
        snap = fetch_ticker_snapshot(ticker)
        if snap:
            results[ticker] = snap
    return results


def pick_spotlight_ticker(
    snapshots: Dict[str, TickerSnapshot],
    preferred_category: Optional[str] = None,
    exclude_tickers: Optional[List[str]] = None,
) -> Optional[TickerSnapshot]:
    """Pick the most interesting asset, rotating across BIST, FX, EMTIA, and KRIPTO."""
    if not snapshots:
        return None
    excluded = set(exclude_tickers or [])
    pool = [s for t, s in snapshots.items() if t not in excluded]
    if not pool:
        pool = list(snapshots.values())

    if preferred_category:
        cat_pool = [s for s in pool if s.category == preferred_category]
        if cat_pool:
            pool = cat_pool

    def _score(s: TickerSnapshot) -> float:
        bull_bonus = 1.2 if s.signal != "NEUTRAL" else 0.0
        return abs(s.change_1d_pct) + (min(s.volume_ratio, 3.0) * 0.6) + bull_bonus

    return max(pool, key=_score)


def build_macro_summary(snapshots: Dict[str, TickerSnapshot]) -> str:
    """Build a concise 1-line-per-asset macro summary across BIST, FX, Gold, and Crypto."""
    key_order = ["XU100.IS", "USDTRY=X", "EURTRY=X", "GC=F", "BZ=F", "BTC-USD", "ETH-USD"]
    parts = []
    for k in key_order:
        s = snapshots.get(k)
        if s:
            parts.append(f"{s.display_name}: {s.price:.2f} ({s.change_1d_pct:+.2f}%)")
    return " | ".join(parts) if parts else "Küresel piyasalar takipte"


def fetch_market_headlines(limit: int = 8) -> List[str]:
    """Fetch recent Turkish finance, FX, gold, and crypto headlines via Google News RSS."""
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
