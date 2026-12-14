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

NOISE_TITLES = {
    "trang chủ",
    "lịch chiếu",
    "phim đang chiếu",
    "phim sắp chiếu",
    "tin tức",
    "khuyến mãi",
    "giá vé",
    "đăng nhập",
    "đăng ký",
    "giới thiệu",
    "liên hệ",
    "chính sách",
    "chi tiết",
    "chi tiết nội dung",
    "xem thêm",
    "xem trailer",
    "đặt vé",
    "mua vé",
    "hỏi đáp",
    "rạp chiếu",
    "hệ thống rạp",
    "thành viên",
    "liên hoan phim",
    "suất chiếu đặc biệt",
}


def is_valid_movie_title(title: str | None) -> bool:
    if not title:
        return False
    cleaned = re.sub(r"\s+", " ", title).strip()
    if len(cleaned) < 2 or len(cleaned) > 110:
        return False
    lowered = cleaned.lower()
    if lowered in NOISE_TITLES:
        return False
    if any(lowered.startswith(prefix) for prefix in ("xem ", "đặt vé", "mua vé", "lịch chiếu ")):
        return False
    # Loại bỏ chuỗi chỉ toàn số hoặc giờ chiếu (VD: "19:30", "2026")
    if re.fullmatch(r"[\d:\s./-]+", cleaned):
        return False
    return True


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
