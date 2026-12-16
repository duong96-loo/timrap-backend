"""Scraper danh mục phim sắp chiếu / đang chiếu từ MoMo Cinema (không bịa suất chiếu giả)."""

from __future__ import annotations

import json
import logging

import httpx
from bs4 import BeautifulSoup

from app.config import settings
from app.scrapers.base import DEFAULT_HEADERS, ScrapeBatch, is_valid_movie_title, slugify_id

logger = logging.getLogger(__name__)
MOMO_CINEMA_URL = "https://www.momo.vn/cinema/lich-chieu"


def parse_momo_html(html: str) -> ScrapeBatch:
    batch = ScrapeBatch(source_name="momo")
    soup = BeautifulSoup(html, "lxml")

    next_script = soup.find("script", id="__NEXT_DATA__")
    if not next_script or not next_script.string:
        return batch

    try:
        data = json.loads(next_script.string)
    except Exception as exc:
        logger.debug("MoMo __NEXT_DATA__ JSON error: %s", exc)
        return batch

    page_props = data.get("props", {}).get("pageProps", {})
    found_movies = _find_movie_dicts(page_props)
    seen: set[str] = set()

    for raw in found_movies:
        title = raw.get("Title") or raw.get("title") or raw.get("MovieName")
        if not is_valid_movie_title(title if isinstance(title, str) else None):
            continue
        title_clean = str(title).strip()
        movie_id = f"mov-{slugify_id(title_clean)}"
        if movie_id in seen:
            continue
        seen.add(movie_id)

        # MoMo SSR /cinema/lich-chieu chỉ nhúng danh sách Phim sắp chiếu (không có giờ chiếu thật)
        movie = {
            "id": movie_id,
            "title": title_clean,
            "originalTitle": raw.get("OriginalTitle") or title_clean,
            "posterUrl": raw.get("GraphicUrl") or raw.get("BannerUrl") or raw.get("posterUrl"),
            "genres": [g.strip() for g in str(raw.get("CategoryName") or "Phim rạp").split(",") if g.strip()],
            "durationMinutes": int(raw.get("Duration") or 110),
            "ageRating": str(raw.get("ApiRating") or "T13"),
            "rating": float(raw["TotalRating"]) if raw.get("TotalRating") else None,
            "status": "COMING_SOON",
            "source": "momo_live",
        }
        batch.movies.append((movie, ["HN", "HCMC"]))

    batch.live_success = bool(batch.movies)
    return batch


def _find_movie_dicts(node: object, depth: int = 0) -> list[dict]:
    if depth > 6:
        return []
    found: list[dict] = []
    if isinstance(node, list):
        for item in node:
            if isinstance(item, dict):
                has_title = any(isinstance(item.get(k), str) for k in ("Title", "MovieName"))
                has_movie_meta = any(k in item for k in ("Duration", "ApiRating", "GraphicUrl", "CategoryName"))
                if has_title and has_movie_meta:
                    found.append(item)
                    continue
            found.extend(_find_movie_dicts(item, depth + 1))
    elif isinstance(node, dict):
        for val in node.values():
            found.extend(_find_movie_dicts(val, depth + 1))
    return found


async def scrape_momo() -> ScrapeBatch:
    batch = ScrapeBatch(source_name="momo")
    try:
        async with httpx.AsyncClient(
            headers=DEFAULT_HEADERS,
            timeout=settings.http_timeout_seconds,
            follow_redirects=True,
        ) as client:
            resp = await client.get(MOMO_CINEMA_URL)
            resp.raise_for_status()
            return parse_momo_html(resp.text)
    except Exception as exc:
        logger.warning("MoMo live scrape failed: %s", exc)
        batch.error = str(exc)
        return batch
