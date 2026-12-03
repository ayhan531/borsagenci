import logging
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image, ImageDraw, ImageFont

from app.market_data import TickerSnapshot

logger = logging.getLogger(__name__)


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _render_chart_png(snapshot: TickerSnapshot, chart_path: Path, width_px: int = 960, height_px: int = 520) -> None:
    df = snapshot.history
    close = df["Close"]
    sma20 = close.rolling(20).mean()

    fig, ax = plt.subplots(figsize=(width_px / 100, height_px / 100), dpi=100)
    fig.patch.set_facecolor("#0B1020")
    ax.set_facecolor("#11182B")

    line_color = "#22C55E" if snapshot.change_1d_pct >= 0 else "#EF4444"
    ax.plot(close.index, close.values, color=line_color, linewidth=2.8, label="Fiyat")
    if sma20.notna().sum() > 2:
        ax.plot(close.index, sma20.values, color="#38BDF8", linewidth=1.6, linestyle="--", label="SMA 20")

    ax.fill_between(close.index, close.values, float(close.min()) * 0.995, color=line_color, alpha=0.12)
    ax.grid(color="#1E293B", linestyle="-", linewidth=0.8, alpha=0.7)
    ax.tick_params(colors="#94A3B8", labelsize=10)
    for spine in ax.spines.values():
        spine.set_color("#1E293B")

    ax.legend(facecolor="#0F172A", edgecolor="#334155", labelcolor="#E2E8F0", fontsize=10)
    plt.tight_layout()
    fig.savefig(chart_path, facecolor=fig.get_facecolor())
    plt.close(fig)


def generate_post_card(
    snapshot: Optional[TickerSnapshot],
    headline: str,
    subtext: str,
    badge: str,
    output_dir: Path,
    format_type: str = "feed",  # feed (1080x1350) | story (1080x1920)
) -> Path:
    """Generate a high-contrast dark-mode social media card image."""
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    ticker_tag = snapshot.display_name if snapshot else "PIYASA"
    out_path = output_dir / f"{format_type}_{ticker_tag}_{ts}.png"

    width, height = (1080, 1920) if format_type == "story" else (1080, 1350)
    img = Image.new("RGB", (width, height), "#070B14")
    draw = ImageDraw.Draw(img)

    font_badge = _load_font(28, bold=True)
    font_title = _load_font(54, bold=True)
    font_price = _load_font(64, bold=True)
    font_sub = _load_font(34, bold=False)
    font_meta = _load_font(26, bold=False)

    # Top accent bar
    accent = "#22C55E" if (not snapshot or snapshot.change_1d_pct >= 0) else "#EF4444"
    draw.rectangle([0, 0, width, 16], fill=accent)

    # Badge pill
    draw.rounded_rectangle([64, 68, 420, 126], radius=16, fill="#1E293B", outline=accent, width=2)
    draw.text((88, 82), badge[:24], font=font_badge, fill=accent)

    # Brand tag
    draw.text((width - 330, 82), "@borsagenci", font=font_badge, fill="#94A3B8")

    # Headline (wrapped)
    y_cursor = 175
    words = headline.split()
    lines = []
    current = ""
    for w in words:
        test = f"{current} {w}".strip()
        if len(test) <= 28:
            current = test
        else:
            lines.append(current)
            current = w
    if current:
        lines.append(current)

    for line in lines[:3]:
        draw.text((64, y_cursor), line, font=font_title, fill="#F8FAFC")
        y_cursor += 68

    # Price & Stats if snapshot exists
    if snapshot:
        sign = "+" if snapshot.change_1d_pct >= 0 else ""
        price_str = f"{snapshot.display_name}  {snapshot.price:.2f}  ({sign}{snapshot.change_1d_pct:.2f}%)"
        draw.text((64, y_cursor + 20), price_str, font=font_price, fill=accent)
        y_cursor += 110

        stats = f"RSI(14): {snapshot.rsi_14}   |   5G: {snapshot.change_5d_pct:+.2f}%   |   Hacim: {snapshot.volume_ratio}x"
        draw.text((64, y_cursor), stats, font=font_meta, fill="#CBD5E1")
        y_cursor += 55

        chart_tmp = output_dir / f"_tmp_chart_{ts}.png"
        chart_h = 620 if format_type == "story" else 520
        _render_chart_png(snapshot, chart_tmp, width_px=952, height_px=chart_h)
        chart_img = Image.open(chart_tmp).convert("RGB")
        img.paste(chart_img, (64, y_cursor + 15))
        y_cursor += chart_h + 45
        chart_tmp.unlink(missing_ok=True)
    else:
        y_cursor += 80

    # Subtext box
    draw.rounded_rectangle([64, y_cursor, width - 64, height - 130], radius=24, fill="#0F172A", outline="#1E293B", width=2)
    sub_y = y_cursor + 34
    sub_words = subtext.split()
    sub_line = ""
    for w in sub_words:
        test = f"{sub_line} {w}".strip()
        if len(test) <= 44:
            sub_line = test
        else:
            draw.text((96, sub_y), sub_line, font=font_sub, fill="#E2E8F0")
            sub_y += 46
            sub_line = w
            if sub_y > height - 190:
                break
    if sub_line and sub_y <= height - 190:
        draw.text((96, sub_y), sub_line, font=font_sub, fill="#E2E8F0")

    # Disclaimer footer
    draw.text(
        (64, height - 80),
        "Yatırım tavsiyesi değildir. Eğitim ve simülasyon amaçlıdır.",
        font=font_meta,
        fill="#64748B",
    )

    img.save(out_path, format="PNG")
    return out_path


def image_to_reel_mp4(image_path: Path, duration_sec: int = 6) -> Optional[Path]:
    """Convert a 1080x1920 story card into an MP4 Reel using ffmpeg."""
    mp4_path = image_path.with_suffix(".mp4")
    cmd = [
        "ffmpeg",
        "-y",
        "-loop",
        "1",
        "-i",
        str(image_path),
        "-t",
        str(duration_sec),
        "-vf",
        "scale=1080:1920,fade=t=in:st=0:d=0.6,format=yuv420p",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-r",
        "30",
        "-movflags",
        "+faststart",
        str(mp4_path),
    ]
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return mp4_path
    except Exception as exc:
        logger.warning("ffmpeg reel generation failed (is ffmpeg installed?): %s", exc)
        return None
