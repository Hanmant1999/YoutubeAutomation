"""Freely licensed pictures of real companies and people, from Wikimedia Commons.

`commons_image("Jensen Huang", "photo")` / `commons_image("Nvidia", "logo")` find the English Wikipedia
article's Wikidata item and take its official picture (P18) or logo (P154). Wikidata only links files
on Wikimedia Commons, and the file's license is checked too, so nothing non-free is used. Each result carries the credit line its license asks for (author, license, source), which goes
into the video description.

Never generate pictures of real people instead: that would show them doing or saying something they
did not, and YouTube treats it as misleading synthetic media.
"""
import hashlib
import json
import re
import time
from html import unescape
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image

from ytauto.config import DATA_DIR

WIKIDATA = "https://www.wikidata.org/w/api.php"
PROPS = {"photo": "P18", "logo": "P154"}
COMMONS = "https://commons.wikimedia.org/w/api.php"
HEADERS = {"User-Agent": "ytauto/0.1 (automated YouTube Shorts renderer; python-requests)"}
CACHE = DATA_DIR / "cache" / "wiki"
# Licenses a monetized channel may reuse (with credit), matched as whole words; anything else is skipped.
# GODL-India = Government Open Data License India. NC (non-commercial) and ND (no derivatives) never pass.
FREE = re.compile(r"\b(cc0|public domain|pd|cc[ -]by(?:[ -]sa)?|attribution|apache|mit|godl|ogl|"
                  r"open government)\b", re.I)
NOT_FREE = re.compile(r"\b(nc|nd|non-?commercial|no derivatives|fair use|non-free)\b", re.I)


def free_license(lic: str) -> bool:
    return bool(lic) and bool(FREE.search(lic)) and not NOT_FREE.search(lic)


def _text(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", html or ""))).strip()


def _get(url: str, **params) -> requests.Response:
    """GET with polite retries: Wikimedia answers 429 when asked too fast."""
    for attempt in range(4):
        r = requests.get(url, params=params or None, headers=HEADERS, timeout=30)
        if r.status_code != 429:
            r.raise_for_status()
            return r
        time.sleep(min(int(r.headers.get("Retry-After", "0") or 0) or 5 * (attempt + 1), 30))
    r.raise_for_status()
    return r


def _wikidata_file(title: str, kind: str) -> str | None:
    """Commons file name of the article's official photo (P18) or logo (P154), or None."""
    r = _get(WIKIDATA, action="wbgetentities", sites="enwiki", titles=title, props="claims", normalize=1,
             format="json")
    for ent in r.json().get("entities", {}).values():
        claims = ent.get("claims", {}).get(PROPS[kind], [])
        # prefer the "preferred" rank (e.g. the current logo), then the first normal one
        claims.sort(key=lambda c: c.get("rank") != "preferred")
        for c in claims:
            v = c.get("mainsnak", {}).get("datavalue", {}).get("value")
            if isinstance(v, str):
                return v
    return None


def _commons_info(filename: str, width: int) -> dict | None:
    """URL + credit if `filename` is a freely licensed file on Commons, else None."""
    r = _get(COMMONS, action="query", titles=f"File:{filename}", prop="imageinfo", iiprop="url|extmetadata",
             iiurlwidth=width, format="json")
    for page in r.json().get("query", {}).get("pages", {}).values():
        if "missing" in page or not page.get("imageinfo"):
            return None  # not on Commons: a local (possibly non-free) Wikipedia file
        ii = page["imageinfo"][0]
        meta = ii.get("extmetadata", {})
        lic = _text(meta.get("LicenseShortName", {}).get("value", ""))
        if not free_license(lic):
            return None
        artist = _text(meta.get("Artist", {}).get("value", "")) or "Unknown author"
        return {"url": ii.get("thumburl") or ii["url"], "source": ii.get("descriptionurl", ""),
                "credit": f"{artist[:80]}, {lic}, via Wikimedia Commons"}
    return None


def commons_image(title: str, kind: str = "photo", width: int = 800) -> dict | None:
    """{"path", "credit", "source"} for a person's photo or a company's logo, or None. Cached."""
    title = (title or "").strip()
    if not title:
        return None
    CACHE.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(f"{title}|{kind}|{width}".encode()).hexdigest()[:16]
    meta_file = CACHE / f"{key}.json"
    if meta_file.exists():
        info = json.loads(meta_file.read_text(encoding="utf-8"))
        return info if info and Path(info["path"]).exists() else None
    info = None
    try:
        name = _wikidata_file(title, kind)
        found = _commons_info(name, width) if name else None
        if found:
            r = _get(found["url"])
            img = Image.open(BytesIO(r.content))
            path = CACHE / f"{key}.png"
            img.convert("RGBA").save(path)
            info = {"path": str(path), "credit": found["credit"], "source": found["source"], "title": title}
    except Exception as e:  # noqa: BLE001  (a missing picture never stops a video)
        print(f"  ! Wikimedia lookup for {title!r} failed: {e}")
        return None
    meta_file.write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
    print(f"  {kind} for {title!r}: {'found (' + info['credit'] + ')' if info else 'no free picture'}")
    return info
