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
    fig.patch.set_facecolor("#090E1A")
    ax.set_facecolor("#0D1526")

    line_color = "#22C55E" if snapshot.change_1d_pct >= 0 else "#EF4444"
    # Glow layers + crisp price curve
    ax.plot(close.index, close.values, color=line_color, linewidth=6.5, alpha=0.14)
    ax.plot(close.index, close.values, color=line_color, linewidth=3.0, label="Fiyat")

    if sma20.notna().sum() > 2:
        ax.plot(close.index, sma20.values, color="#38BDF8", linewidth=1.6, linestyle="--", label="SMA 20")

    # Resistance & Support horizontal lines directly on chart
    ax.axhline(
        snapshot.resistance_20d,
        color="#F59E0B",
        linestyle=":",
        linewidth=1.5,
        alpha=0.85,
        label=f"Direnç {snapshot.resistance_20d:.2f}",
    )
    ax.axhline(
        snapshot.support_20d,
        color="#A855F7",
        linestyle=":",
        linewidth=1.5,
        alpha=0.85,
        label=f"Destek {snapshot.support_20d:.2f}",
    )

    low_bound = min(float(close.min()), snapshot.support_20d) * 0.992
    ax.fill_between(close.index, close.values, low_bound, color=line_color, alpha=0.13)
    ax.grid(color="#1E293B", linestyle="-", linewidth=0.7, alpha=0.65)
    ax.tick_params(colors="#94A3B8", labelsize=10)
    for spine in ax.spines.values():
        spine.set_color("#1E293B")

    ax.legend(facecolor="#0B1120", edgecolor="#334155", labelcolor="#E2E8F0", fontsize=10, loc="upper left", ncol=2)
    plt.tight_layout()
    fig.savefig(chart_path, facecolor=fig.get_facecolor())
    plt.close(fig)


def _draw_stat_pill(draw: ImageDraw.ImageDraw, x: int, y: int, w: int, h: int, label: str, val: str, val_color: str, font_lbl, font_val) -> None:
    draw.rounded_rectangle([x, y, x + w, y + h], radius=14, fill="#0F172A", outline="#1E293B", width=2)
    draw.text((x + 18, y + 12), label, font=font_lbl, fill="#64748B")
    draw.text((x + 18, y + 40), val, font=font_val, fill=val_color)


def generate_post_card(
    snapshot: Optional[TickerSnapshot],
    headline: str,
    subtext: str,
    badge: str,
    output_dir: Path,
    format_type: str = "feed",  # feed (1080x1350) | story (1080x1920)
) -> Path:
    """Generate a terminal-grade 'Tahtacı Masası' dark card image."""
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    ticker_tag = snapshot.display_name.replace("/", "") if snapshot else "PIYASA"
    out_path = output_dir / f"{format_type}_{ticker_tag}_{ts}.png"

    width, height = (1080, 1920) if format_type == "story" else (1080, 1350)
    img = Image.new("RGB", (width, height), "#050811")
    draw = ImageDraw.Draw(img)

    font_badge = _load_font(26, bold=True)
    font_title = _load_font(52, bold=True)
    font_price = _load_font(66, bold=True)
    font_sub = _load_font(33, bold=False)
    font_lbl = _load_font(21, bold=True)
    font_val = _load_font(30, bold=True)
    font_meta = _load_font(23, bold=False)

    accent = "#22C55E" if (not snapshot or snapshot.change_1d_pct >= 0) else "#EF4444"
    amber = "#F59E0B"

    # Subtle background terminal grid lines
    for gx in range(0, width, 90):
        draw.line([(gx, 0), (gx, height)], fill="#0B1120", width=1)
    for gy in range(0, height, 90):
        draw.line([(0, gy), (width, gy)], fill="#0B1120", width=1)

    # Top neon accent stripe
    draw.rectangle([0, 0, width, 12], fill=accent)

    # Badge pill + Brand handles
    draw.rounded_rectangle([60, 56, 460, 114], radius=14, fill="#111827", outline=amber, width=2)
    draw.text((84, 71), badge[:22].upper(), font=font_badge, fill=amber)
    draw.text((width - 435, 71), "@Borsagenci • @borsasayim", font=font_badge, fill="#94A3B8")

    # Hook Headline (wrapped)
    y_cursor = 152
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

    for line in lines[:2]:
        draw.text((60, y_cursor), line, font=font_title, fill="#F8FAFC")
        y_cursor += 64

    if snapshot:
        sign = "+" if snapshot.change_1d_pct >= 0 else ""
        price_str = f"{snapshot.display_name}  {snapshot.price:.2f}  ({sign}{snapshot.change_1d_pct:.2f}%)"
        draw.text((60, y_cursor + 18), price_str, font=font_price, fill=accent)
        y_cursor += 108

        # 4 Terminal Stat Pills (Destek, Direnç, RSI, Hacim)
        pill_w = 228
        pill_h = 88
        gap = 16
        _draw_stat_pill(draw, 60, y_cursor, pill_w, pill_h, "DESTEK (20G)", f"{snapshot.support_20d:.2f}", "#C084FC", font_lbl, font_val)
        _draw_stat_pill(draw, 60 + (pill_w + gap), y_cursor, pill_w, pill_h, "DİRENÇ (20G)", f"{snapshot.resistance_20d:.2f}", amber, font_lbl, font_val)
        _draw_stat_pill(draw, 60 + 2 * (pill_w + gap), y_cursor, pill_w, pill_h, "RSI (14)", f"{snapshot.rsi_14:.1f}", "#38BDF8", font_lbl, font_val)
        _draw_stat_pill(draw, 60 + 3 * (pill_w + gap), y_cursor, pill_w, pill_h, "HACİM", f"{snapshot.volume_ratio}x", accent, font_lbl, font_val)
        y_cursor += pill_h + 26

        chart_tmp = output_dir / f"_tmp_chart_{ts}.png"
        chart_h = 620 if format_type == "story" else 460
        _render_chart_png(snapshot, chart_tmp, width_px=960, height_px=chart_h)
        chart_img = Image.open(chart_tmp).convert("RGB")
        img.paste(chart_img, (60, y_cursor))
        y_cursor += chart_h + 28
        chart_tmp.unlink(missing_ok=True)
    else:
        y_cursor += 90

    # Tahtacı Commentary Box
    box_bottom = height - 106
    draw.rounded_rectangle([60, y_cursor, width - 60, box_bottom], radius=22, fill="#0D1424", outline=accent, width=2)
    draw.text((88, y_cursor + 22), "MASADAN NOT:", font=font_lbl, fill=amber)
    sub_y = y_cursor + 56
    sub_words = subtext.split()
    sub_line = ""
    for w in sub_words:
        test = f"{sub_line} {w}".strip()
        if len(test) <= 44:
            sub_line = test
        else:
            draw.text((88, sub_y), sub_line, font=font_sub, fill="#E2E8F0")
            sub_y += 44
            sub_line = w
            if sub_y > box_bottom - 52:
                break
    if sub_line and sub_y <= box_bottom - 52:
        draw.text((88, sub_y), sub_line, font=font_sub, fill="#E2E8F0")

    draw.text(
        (60, height - 66),
        "Simülasyon ve piyasa okuma notlarıdır. Yatırım tavsiyesi değildir.",
        font=font_meta,
        fill="#64748B",
    )

    img.save(out_path, format="PNG")
    return out_path


def image_to_reel_mp4(image_path: Path, duration_sec: int = 6) -> Optional[Path]:
    """Convert a 1080x1920 story card into a lightweight fade-in MP4 Reel using ffmpeg."""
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
