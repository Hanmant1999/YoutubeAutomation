"""'IPO GMP Today' Short: open and upcoming mainboard IPOs ranked by grey-market premium.

GMP is unofficial and unregulated; the video says so and never recommends applying.
"""
from datetime import date
from pathlib import Path

from ytauto.assets import charts
from ytauto.assets.voice import DEFAULT_VOICE
from ytauto.runtime import today_ist
from ytauto.shorts.common import DISCLAIMER_SPOKEN, ShortPlan, Skip, build, channel, spoken, work_dir
from ytauto.sources.web import GMP_URL, ipo_gmp

LABEL = "IPO WATCH · GMP"
STATUS = {"O": "OPEN NOW", "U": "OPENS SOON"}


def _hi_date(d: date | None) -> str:
    months = ["जनवरी", "फरवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
    return f"{d.day} {months[d.month - 1]}" if d else ""


def pick_ipos(rows: list[dict], n: int = 3, include_sme: bool = False) -> list[dict]:
    live = [r for r in rows if r["status"] in STATUS and r["gmp"] is not None and r["price"]
            and (include_sme or not r["sme"])]
    return sorted(live, key=lambda r: r["gmp_pct"], reverse=True)[:n]


def ipo_line(rank: int, r: dict) -> str:
    text = (f"नंबर {rank}, {r['name']}। प्राइस {spoken(r['price'], 0)} रुपये, "
            f"GMP करीब {spoken(r['gmp'])} रुपये, यानी {spoken(r['gmp_pct'])} प्रतिशत। ")
    if r["status"] == "O":
        if r["subscription"] is not None:
            text += f"अब तक {spoken(r['subscription'])} गुना सब्सक्राइब, "
        text += f"{_hi_date(r['close'])} तक खुला है।"
    else:
        text += f"{_hi_date(r['open'])} को खुलेगा।"
    return text


def short_name(name: str, limit: int = 13) -> str:
    """Whole words only: 'Atomberg Technologies' -> 'Atomberg'."""
    out = ""
    for w in name.split():
        if out and len(out) + 1 + len(w) > limit:
            break
        out = f"{out} {w}".strip()
    return out


def make_short(voice: str = DEFAULT_VOICE, include_sme: bool = False, only_today: bool = False) -> Path:
    print("> Fetching IPO GMP")
    today = today_ist()
    picks = pick_ipos(ipo_gmp(today), include_sme=include_sme)
    if not picks:
        raise Skip("no open/upcoming IPOs with a GMP right now")
    pretty = today.strftime("%d %b %Y")
    slug = f"{today.isoformat()}_ipo"
    work = work_dir(slug)
    handle = channel().get("handle", "")

    countdown = list(reversed(list(enumerate(picks, start=1))))
    top = picks[0]
    hook = "किस IPO का GMP सबसे ज़्यादा है?"
    script = [("hook", hook), ("intro", f"{top['name']} का करीब {spoken(top['gmp_pct'], 0)} प्रतिशत! देखिए टॉप {len(picks)}।")]
    script += [(f"ipo{rank}", ipo_line(rank, r)) for rank, r in countdown]
    script.append(("outro", "GMP अनौपचारिक है और बदल सकता है। " + DISCLAIMER_SPOKEN))

    print("> Rendering frames")
    frames = {"intro": charts.hbar_frame(work / "intro.png", LABEL, pretty, "IPO GMP TODAY",
                                         [(short_name(r["name"]), r["gmp_pct"]) for r in picks], handle),
              "hook": charts.outro_frame(work / "hook.png", "IPO GMP", "WHO'S TOP?", handle)}
    for rank, r in countdown:
        fields = [("Price", f"₹{r['price']:,.0f}"), ("GMP", f"₹{r['gmp']:g}"),
                  ("Est. listing", f"₹{r['price'] + r['gmp']:,.0f}"),
                  ("Subscribed", f"{r['subscription']:g}x" if r["subscription"] is not None else "—"),
                  ("Opens", r["open"].strftime("%d %b") if r["open"] else "—"),
                  ("Closes", r["close"].strftime("%d %b") if r["close"] else "—"),
                  ("Lot size", f"{r['lot']} shares" if r["lot"] else "—"),
                  ("Listing", r["listing"].strftime("%d %b") if r["listing"] else "—")]
        frames[f"ipo{rank}"] = charts.card_frame(
            work / f"ipo{rank}.png", LABEL, pretty, rank, r["name"], f"{STATUS[r['status']]}  ·  {r['size']}",
            f"GMP {r['gmp_pct']:+.1f}%", charts.UP if r["gmp"] >= 0 else charts.DOWN, fields, handle,
            note="GMP is unofficial, changes daily and is not a listing guarantee")
    frames["outro"] = charts.outro_frame(work / "outro.png", "Daily IPO & market updates", "SUBSCRIBE", handle)

    return build(ShortPlan(
        slug=slug, script=script, frames=frames,
        title=f"{short_name(top['name'])} IPO: GMP क्या कह रहा है? #shorts #ipo",
        description=(f"IPO grey market premium (GMP) for open and upcoming IPOs, {pretty}.\n\n"
                     + "\n".join(f"#{i} {r['name']}: price ₹{r['price']:,.0f}, GMP ₹{r['gmp']:g} "
                                 f"({r['gmp_pct']:+.2f}%), {STATUS[r['status']].lower()}"
                                 for i, r in enumerate(picks, 1))
                     + f"\n\nGMP data: {GMP_URL} (unofficial, indicative only). Aap kis IPO mein apply kar rahe hain? Comment karein."
                     "\n\n#shorts #ipo #ipogmp"),
        tags=["ipo gmp today", "ipo gmp", "upcoming ipo", "ipo review hindi", *[r["name"] for r in picks]],
        extra={"market_date": today.isoformat(), "format": "data_ipo", "category": "ipo", "news_age_hours": 0,
               "pinned_comment": "क्या आप इनमें से किसी IPO में apply करेंगे? Comment में YES या NO लिखो"},
    ), voice=voice)
