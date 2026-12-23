"""'Aaj ka Sona-Chandi bhav' Short from official IBJA rates (gold per 10 g, silver per kg).

IBJA rates exclude GST (3%) and making charges; the video says so.
"""
from pathlib import Path

from ytauto.assets import charts
from ytauto.assets.voice import DEFAULT_VOICE
from ytauto.shorts.common import DISCLAIMER_SPOKEN, ShortPlan, build, channel, inr, require_today, spoken, work_dir
from ytauto.sources.web import ibja_rates

LABEL = "GOLD & SILVER · IBJA RATES"


def _change(values: list[float], back: int) -> tuple[float, float]:
    """(absolute, percent) change vs `back` sessions ago."""
    old = values[-1 - back]
    return values[-1] - old, (values[-1] / old - 1) * 100


def _move_hi(delta: float, fem: bool = False) -> str:
    if abs(delta) < 1:
        return "कल के बराबर"
    word = ("महंगी" if fem else "महंगा") if delta > 0 else ("सस्ती" if fem else "सस्ता")
    return f"कल से {spoken(abs(delta), 0)} रुपये {word}"


def make_short(voice: str = DEFAULT_VOICE, only_today: bool = False) -> Path:
    print("> Fetching IBJA rates")
    r = ibja_rates()
    d = r["dates"][-1]
    if only_today:
        require_today(d, "IBJA")
    pretty = d.strftime("%d %b %Y")
    slug = f"{d.isoformat()}_gold"
    work = work_dir(slug)
    handle = channel().get("handle", "")

    g24, g22, sv = r["gold24"], r["gold22"], r["silver"]
    g_d, g_p = _change(g24, 1)
    g22_d, g22_p = _change(g22, 1)
    s_d, s_p = _change(sv, 1)
    g_m_d, g_m_p = _change(g24, min(21, len(g24) - 1))   # ~1 month of sessions
    s_m_d, s_m_p = _change(sv, min(21, len(sv) - 1))

    big_move = max(abs(g_p), abs(s_p))
    if big_move >= 1:
        mover, p = ("सोना", g_p) if abs(g_p) >= abs(s_p) else ("चांदी", s_p)
        hook = f"आज {mover} {spoken(abs(p))} प्रतिशत {'उछला' if p > 0 else 'टूटा'}!"
    else:
        hook = "सोना खरीदने से पहले: आज का भाव क्या है?"

    def trend(name, pct, fem=False):
        word = ("बढ़ी" if fem else "बढ़ा") if pct > 0 else ("घटी" if fem else "घटा")
        return f"पिछले एक महीने में {name} करीब {spoken(abs(pct))} प्रतिशत {word} है।"

    script = [
        ("intro", hook),
        ("gold", f"24 कैरेट सोना आज {spoken(g24[-1], 0)} रुपये प्रति 10 ग्राम, {_move_hi(g_d)}। "
                 f"22 कैरेट सोना {spoken(g22[-1], 0)} रुपये। " + trend("सोना", g_m_p)),
        ("silver", f"चांदी आज {spoken(sv[-1], 0)} रुपये प्रति किलो, {_move_hi(s_d, fem=True)}। " + trend("चांदी", s_m_p, fem=True)),
        ("outro", "ये IBJA के रेट हैं, इनमें GST और मेकिंग चार्ज शामिल नहीं हैं। " + DISCLAIMER_SPOKEN),
    ]

    print("> Rendering frames")
    labels = [x.strftime("%d %b") for x in r["dates"]]
    frames = {
        "intro": charts.stat_rows_frame(work / "intro.png", LABEL, pretty, "TODAY'S RATES", [
            ("Gold 24K  (10 g)", inr(g24[-1]), g_p),
            ("Gold 22K  (10 g)", inr(g22[-1]), g22_p),
            ("Silver 999  (1 kg)", inr(sv[-1]), s_p),
        ], handle, note="IBJA closing rates · excl. GST & making charges"),
        "gold": charts.line_frame(work / "gold.png", LABEL, pretty, "GOLD 24K", inr(g24[-1]), g_p,
                                  [labels[0], labels[-1]], g24, f"per 10 g  ·  1 month {g_m_p:+.1f}%", handle),
        "silver": charts.line_frame(work / "silver.png", LABEL, pretty, "SILVER 999", inr(sv[-1]), s_p,
                                    [labels[0], labels[-1]], sv, f"per kg  ·  1 month {s_m_p:+.1f}%", handle),
        "outro": charts.outro_frame(work / "outro.png", "Daily gold & market updates", "SUBSCRIBE", handle),
    }

    return build(ShortPlan(
        slug=slug, script=script, frames=frames,
        title=f"Gold आज {'महंगा' if g_p > 0 else 'सस्ता'} हुआ, कितना? #shorts #goldrate",
        description=(f"Gold & silver rates today ({pretty}), IBJA closing rates.\n\n"
                     f"Gold 24K: {inr(g24[-1])} / 10 g ({g_p:+.2f}%, {g_d:+,.0f})\n"
                     f"Gold 22K: {inr(g22[-1])} / 10 g ({g22_p:+.2f}%)\n"
                     f"Silver 999: {inr(sv[-1])} / kg ({s_p:+.2f}%, {s_d:+,.0f})\n\n"
                     "Source: IBJA (ibjarates.com). Rates exclude GST and making charges.\n\n"
                     "Rozana gold rate ke liye subscribe karein.\n\n#shorts #goldrate #silverrate"),
        tags=["gold rate today", "silver rate today", "gold price today", "aaj ka sone ka bhav", "chandi ka bhav",
              "ibja rate"],
        extra={"market_date": d.isoformat(), "format": "data_gold", "category": "gold_silver", "news_age_hours": 0,
               "pinned_comment": "आप अभी Gold खरीदेंगे या रुकेंगे? Comment में लिखो"},
    ), voice=voice)
