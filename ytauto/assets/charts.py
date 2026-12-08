"""Vertical (1080x1920) frames for Shorts, rendered with matplotlib.

On-frame text stays in English/numbers: matplotlib can't shape Devanagari properly.
Hindi appears in the burned-in captions instead, which libass shapes correctly.
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib import font_manager  # noqa: E402
import matplotlib.ticker  # noqa: E402

W, H, DPI = 1080, 1920, 100
BG, PANEL, FG, MUTED = "#0b0f19", "#141a29", "#f5f7fb", "#8a93a6"
UP, DOWN, ACCENT = "#22c55e", "#ef4444", "#facc15"

from ytauto.runtime import chart_font_files  # noqa: E402

for _f in chart_font_files():
    font_manager.fontManager.addfont(str(_f))
# Nirmala UI (Windows) or Noto Sans (Linux CI) both have the ₹ glyph; DejaVu is the last resort.
_installed = {f.name for f in font_manager.fontManager.ttflist}
plt.rcParams["font.family"] = [f for f in ("Nirmala UI", "Noto Sans") if f in _installed] + ["DejaVu Sans"]


def _canvas():
    fig = plt.figure(figsize=(W / DPI, H / DPI), dpi=DPI, facecolor=BG)
    return fig


def _save(fig, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=DPI, facecolor=BG)
    plt.close(fig)
    return path


def _footer(fig, handle: str):
    fig.text(0.5, 0.165, "Educational only  ·  Not investment advice", ha="center", color=MUTED, fontsize=20)
    if handle:
        fig.text(0.5, 0.14, handle, ha="center", color=MUTED, fontsize=20, weight="bold")


def title_frame(path: Path, headline: str, subtitle: str, items: list[tuple[str, float]], date: str,
                handle: str = "") -> Path:
    fig = _canvas()
    fig.text(0.5, 0.86, date, ha="center", color=MUTED, fontsize=30)
    fig.text(0.5, 0.78, headline, ha="center", color=FG, fontsize=86, weight="bold")
    fig.text(0.5, 0.735, subtitle, ha="center", color=ACCENT, fontsize=40, weight="bold")
    y = 0.64
    for sym, pct in items:
        color = UP if pct >= 0 else DOWN
        size = min(54, int(560 / max(len(sym), 1)))  # shrink long symbols so they never hit the %
        fig.text(0.08, y, sym, ha="left", color=FG, fontsize=size, weight="bold")
        fig.text(0.92, y, f"{pct:+.2f}%", ha="right", color=color, fontsize=54, weight="bold")
        y -= 0.075
    _footer(fig, handle)
    return _save(fig, path)


def stock_frame(path: Path, rank: int, symbol: str, name: str, history: pd.DataFrame, stats: dict,
                label: str, handle: str = "") -> Path:
    pct, close, vol_ratio = stats["pct_change"], stats["close"], stats["vol_ratio"]
    color = UP if pct >= 0 else DOWN
    d = history.tail(60)

    fig = _canvas()
    fig.text(0.07, 0.94, label, color=MUTED, fontsize=26, weight="bold")
    fig.text(0.93, 0.94, stats["date"], color=MUTED, fontsize=26, ha="right")
    fig.text(0.07, 0.865, f"#{rank}", color=ACCENT, fontsize=64, weight="bold")
    fig.text(0.24, 0.873, symbol, color=FG, fontsize=60, weight="bold")
    fig.text(0.24, 0.85, name, color=MUTED, fontsize=28)
    fig.text(0.07, 0.765, f"{pct:+.2f}%", color=color, fontsize=120, weight="bold")
    fig.text(0.07, 0.725, f"₹{close:,.2f}", color=FG, fontsize=44)

    ax = fig.add_axes([0.07, 0.43, 0.79, 0.27], facecolor=PANEL)
    x = range(len(d))
    ax.plot(x, d["Close"], color=color, lw=4)
    ax.fill_between(x, d["Close"], d["Close"].min() * 0.995, color=color, alpha=0.18)
    ax.scatter([len(d) - 1], [d["Close"].iloc[-1]], s=220, color=color, zorder=5, edgecolor=FG, lw=2)
    ax.set_xlim(0, len(d) - 1)
    ax.set_ylim(d["Close"].min() * 0.995, d["Close"].max() * 1.005)
    ax.tick_params(colors=MUTED, labelsize=18, length=0)
    ax.set_xticks([0, len(d) - 1], [d.index[0].strftime("%d %b"), d.index[-1].strftime("%d %b")])
    ax.yaxis.tick_right()
    for s in ax.spines.values():
        s.set_visible(False)
    ax.grid(axis="y", color="#232b3d", lw=1)

    vx = fig.add_axes([0.07, 0.355, 0.79, 0.06], facecolor=BG)
    bar_colors = ["#33405a"] * (len(d) - 1) + [ACCENT]
    vx.bar(x, d["Volume"], color=bar_colors, width=0.8)
    vx.set_xlim(-0.5, len(d) - 0.5)
    vx.axis("off")
    fig.text(0.07, 0.33, f"Volume {vol_ratio:.1f}x its 20-day average", color=FG if vol_ratio >= 1.5 else MUTED,
             fontsize=24)
    _footer(fig, handle)
    return _save(fig, path)


def outro_frame(path: Path, line1: str, line2: str, handle: str = "") -> Path:
    fig = _canvas()
    fig.text(0.5, 0.66, line1, ha="center", color=FG, fontsize=66, weight="bold")
    fig.text(0.5, 0.61, line2, ha="center", color=ACCENT, fontsize=40, weight="bold")
    _footer(fig, handle)
    return _save(fig, path)


# ---------- generic frames shared by the newer Short formats ----------

def _header(fig, label: str, date: str):
    fig.text(0.07, 0.94, label, color=MUTED, fontsize=26, weight="bold")
    fig.text(0.93, 0.94, date, color=MUTED, fontsize=26, ha="right")


def stat_rows_frame(path: Path, label: str, date: str, title: str, rows: list[tuple[str, str, float | None]],
                    handle: str = "", note: str = "") -> Path:
    """Big headline + rows of (name, value, pct change). pct None = no colour/delta."""
    fig = _canvas()
    _header(fig, label, date)
    fig.text(0.5, 0.83, title, ha="center", color=FG, fontsize=min(70, int(70 * 17 / max(len(title), 1))),
             weight="bold")
    y = 0.72
    for name, value, pct in rows:
        fig.text(0.07, y + 0.012, name, color=MUTED, fontsize=30)
        fig.text(0.07, y - 0.03, value, color=FG, fontsize=56, weight="bold")
        if pct is not None:
            fig.text(0.93, y - 0.03, f"{pct:+.2f}%", ha="right", color=UP if pct >= 0 else DOWN, fontsize=56,
                     weight="bold")
        y -= 0.105
    if note:
        fig.text(0.5, y + 0.02, note, ha="center", color=MUTED, fontsize=22)
    _footer(fig, handle)
    return _save(fig, path)


def hbar_frame(path: Path, label: str, date: str, title: str, items: list[tuple[str, float]], handle: str = "",
               suffix: str = "%") -> Path:
    """Horizontal bars (e.g. sector % changes), sorted best at top."""
    items = sorted(items, key=lambda x: x[1])
    fig = _canvas()
    _header(fig, label, date)
    fig.text(0.5, 0.86, title, ha="center", color=FG, fontsize=58, weight="bold")
    ax = fig.add_axes([0.30, 0.34, 0.52, 0.48], facecolor=BG)
    vals = [v for _, v in items]
    ax.barh(range(len(items)), vals, color=[UP if v >= 0 else DOWN for v in vals], height=0.65)
    ax.set_yticks(range(len(items)), [n for n, _ in items], color=FG, fontsize=26, weight="bold")
    span = max(abs(v) for v in vals) or 1
    ax.set_xlim(min(min(vals), 0) - span * 0.45, max(max(vals), 0) + span * 0.45)
    for i, v in enumerate(vals):  # value always on the right, so it never collides with the name label
        ax.text(max(v, 0) + span * 0.04, i, f"{v:+.2f}{suffix}", va="center", ha="left", color=FG, fontsize=22,
                weight="bold")
    ax.axvline(0, color=MUTED, lw=1.5)
    ax.tick_params(length=0)
    ax.set_xticks([])
    for s in ax.spines.values():
        s.set_visible(False)
    _footer(fig, handle)
    return _save(fig, path)


def line_frame(path: Path, label: str, date: str, title: str, value: str, pct: float, dates, values,
               unit_note: str = "", handle: str = "") -> Path:
    """Big value + % change + area line chart (e.g. gold price history)."""
    color = UP if pct >= 0 else DOWN
    fig = _canvas()
    _header(fig, label, date)
    fig.text(0.07, 0.855, title, color=FG, fontsize=60, weight="bold")
    fig.text(0.07, 0.785, value, color=FG, fontsize=88, weight="bold")
    fig.text(0.07, 0.745, f"{pct:+.2f}%  vs previous day", color=color, fontsize=36, weight="bold")
    if unit_note:
        fig.text(0.07, 0.715, unit_note, color=MUTED, fontsize=24)
    ax = fig.add_axes([0.07, 0.36, 0.79, 0.32], facecolor=PANEL)
    x = range(len(values))
    lo, hi = min(values), max(values)
    ax.plot(x, values, color=ACCENT, lw=4)
    ax.fill_between(x, values, lo * 0.995, color=ACCENT, alpha=0.15)
    ax.scatter([len(values) - 1], [values[-1]], s=220, color=ACCENT, zorder=5, edgecolor=FG, lw=2)
    ax.set_xlim(0, len(values) - 1)
    ax.set_ylim(lo * 0.995, hi * 1.005)
    ax.tick_params(colors=MUTED, labelsize=18, length=0)
    ax.set_xticks([0, len(values) - 1], [dates[0], dates[-1]])
    ax.yaxis.tick_right()
    ax.yaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v / 1000:,.0f}K"))
    for s in ax.spines.values():
        s.set_visible(False)
    ax.grid(axis="y", color="#232b3d", lw=1)
    _footer(fig, handle)
    return _save(fig, path)


def card_frame(path: Path, label: str, date: str, rank: int | None, title: str, subtitle: str, big: str,
               big_color: str, fields: list[tuple[str, str]], handle: str = "", note: str = "") -> Path:
    """Info card (e.g. one IPO): title, big highlighted figure, then key/value grid."""
    fig = _canvas()
    _header(fig, label, date)
    x0 = 0.07
    if rank is not None:
        fig.text(0.07, 0.855, f"#{rank}", color=ACCENT, fontsize=64, weight="bold")
        x0 = 0.24
    size = 56 if len(title) <= 16 else max(30, int(56 * 16 / len(title)))
    fig.text(x0, 0.865, title, color=FG, fontsize=size, weight="bold")
    fig.text(x0, 0.84, subtitle, color=MUTED, fontsize=26)
    fig.text(0.07, 0.75, big, color=big_color, fontsize=100, weight="bold")
    y = 0.66
    for i, (k, v) in enumerate(fields):
        col_x = 0.07 if i % 2 == 0 else 0.53
        fig.text(col_x, y, k, color=MUTED, fontsize=26)
        fig.text(col_x, y - 0.035, v, color=FG, fontsize=44, weight="bold")
        if i % 2 == 1:
            y -= 0.10
    if note:
        fig.text(0.5, 0.21, note, ha="center", color=MUTED, fontsize=20)
    _footer(fig, handle)
    return _save(fig, path)
