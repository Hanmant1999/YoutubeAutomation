"""What the channel already covered, so trends that stay up for days don't become the same video again.

The memory is YouTube itself (the channel's uploads with dates and views), so it also works on GitHub's
servers, where nothing is kept between runs.

A candidate topic on a subject (a company, gold/silver, one IPO, one event) we already covered is:
- dropped if our last video on it is newer than `topic_cooldown_hours`
- dropped if it is inside `topic_memory_days` and the editor names nothing new that happened since
"""
import re

_BULLION = re.compile(r"\b(gold|silver|bullion|sgb)\b|सोना|सोने|चांदी|चाँदी", re.I)
# Words too general to identify one subject
_GENERIC = set("""share shares stock stocks market markets price prices rate rates news today india indian nifty sensex
bank banks ipo ipos gmp group limited ltd the and for new results result quarter update week weekly fund funds
company companies sector trade deal crash rally fall rise investor investors nse bse psu tata adani listing""".split())


def _names(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9&-]{2,}", text.lower()) if w not in _GENERIC}


def same_subject(subject: str, title: str) -> bool:
    if _BULLION.search(subject):
        return bool(_BULLION.search(title))
    return bool(_names(subject) & _names(re.sub(r"#\S+", " ", title)))


def last_covered(topic: dict, recent: list[dict]) -> dict | None:
    """Our newest video on this topic's subject: matched by name, or pointed out by the editor."""
    subject = str(topic.get("subject") or topic.get("search_phrase") or "")
    ids = {int(i) for i in topic.get("covered_before") or [] if str(i).isdigit()}
    hits = [r for i, r in enumerate(recent, start=1) if i in ids or same_subject(subject, r["title"])]
    return min(hits, key=lambda r: r["hours_ago"]) if hits else None


def choose(candidates: list[dict], recent: list[dict], n: int, cooldown_hours: float) -> list[dict]:
    """The best n candidates (they come ranked) that are not repeats, each on its own subject."""
    out: list[dict] = []
    for t in candidates:
        name = t.get("subject") or t.get("topic")
        old = last_covered(t, recent)
        if old and old["hours_ago"] < cooldown_hours:
            print(f"  - skip '{name}': covered {old['hours_ago']:.0f}h ago ({old['title'][:60]})")
        elif old and not str(t.get("whats_new") or "").strip():
            print(f"  - skip '{name}': nothing new since {old['title'][:60]}")
        elif any(same_subject(str(name), str(o.get("subject") or o.get("topic"))) for o in out):
            print(f"  - skip '{name}': already picked in this run")
        else:
            out.append(t)
        if len(out) == n:
            break
    return out


def as_text(recent: list[dict]) -> str:
    """Numbered, newest first. Views show the editor what our own audience likes."""
    return "\n".join(f"{i}. [{r['hours_ago']:.0f}h ago, {r['views']} views] {r['title'][:100]}"
                     for i, r in enumerate(recent, start=1)) or "(none)"
