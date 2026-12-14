"""Scraper cho Beta Cinemas (betacinemas.vn/lich-chieu.htm)."""

from __future__ import annotations

import logging
import re

import httpx
from bs4 import BeautifulSoup

from app.config import settings
from app.scrapers.base import DEFAULT_HEADERS, ScrapeBatch, slugify_id, today_date_id
from app.services.seat_service import build_deterministic_seat_map

logger = logging.getLogger(__name__)
BETA_SCHEDULE_URL = "https://www.betacinemas.vn/lich-chieu.htm"


def parse_beta_html(html: str, date_id: str | None = None, cinema_id: str = "beta-my-dinh", city: str = "HN") -> ScrapeBatch:
    batch = ScrapeBatch(source_name="beta")
    active_date_id = date_id or today_date_id()
    soup = BeautifulSoup(html, "lxml")

    time_pattern = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
    seen_movies: set[str] = set()

    for card in soup.select(".row, .film-info, .movie-item, article"):
        title_el = card.find(["h3", "h2", "h4"])
        if not title_el:
            continue
        title = title_el.get_text(" ", strip=True)
        if not title or len(title) < 2 or len(title) > 120:
            continue

        text = card.get_text(" ", strip=True)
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
                        "durationMinutes": 115,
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
        async with httpx.AsyncClient(
            headers=DEFAULT_HEADERS,
            timeout=settings.http_timeout_seconds,
            follow_redirects=True,
        ) as client:
            resp = await client.get(BETA_SCHEDULE_URL)
            resp.raise_for_status()
            return parse_beta_html(resp.text)
    except Exception as exc:
        logger.warning("Beta Cinemas live scrape failed: %s", exc)
        batch.error = str(exc)
        return batch
