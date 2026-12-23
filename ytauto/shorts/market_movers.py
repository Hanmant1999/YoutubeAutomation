"""Daily 'Top 3 Gainers / Losers' Short built entirely from real NSE data.

Every number in the video comes from the market data, which is what makes this
original content rather than template filler.
"""
from datetime import date
from pathlib import Path

from ytauto.assets import charts
from ytauto.assets.voice import DEFAULT_VOICE
from ytauto.config import load_niche
from ytauto.research.market import fetch_history, stock_stats
from ytauto.shorts.common import DISCLAIMER_SPOKEN, ShortPlan, build, require_today, spoken, work_dir

KINDS = {
    "gainers": {
        "label": "NIFTY 50 · TOP GAINERS",
        "headline": "TOP 3 GAINERS",
        "hook": "आज निफ्टी 50 में सबसे ज़्यादा किसने कमाया?",
        "move": "{pct} प्रतिशत की तेज़ी",
        "title": "Top 3 Gainers Today",
        "title_hi": "आज के टॉप 3 गेनर्स",
        "title_q": "आज Nifty में सबसे ज़्यादा कौन उछला? 📈",
    },
    "losers": {
        "label": "NIFTY 50 · TOP LOSERS",
        "headline": "TOP 3 LOSERS",
        "hook": "आज निफ्टी 50 में सबसे ज़्यादा कौन गिरा?",
        "move": "{pct} प्रतिशत की गिरावट",
        "title": "Top 3 Losers Today",
        "title_hi": "आज के टॉप 3 लूज़र्स",
        "title_q": "आज Nifty में सबसे ज़्यादा कौन गिरा? 📉",
    },
}

def stock_line(rank: int, name: str, s: dict, move_tmpl: str) -> str:
    text = (f"नंबर {rank}, {name}। " + move_tmpl.format(pct=spoken(abs(s["pct_change"])))
            + f", क्लोज़िंग {round(s['close'])} रुपये।")
    if s["vol_ratio"] >= 1.5:
        text += f" वॉल्यूम औसत से {spoken(s['vol_ratio'])} गुना।"
    return text


def make_short(kind: str = "gainers", voice: str = DEFAULT_VOICE, handle: str | None = None,
               only_today: bool = False) -> Path:
    spec = KINDS[kind]
    cfg = load_niche()
    universe: dict = cfg["market"]["universe"]
    handle = cfg["channel"].get("handle", "") if handle is None else handle
    print("> Fetching NSE data")
    history = fetch_history(list(universe))
    stats = sorted((stock_stats(s, d) for s, d in history.items()),
                   key=lambda s: s["pct_change"], reverse=(kind == "gainers"))[:3]
    market_date = stats[0]["date"]
    if only_today:
        require_today(date.fromisoformat(market_date), "NSE")
    pretty_date = date.fromisoformat(market_date).strftime("%d %b %Y")
    slug = f"{market_date}_{kind}"
    work = work_dir(slug)

    # countdown #3 -> #1 keeps viewers watching to the end
    countdown = list(reversed(list(enumerate(stats, start=1))))
    script = [("intro", spec["hook"])]
    script += [(f"stock{rank}", stock_line(rank, universe[s["symbol"]], s, spec["move"])) for rank, s in countdown]
    script.append(("outro", DISCLAIMER_SPOKEN))

    print("> Rendering frames")
    frames = {"intro": charts.title_frame(work / "intro.png", spec["headline"], "NIFTY 50  ·  CLOSING",
                                          [(s["symbol"], s["pct_change"]) for s in stats], pretty_date, handle)}
    for rank, s in countdown:
        frames[f"stock{rank}"] = charts.stock_frame(work / f"stock{rank}.png", rank, s["symbol"],
                                                    universe[s["symbol"]], history[s["symbol"]], s,
                                                    spec["label"], handle)
    frames["outro"] = charts.outro_frame(work / "outro.png", "Daily market updates", "SUBSCRIBE", handle)

    syms = ", ".join(s["symbol"] for s in stats)
    return build(ShortPlan(
        slug=slug, script=script, frames=frames,
        title=f"{spec['title_q']} #shorts #nifty50",
        description=(f"{spec['title']} on NSE Nifty 50 ({pretty_date}).\n\n"
                     + "\n".join(f"#{i} {s['symbol']} {s['pct_change']:+.2f}%  close ₹{s['close']:,.2f}"
                                 for i, s in enumerate(stats, 1))
                     + "\n\nData: NSE closing prices. Rozana aise updates ke liye subscribe karein.\n\n#shorts #nifty50 #stockmarket"),
        tags=["nifty 50", spec["title"].lower(), "stock market news today", *[s["symbol"] for s in stats]],
        extra={"market_date": market_date, "format": f"data_{kind}", "category": "stock", "news_age_hours": 0,
               "pinned_comment": "इनमें से कौन सा share आपके पास है? Comment में लिखो"},
    ), voice=voice)
