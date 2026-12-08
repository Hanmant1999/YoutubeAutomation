"""Google Trends rising queries via pytrends (unofficial, often rate-limited: failures are non-fatal)."""


def rising_queries(seeds: list[str], geo: str = "IN") -> list[dict]:
    try:
        from pytrends.request import TrendReq
        pt = TrendReq(hl="en-IN", tz=330, timeout=(10, 25))
        pt.build_payload(seeds[:5], timeframe="now 7-d", geo=geo)
        related = pt.related_queries()
    except Exception as e:  # noqa: BLE001 - Trends is a best-effort signal
        print(f"  ! Google Trends skipped: {type(e).__name__}: {e}")
        return []
    rows = []
    for seed, data in (related or {}).items():
        rising = (data or {}).get("rising")
        if rising is None:
            continue
        for _, r in rising.head(10).iterrows():
            rows.append({"seed": seed, "query": str(r["query"]), "value": str(r["value"])})
    return rows
