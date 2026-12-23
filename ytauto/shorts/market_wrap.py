"""'Aaj bazaar kyon gira/chadha?' Short: explains the day's move from data.

Drivers come from numbers, not news copy: sector indices, the heavyweights that moved
Nifty the most (market-cap weighted), and global cues (US markets, crude, rupee, VIX).
"""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path

import yfinance as yf

from ytauto.assets import charts
from ytauto.assets.voice import DEFAULT_VOICE
from ytauto.config import DATA_DIR, load_niche
from ytauto.research.market import download_daily, fetch_history, stock_stats
from ytauto.runtime import retry
from ytauto.shorts.common import DISCLAIMER_SPOKEN, ShortPlan, build, channel, require_today, spoken, work_dir

LABEL = "MARKET WRAP"
INDICES = {"^NSEI": "Nifty 50", "^BSESN": "Sensex", "^NSEBANK": "Bank Nifty", "^INDIAVIX": "India VIX"}
SECTORS = {"^CNXIT": "IT", "^CNXAUTO": "Auto", "^CNXPHARMA": "Pharma", "^CNXFMCG": "FMCG", "^CNXMETAL": "Metal",
           "^CNXREALTY": "Realty", "^CNXENERGY": "Energy", "^CNXPSUBANK": "PSU Bank", "^NSEBANK": "Bank"}
GLOBAL = {"^GSPC": "S&P 500", "^IXIC": "Nasdaq", "BZ=F": "Brent crude", "INR=X": "USD/INR"}
MCAP_CACHE = DATA_DIR / "cache" / "mcap.json"


def _closes(symbols: list[str]) -> dict:
    out = retry(_closes_once, symbols, what="index download")
    if "^NSEI" not in out:
        raise RuntimeError("Nifty 50 (^NSEI) data missing")
    return out


def _closes_once(symbols: list[str]) -> dict:
    data = download_daily(symbols, "1mo")
    out = {s: d["Close"] for s, d in data.items() if len(d) >= 2}
    if not out:
        raise RuntimeError("no index data returned")
    return out


def _pct(series, upto: date | None = None) -> tuple[float, float, date]:
    """(last close, % change, date). With `upto`, only sessions strictly before that date count."""
    if upto is not None:
        series = series[[d.date() < upto for d in series.index]]
    return float(series.iloc[-1]), (float(series.iloc[-1]) / float(series.iloc[-2]) - 1) * 100, series.index[-1].date()


def market_caps(symbols: list[str]) -> dict[str, float]:
    """Market caps for weighting, cached for a week (one quote call per stock)."""
    if MCAP_CACHE.exists():
        cached = json.loads(MCAP_CACHE.read_text())
        if (datetime.now() - datetime.fromisoformat(cached["at"])) < timedelta(days=7) \
                and set(symbols) <= set(cached["caps"]):
            return cached["caps"]

    def one(sym):
        try:
            return sym, float(yf.Ticker(f"{sym}.NS").fast_info["marketCap"] or 0)
        except Exception:  # noqa: BLE001
            return sym, 0.0

    with ThreadPoolExecutor(8) as ex:
        caps = dict(ex.map(one, symbols))
    MCAP_CACHE.parent.mkdir(parents=True, exist_ok=True)
    MCAP_CACHE.write_text(json.dumps({"at": datetime.now().isoformat(), "caps": caps}))
    return caps


def _dir_word(p: float, up: str = "चढ़कर", down: str = "गिरकर") -> str:
    return up if p >= 0 else down


def sector_line(best: str, bp: float, worst: str, wp: float) -> str:
    if bp < 0:
        first = f"सभी सेक्टर्स लाल निशान में रहे, सबसे कम गिरावट {best} में रही"
    else:
        first = f"सेक्टर्स में सबसे ज़्यादा तेज़ी {best} में रही, {spoken(bp)} प्रतिशत"
    if wp < 0:
        second = f"जबकि {worst} {spoken(abs(wp))} प्रतिशत गिरकर सबसे कमज़ोर रहा"
    else:
        second = f"और सबसे कम बढ़त {worst} में दिखी"
    return f"{first}, {second}।"


