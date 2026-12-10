"""Verified numbers for each chosen topic: price series for charts and a plain-text FACTS block."""
import json
from datetime import date

import pandas as pd

from ytauto.runtime import retry

SPECIAL = {"NIFTY": ("^NSEI", "Nifty 50"), "SENSEX": ("^BSESN", "Sensex"), "BANKNIFTY": ("^NSEBANK", "Bank Nifty"),
           "USDINR": ("INR=X", "USD/INR"), "CRUDE": ("BZ=F", "Brent Crude")}
PERIOD_DAYS = {"1mo": 23, "3mo": 66, "6mo": 128, "1y": 252}


def _download(ticker: str) -> pd.Series:
    from ytauto.research.market import download_daily
    data = retry(download_daily, [ticker], "1y", what=f"prices {ticker}")
    df = data.get(ticker)
    if df is None or len(df) < 5:
        raise RuntimeError(f"no price data for {ticker}")
    return df["Close"].dropna()


def series_for(key: str, _cache: dict = {}) -> tuple[str, pd.Series, str]:  # noqa: B006 (memo)
    """chart key -> (display name, daily closes, unit prefix). Raises if unknown."""
    key = key.upper().strip()
    if key in _cache:
        return _cache[key]
    if key in ("GOLD", "SILVER"):
        from ytauto.sources.web import ibja_rates
        r = ibja_rates()
        vals = r["gold24"] if key == "GOLD" else r["silver"]
        s = pd.Series(vals, index=pd.to_datetime(r["dates"]))
        out = ("Gold 24K (10g)" if key == "GOLD" else "Silver (1kg)", s, "₹")
    elif key in SPECIAL:
        tic, name = SPECIAL[key]
        out = (name, _download(tic), "" if key in ("NIFTY", "SENSEX", "BANKNIFTY") else ("$" if key == "CRUDE" else "₹"))
    else:
        out = (key, _download(f"{key}.NS"), "₹")
    _cache[key] = out
    return out


def chart_stats(key: str) -> dict:
    name, s, unit = series_for(key)
    last, prev = float(s.iloc[-1]), float(s.iloc[-2])
    st = {"name": name, "unit": unit, "last": round(last, 2), "date": str(s.index[-1].date()),
          "day_change_pct": round((last / prev - 1) * 100, 2)}
    for p, n in (("1mo", 23), ("6mo", 128), ("1y", 252)):
        if len(s) > n:
            st[f"{p}_change_pct"] = round((last / float(s.iloc[-n - 1]) - 1) * 100, 2)
    tail = s.iloc[-252:]
    st["52w_high"], st["52w_low"] = round(float(tail.max()), 2), round(float(tail.min()), 2)
    return st


def build_fact_pack(topic: dict, headlines: list[dict], snapshot: dict, extra: list[dict]) -> dict:
    lines, headline_map, charts = [], {}, []
    for i in topic["headline_ids"]:
        h = headlines[i - 1]
        headline_map[i] = h
        lines.append(f"[headline {i}] ({h['source']}) {h['title']}" + (f" | {h['summary']}" if h.get("summary") else ""))
    for h in extra:
        lines.append(f"[more news] ({h['source']}) {h['title']}")
    for k in topic.get("chart_keys", []):
        try:
            st = chart_stats(k)
            charts.append(k)
            lines.append(f"[chart {k}] " + json.dumps(st, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            print(f"  ! chart {k} unavailable: {e}")
    fmt = topic.get("format", "")
    if fmt in ("market_pulse", "money_update", "concept_from_news") or not charts:
        lines.append("[market today] " + json.dumps(snapshot, ensure_ascii=False))
    return {**topic, "facts": "\n".join(lines), "charts": charts, "headline_map": headline_map,
            "today": str(date.today())}
