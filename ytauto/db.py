import sqlite3
from datetime import datetime, timezone

from ytauto.config import DATA_DIR, DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    api_units INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS videos (
    run_id INTEGER, video_id TEXT, source TEXT, keyword TEXT,
    title TEXT, channel_id TEXT, channel_title TEXT, published_at TEXT,
    duration_s INTEGER, is_short INTEGER,
    views INTEGER, likes INTEGER, comments INTEGER, subs INTEGER,
    outlier REAL, velocity REAL, score REAL,
    PRIMARY KEY (run_id, video_id, source, keyword)
);
CREATE TABLE IF NOT EXISTS market_movers (
    run_id INTEGER, symbol TEXT, kind TEXT, close REAL, pct_change REAL, vol_ratio REAL
);
CREATE TABLE IF NOT EXISTS trend_queries (
    run_id INTEGER, seed TEXT, query TEXT, value TEXT
);
"""


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def start_run(conn) -> int:
    cur = conn.execute("INSERT INTO runs (started_at) VALUES (?)", (datetime.now(timezone.utc).isoformat(),))
    conn.commit()
    return cur.lastrowid


def finish_run(conn, run_id: int, api_units: int) -> None:
    conn.execute("UPDATE runs SET api_units = ? WHERE id = ?", (api_units, run_id))
    conn.commit()


def save_videos(conn, run_id: int, rows: list[dict]) -> None:
    conn.executemany(
        """INSERT OR REPLACE INTO videos VALUES
           (:run_id, :video_id, :source, :keyword, :title, :channel_id, :channel_title, :published_at,
            :duration_s, :is_short, :views, :likes, :comments, :subs, :outlier, :velocity, :score)""",
        [{**r, "run_id": run_id} for r in rows],
    )
    conn.commit()


def save_market(conn, run_id: int, rows: list[dict]) -> None:
    conn.executemany(
        "INSERT INTO market_movers VALUES (:run_id, :symbol, :kind, :close, :pct_change, :vol_ratio)",
        [{**r, "run_id": run_id} for r in rows],
    )
    conn.commit()


def save_trends(conn, run_id: int, rows: list[dict]) -> None:
    conn.executemany(
        "INSERT INTO trend_queries VALUES (:run_id, :seed, :query, :value)",
        [{**r, "run_id": run_id} for r in rows],
    )
    conn.commit()
