"""Daily NSE market data via yfinance (free). Feeds 'stock of the day' style Shorts."""
import pandas as pd
import yfinance as yf

from ytauto.runtime import retry


def download_daily(tickers: list[str], period: str) -> dict[str, pd.DataFrame]:
    """Daily OHLCV per Yahoo ticker.

    Yahoo sometimes leaves the latest daily candle blank (NaN) for hours after the close. When that
    happens, the missing session is rebuilt from its 5-minute bars so a real trading day is never
    mistaken for a holiday. (Rebuilt closes can differ from NSE's official close by a few tenths of
    a percent: NSE's close is a 30-minute weighted average.)
    """
    df = yf.download(tickers, period=period, interval="1d", group_by="ticker",
                     auto_adjust=True, progress=False, threads=True)
    out = {}
    for tk in tickers:
        try:
            d = df[tk].dropna(subset=["Close"])
        except KeyError:
            continue
        if len(d):
            out[tk] = d[["Open", "High", "Low", "Close", "Volume"]]

    try:
        intra = yf.download(tickers, period="1d", interval="5m", group_by="ticker",
                            auto_adjust=True, progress=False, threads=True)
    except Exception as e:  # noqa: BLE001 - the daily data alone is still usable
        print(f"  ! intraday fallback unavailable: {e}")
        return out
    patched = 0
    for tk, d in out.items():
        try:
            bars = intra[tk].dropna(subset=["Close"])
        except KeyError:
            continue
        if bars.empty:
            continue
        day = bars.index[-1].date()
        if d.index[-1].date() >= day:
            continue
        row = pd.DataFrame({"Open": [bars["Open"].iloc[0]], "High": [bars["High"].max()],
                            "Low": [bars["Low"].min()], "Close": [bars["Close"].iloc[-1]],
                            "Volume": [bars["Volume"].sum()]}, index=pd.DatetimeIndex([pd.Timestamp(day)]))
        out[tk] = pd.concat([d, row])
        patched += 1
    if patched:
        print(f"  (rebuilt latest session from intraday bars for {patched} tickers: Yahoo daily candle not ready)")
    return out


def fetch_history(symbols: list[str], period: str = "3mo") -> dict[str, pd.DataFrame]:
    """Daily OHLCV per NSE symbol (without the .NS suffix)."""
    return retry(_fetch_history, symbols, period, what="NSE price download")


def _fetch_history(symbols: list[str], period: str) -> dict[str, pd.DataFrame]:
    data = download_daily([f"{s}.NS" for s in symbols], period)
    out = {s: data[f"{s}.NS"] for s in symbols if len(data.get(f"{s}.NS", [])) >= 3}
    if len(out) < len(symbols) // 2:  # yfinance returns empty frames instead of raising when rate-limited
        raise RuntimeError(f"only {len(out)}/{len(symbols)} symbols returned data")
    return out


def stock_stats(sym: str, d: pd.DataFrame) -> dict:
    close, prev = float(d["Close"].iloc[-1]), float(d["Close"].iloc[-2])
    avg_vol = d["Volume"].iloc[-21:-1].mean()
    vol_ratio = float(d["Volume"].iloc[-1] / avg_vol) if avg_vol and not pd.isna(avg_vol) else 0.0
    return {"symbol": sym, "close": round(close, 2), "pct_change": round((close / prev - 1) * 100, 2),
            "vol_ratio": round(vol_ratio, 2), "date": d.index[-1].date().isoformat()}


def movers_from(history: dict[str, pd.DataFrame], top_n: int = 5) -> list[dict]:
    stats = [stock_stats(s, d) for s, d in history.items()]
    gainers = sorted(stats, key=lambda s: s["pct_change"], reverse=True)[:top_n]
    losers = sorted(stats, key=lambda s: s["pct_change"])[:top_n]
    volume = sorted(stats, key=lambda s: s["vol_ratio"], reverse=True)[:top_n]
    return ([{**s, "kind": "gainer"} for s in gainers]
            + [{**s, "kind": "loser"} for s in losers]
            + [{**s, "kind": "volume_spike"} for s in volume])


def market_movers(symbols, top_n: int = 5) -> list[dict]:
    return movers_from(fetch_history(list(symbols)), top_n)