def make_short(voice: str = DEFAULT_VOICE, only_today: bool = False) -> Path:
    print("> Fetching index, sector and global data")
    closes = _closes([*INDICES, *SECTORS, *GLOBAL])
    nifty, n_p, d = _pct(closes["^NSEI"])
    if only_today:
        require_today(d, "Nifty")
    sensex, s_p, _ = _pct(closes["^BSESN"])
    bank, b_p, _ = _pct(closes["^NSEBANK"])
    vix, v_p, _ = _pct(closes["^INDIAVIX"]) if "^INDIAVIX" in closes else (None, 0.0, d)
    sectors = {name: _pct(closes[s])[1] for s, name in SECTORS.items() if s in closes}

    print("> Working out Nifty heavyweights")
    universe: dict = load_niche()["market"]["universe"]
    hist = fetch_history(list(universe), period="1mo")
    caps = market_caps(list(hist))
    total = sum(caps.values()) or 1
    nifty_prev = nifty / (1 + n_p / 100)
    contrib = []  # approximate Nifty points each stock added/removed
    for sym, h in hist.items():
        st = stock_stats(sym, h)
        if st["date"] == d.isoformat():
            contrib.append((sym, caps.get(sym, 0) / total * st["pct_change"] / 100 * nifty_prev))
    contrib.sort(key=lambda x: x[1])
    draggers = [c for c in contrib if c[1] < 0][:2]
    lifters = [c for c in reversed(contrib) if c[1] > 0][:2]

    us = {n: _pct(closes[s], upto=d) for s, n in GLOBAL.items() if s in closes and s.startswith("^")}
    crude, c_p, _ = _pct(closes["BZ=F"]) if "BZ=F" in closes else (None, 0.0, d)
    usdinr, u_p, _ = _pct(closes["INR=X"]) if "INR=X" in closes else (None, 0.0, d)

    pretty = d.strftime("%d %b %Y")
    slug = f"{d.isoformat()}_wrap"
    work = work_dir(slug)
    handle = channel().get("handle", "")

    if abs(n_p) < 0.25:
        q_hi, q_en = "आज शेयर बाज़ार सपाट क्यों रहा?", "WHY WAS THE MARKET FLAT?"
    elif n_p < 0:
        q_hi, q_en = "आज शेयर बाज़ार क्यों गिरा?", "WHY DID THE MARKET FALL?"
    else:
        q_hi, q_en = "आज शेयर बाज़ार क्यों चढ़ा?", "WHY DID THE MARKET RISE?"

    name = lambda s: universe.get(s, s)  # noqa: E731
    best_sec = max(sectors, key=sectors.get)
    worst_sec = min(sectors, key=sectors.get)

    heavy = ""
    if lifters:
        heavy += f"निफ्टी को सबसे ज़्यादा सहारा {' और '.join(name(s) for s, _ in lifters)} से मिला"
    if draggers:
        heavy += (", वहीं " if heavy else "") + f"{' और '.join(name(s) for s, _ in draggers)} ने सबसे ज़्यादा दबाव बनाया"
    heavy = (heavy + "।") if heavy else ""

    glob = []
    if "S&P 500" in us:
        p = us["S&P 500"][1]
        glob.append(f"अमेरिका का S&P 500 पिछले सेशन में {spoken(abs(p))} प्रतिशत {'ऊपर' if p >= 0 else 'नीचे'} बंद हुआ")
    if crude:
        glob.append(f"ब्रेंट क्रूड {spoken(crude)} डॉलर पर है")
    if usdinr:
        state = "कमज़ोर होकर" if u_p > 0.05 else "मज़बूत होकर" if u_p < -0.05 else "लगभग स्थिर,"
        glob.append(f"और रुपया डॉलर के मुकाबले {state} {spoken(usdinr, 2)} पर है")
    vix_line = (f" India VIX {spoken(abs(v_p))} प्रतिशत {'बढ़कर' if v_p >= 0 else 'घटकर'} {spoken(vix)} पर है।"
                if vix else "")

    script = [
        ("hook", f"Nifty आज {spoken(abs(n_p), 2)} प्रतिशत {'चढ़ा' if n_p >= 0 else 'गिरा'}, लेकिन क्यों?"),
        ("intro", f"{q_hi} निफ्टी {spoken(abs(n_p), 2)} प्रतिशत {_dir_word(n_p)} {spoken(nifty, 0)} पर बंद हुआ, "
                  f"और सेंसेक्स {spoken(abs(s_p), 2)} प्रतिशत {'ऊपर' if s_p >= 0 else 'नीचे'} रहा। देखिए इसकी वजहें।"),
        ("sectors", sector_line(best_sec, sectors[best_sec], worst_sec, sectors[worst_sec])),
        ("heavy", heavy or "आज बड़े शेयरों में कोई एक साफ़ ड्राइवर नहीं दिखा।"),
        ("global", ("ग्लोबल संकेतों की बात करें तो, " + ", ".join(glob) + "।" if glob else "") + vix_line),
        ("outro", DISCLAIMER_SPOKEN),
    ]

    print("> Rendering frames")
    global_rows = [(n, f"{v[0]:,.0f}", v[1]) for n, v in us.items()]
    if crude:
        global_rows.append(("Brent crude ($)", f"${crude:,.2f}", c_p))
    if usdinr:
        global_rows.append(("USD/INR", f"₹{usdinr:,.2f}", u_p))
    if vix:
        global_rows.append(("India VIX", f"{vix:,.2f}", v_p))
    movers = [(s, pts) for s, pts in [*lifters, *draggers]]
    frames = {
        "intro": charts.stat_rows_frame(work / "intro.png", LABEL, pretty, q_en, [
            ("Nifty 50", f"{nifty:,.0f}", n_p), ("Sensex", f"{sensex:,.0f}", s_p),
            ("Bank Nifty", f"{bank:,.0f}", b_p)], handle),
        "hook": charts.outro_frame(work / "hook.png", f"NIFTY {n_p:+.2f}%", "WHY?", handle),
        "sectors": charts.hbar_frame(work / "sectors.png", LABEL, pretty, "SECTORS TODAY", list(sectors.items()),
                                     handle),
        "heavy": charts.hbar_frame(work / "heavy.png", LABEL, pretty, "NIFTY MOVERS (pts)", movers, handle,
                                   suffix="") if movers else
        charts.outro_frame(work / "heavy.png", "No clear heavyweight driver", "", handle),
        "global": charts.stat_rows_frame(work / "global.png", LABEL, pretty, "GLOBAL CUES", global_rows[:5], handle,
                                         note="US = previous session close"),
        "outro": charts.outro_frame(work / "outro.png", "Daily market wrap", "SUBSCRIBE", handle),
    }

    return build(ShortPlan(
        slug=slug, script=script, frames=frames,
        title=f"Nifty आज {n_p:+.2f}% क्यों? 3 वजहें #shorts #nifty",
        description=(f"Market wrap for {pretty}: Nifty 50 {nifty:,.0f} ({n_p:+.2f}%), Sensex {sensex:,.0f} "
                     f"({s_p:+.2f}%), Bank Nifty {bank:,.0f} ({b_p:+.2f}%).\n\n"
                     f"Best sector: {best_sec} ({sectors[best_sec]:+.2f}%). Weakest: {worst_sec} "
                     f"({sectors[worst_sec]:+.2f}%).\n"
                     + (f"Biggest Nifty support: {', '.join(s for s, _ in lifters)}. " if lifters else "")
                     + (f"Biggest drag: {', '.join(s for s, _ in draggers)}.\n" if draggers else "\n")
                     + "\nNifty point impact is approximate (market-cap weighted).\n\n"
                       "Rozana aise market updates ke liye subscribe karein.\n\n#shorts #nifty50 #stockmarket"),
        tags=["why market fell today", "share market news today", "market wrap", "nifty today", "sensex today"],
        extra={"market_date": d.isoformat(), "format": "data_wrap", "category": "market", "news_age_hours": 0,
               "pinned_comment": "कल Nifty green खुलेगा या red? Comment में लिखो"},
    ), voice=voice)
