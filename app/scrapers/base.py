from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import settings

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json,*/*;q=0.8",
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
}


def slugify_id(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", normalized.lower()).strip("-")
    return slug[:64] or "unknown"


def today_date_id() -> str:
    now = datetime.now(ZoneInfo(settings.timezone))
    return f"d_{now.strftime('%Y%m%d')}"


def format_date_id(dt: datetime) -> str:
    return f"d_{dt.strftime('%Y%m%d')}"


@dataclass
class ScrapeBatch:
    source_name: str
    movies: list[tuple[dict, list[str]]] = field(default_factory=list)
    showtimes: list[dict] = field(default_factory=list)
    live_success: bool = False
    error: str | None = None
