"""Scraper cho Beta Cinemas (betacinemas.vn/lich-chieu.htm)."""

from __future__ import annotations

import logging
import re

import httpx
from bs4 import BeautifulSoup

from app.config import settings
from app.scrapers.base import (
    DEFAULT_HEADERS,
    ScrapeBatch,
    is_valid_movie_title,
    slugify_id,
    today_date_id,
)
from app.services.seat_service import build_deterministic_seat_map

logger = logging.getLogger(__name__)
BETA_SCHEDULE_URL = "https://www.betacinemas.vn/lich-chieu.htm"


def parse_beta_html(
    html: str,
    date_id: str | None = None,
    cinema_id: str = "beta-my-dinh",
    city: str = "HN",
) -> ScrapeBatch:
    batch = ScrapeBatch(source_name="beta")
    active_date_id = date_id or today_date_id()
    soup = BeautifulSoup(html, "lxml")

    for tag in soup.find_all(["header", "nav", "footer", "aside"]):
        tag.decompose()

    time_pattern = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
    duration_pattern = re.compile(r"(\d{2,3})\s*phút", re.IGNORECASE)
    film_href_pattern = re.compile(r"chi-tiet-phim|film|movie", re.IGNORECASE)
    seen_movies: set[str] = set()

    # Chỉ chọn đúng khối thẻ phim, bỏ qua .row chung chung dễ dính banner/header
    for card in soup.select(".film-info, .movie-item, .film-item, article"):
        if len(card.find_all(["h2", "h3", "h4"])) > 3:
            continue

        text = card.get_text(" ", strip=True)
        if len(text) < 15 or len(text) > 1200:
            continue

        has_film_link = bool(card.find("a", href=film_href_pattern))
        dur_match = duration_pattern.search(text)
        if not (has_film_link or dur_match):
            continue

        title_el = card.find(["h3", "h2", "h4"]) or card.find("a", href=film_href_pattern)
        title = title_el.get_text(" ", strip=True) if title_el else ""
        if not is_valid_movie_title(title):
            continue

        times = sorted(set(f"{h.zfill(2)}:{m}" for h, m in time_pattern.findall(text)))
        if not times:
            continue

        movie_id = f"mov-{slugify_id(title)}"
        if movie_id not in seen_movies:
            seen_movies.add(movie_id)
            img = card.find("img")
            poster = img.get("src") if img and img.get("src") else None
            batch.movies.append(
                (
                    {
                        "id": movie_id,
                        "title": title,
                        "originalTitle": title,
                        "posterUrl": poster,
                        "genres": ["Phim chiếu rạp"],
                        "durationMinutes": int(dur_match.group(1)) if dur_match else 115,
                        "ageRating": "T13",
                        "status": "NOW_SHOWING",
                        "source": "beta_live",
                    },
                    [city],
                )
            )

        for idx, start_time in enumerate(times[:8]):
            st_id = f"beta_{active_date_id}_{cinema_id}_{movie_id}_{start_time.replace(':', '')}"
            seat_map = build_deterministic_seat_map(st_id, room_name=f"Beta P{(idx % 6) + 1}", base_price=65000)
            batch.showtimes.append(
                {
                    "id": st_id,
                    "movieId": movie_id,
                    "cinemaId": cinema_id,
                    "chain": "Beta",
                    "city": city,
                    "dateId": active_date_id,
                    "startTime": start_time,
                    "format": "2D Phụ đề",
                    "roomName": seat_map.roomName,
                    "priceFromVnd": 65000,
                    "bookingUrl": BETA_SCHEDULE_URL,
                    "seatSummary": seat_map.summary.model_dump(),
                    "initialSeatMap": seat_map.model_dump(),
                }
            )

    batch.live_success = bool(batch.showtimes)
    return batch


async def scrape_beta() -> ScrapeBatch:
    batch = ScrapeBatch(source_name="beta")
    try:
        try:
            async with httpx.AsyncClient(
                headers=DEFAULT_HEADERS,
                timeout=settings.http_timeout_seconds,
                follow_redirects=True,
            ) as client:
                resp = await client.get(BETA_SCHEDULE_URL)
                resp.raise_for_status()
                batch = parse_beta_html(resp.text)
                if batch.live_success:
                    return batch
        except Exception as exc:
            logger.info("Beta httpx blocked/failed (%s) -> trying Playwright Chromium", exc)

        if settings.enable_browser_scraping:
            from app.scrapers.browser import fetch_rendered_page

            rendered = await fetch_rendered_page(
                BETA_SCHEDULE_URL,
                wait_selector=".film-info, .movie-item, a[href*='chi-tiet-phim']",
                settle_ms=settings.browser_settle_ms,
            )
            batch = parse_beta_html(rendered.html)
        return batch
    except Exception as exc:
        logger.warning("Beta Cinemas live scrape failed: %s", exc)
        batch.error = str(exc)
        return batch
