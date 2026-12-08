"""Scrapers for free public data pages. Each returns plain dicts; layout changes raise clear errors."""
import html as htmllib
import json
import re
from datetime import date, datetime

import requests

from ytauto.runtime import retry, today_ist

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0 Safari/537.36", "Accept-Language": "en-US,en;q=0.9"}


def _get(url: str) -> str:
    def once():
        r = requests.get(url, headers=UA, timeout=20)
        r.raise_for_status()
        return r.text
    return retry(once, what=url)


def _text(fragment: str) -> str:
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", fragment)).split())


# ---------- IBJA: official Indian bullion rates (gold per 10 g, silver per kg) ----------

def ibja_rates() -> dict:
    """{'dates': [date...], 'gold24': [...], 'gold22': [...], 'silver': [...]}, oldest first. Closing (PM) rates."""
    page = _get("https://ibjarates.com/")

    def hidden(name: str) -> dict:
        tag = re.search(rf'<input[^>]*id="{name}"[^>]*>', page)
        val = re.search(r'value="([^"]*)"', tag.group(0)) if tag else None
        if not val:
            raise RuntimeError(f"IBJA layout changed: {name} not found")
        return json.loads(htmllib.unescape(val.group(1)))

    gold, silver = hidden("HdnGold"), hidden("HdnSilver")
    if gold["labels"] != silver["labels"]:
        raise RuntimeError("IBJA gold/silver dates differ")
    return {
        "dates": [datetime.strptime(d, "%d/%m/%Y").date() for d in gold["labels"]],
        "gold24": [float(x) for x in gold["purity999"]],
        "gold22": [float(x) for x in gold["purity916"]],
        "silver": [float(x) for x in silver["silverRate"]],
    }


# ---------- IPO grey-market premium (unofficial) ----------

GMP_URL = "https://www.investorgain.com/report/live-ipo-gmp/331/"
_NAME_RE = re.compile(r"^(?P<name>.*?)\s+(?P<board>IPO|BSE SME|NSE SME)\s+(?P<status>[OUC])\b")
_GMP_RE = re.compile(r"₹\s*(?P<gmp>-?[\d.]+)\s*\((?P<pct>-?[\d.]+)%\)")
_DAY_RE = re.compile(r"(\d{1,2}-[A-Z][a-z]{2})")


def _day(cell: str, today: date) -> date | None:
    m = _DAY_RE.search(cell)
    if not m:
        return None
    d = datetime.strptime(f"{m.group(1)}-{today.year}", "%d-%b-%Y").date()
    if (d - today).days < -180:  # Dec -> Jan wrap
        d = d.replace(year=today.year + 1)
    return d


def ipo_gmp(today: date | None = None) -> list[dict]:
    """Open (O), upcoming (U) and just-closed (C) IPOs with their GMP. Listed ones are skipped."""
    today = today or today_ist()
    page = _get(GMP_URL)
    table = page[page.find("<table"):]
    table = table[:table.find("</table>")]
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S):
        c = [_text(x) for x in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row, re.S)]
        if len(c) < 11:
            continue
        m = _NAME_RE.match(c[0])
        if not m:
            continue
        g = _GMP_RE.search(c[1])
        try:
            price = float(c[4].replace(",", ""))
        except ValueError:
            price = None
        sub = re.match(r"([\d.]+)x", c[3])
        out.append({
            "name": m["name"], "sme": m["board"] != "IPO", "status": m["status"],
            "gmp": float(g["gmp"]) if g else None, "gmp_pct": float(g["pct"]) if g else None,
            "subscription": float(sub.group(1)) if sub else None,
            "price": price, "size": c[5], "lot": c[6].replace(",", ""),
            "open": _day(c[7], today), "close": _day(c[8], today), "listing": _day(c[10], today),
        })
    if not out:
        raise RuntimeError("GMP page layout changed: no IPO rows parsed")
    return out
