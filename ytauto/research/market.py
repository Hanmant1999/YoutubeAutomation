"""Daily NSE market data via yfinance (free). Feeds 'stock of the day' style Shorts."""
import pandas as pd
import yfinance as yf


def fetch_history(symbols: list[str], period: str = "3mo") -> dict[str, pd.DataFrame]:
    """Daily OHLCV per NSE symbol (without the .NS suffix)."""
    tickers = [f"{s}.NS" for s in symbols]
    df = yf.download(tickers, period=period, interval="1d", group_by="ticker",
                     auto_adjust=True, progress=False, threads=True)
    out = {}
    for sym, tk in zip(symbols, tickers):
        try:
            d = df[tk].dropna(subset=["Close"])
        except KeyError:
            continue
        if len(d) >= 3:
            out[sym] = d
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
