import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
REPORTS_DIR = DATA_DIR / "reports"
DB_PATH = DATA_DIR / "ytauto.db"

load_dotenv(ROOT / ".env")


def load_niche(path: Path | None = None) -> dict:
    path = path or ROOT / "config" / "niche.yaml"
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def youtube_api_key() -> str:
    key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not key:
        raise SystemExit("YOUTUBE_API_KEY is missing. Copy .env.example to .env and add your key (see README).")
    return key
