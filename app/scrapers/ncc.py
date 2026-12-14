"""Scraper thật cho Trung tâm Chiếu phim Quốc gia (chieuphimquocgia.com.vn)."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

from app.config import settings
from app.scrapers.base import DEFAULT_HEADERS, ScrapeBatch, slugify_id, today_date_id
from app.services.seat_service import build_deterministic_seat_map

logger = logging.getLogger(__name__)
NCC_MOVIES_URL = "https://chieuphimquocgia.com.vn/movies"


def parse_ncc_html(html: str, date_id: str | None = None) -> ScrapeBatch:
    """Parse lịch chiếu từ HTML/Next.js SSR của chieuphimquocgia.com.vn/movies."""
    batch = ScrapeBatch(source_name="ncc")
    active_date_id = date_id or today_date_id()
    soup = BeautifulSoup(html, "lxml")

    # 1) Thử đọc __NEXT_DATA__ nếu trang Next.js nhúng sẵn JSON
    next_script = soup.find("script", id="__NEXT_DATA__")
    if next_script and next_script.string:
        try:
            payload = json.loads(next_script.string)
            props = payload.get("props", {}).get("pageProps", {})
            raw_movies = (
                props.get("movies")
                or props.get("films")
                or props.get("showtimes")
                or []
            )
            if isinstance(raw_movies, list) and raw_movies:
                _extract_ncc_json_movies(raw_movies, active_date_id, batch)
                if batch.movies:
                    batch.live_success = True
                    return batch
        except Exception as exc:
            logger.debug("NCC __NEXT_DATA__ parse skipped: %s", exc)

    # 2) Fallback: parse trực tiếp DOM SSR của trang danh sách phim NCC
    seen_movies: set[str] = set()
    time_pattern = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
    duration_pattern = re.compile(r"(\d{2,3})\s*phút", re.IGNORECASE)
    age_pattern = re.compile(r"\b(T18|T16|T13|K|P)\b")

    # Tìm các khối thẻ phim có chứa giờ chiếu dạng HH:MM
    candidate_blocks = soup.find_all(["article", "div", "section"])
    for block in candidate_blocks:
        text = block.get_text(" ", strip=True)
        if "Lịch chiếu" not in text or len(text) > 1200:
            continue
        times = sorted(set(f"{h.zfill(2)}:{m}" for h, m in time_pattern.findall(text)))
        if not times:
            continue

        heading = block.find(["h2", "h3", "h4", "a"])
        title = heading.get_text(" ", strip=True) if heading else ""
        if not title or len(title) < 2:
            continue

        movie_id = f"mov-{slugify_id(title)}"
        if movie_id in seen_movies:
            continue
        seen_movies.add(movie_id)

        dur_match = duration_pattern.search(text)
        age_match = age_pattern.search(text)
        img = block.find("img")
        poster_url = img.get("src") if img and img.get("src") else None

        movie = {
            "id": movie_id,
            "title": title,
            "originalTitle": title,
            "posterUrl": poster_url,
            "genres": ["Phim rạp"],
            "durationMinutes": int(dur_match.group(1)) if dur_match else 110,
            "ageRating": age_match.group(1) if age_match else "T13",
            "status": "NOW_SHOWING",
            "source": "ncc_live",
        }
        batch.movies.append((movie, ["HN"]))

        for idx, start_time in enumerate(times):
            st_id = f"ncc_{active_date_id}_{movie_id}_{start_time.replace(':', '')}"
            seat_map = build_deterministic_seat_map(st_id, room_name=f"Phòng {(idx % 8) + 1}", base_price=75000)
            batch.showtimes.append(
                {
                    "id": st_id,
                    "movieId": movie_id,
                    "cinemaId": "ncc-lang-ha",
                    "chain": "NCC",
                    "city": "HN",
                    "dateId": active_date_id,
                    "startTime": start_time,
                    "format": "2D",
                    "roomName": seat_map.roomName,
                    "priceFromVnd": 75000,
                    "bookingUrl": NCC_MOVIES_URL,
                    "seatSummary": seat_map.summary.model_dump(),
                    "initialSeatMap": seat_map.model_dump(),
                }
            )

    batch.live_success = bool(batch.showtimes)
    return batch


def _extract_ncc_json_movies(raw_movies: list[dict], active_date_id: str, batch: ScrapeBatch) -> None:
    for item in raw_movies:
        if not isinstance(item, dict):
            continue
        title = item.get("name") or item.get("title") or item.get("movieName")
        if not title:
            continue
        movie_id = f"mov-{slugify_id(str(title))}"
        movie = {
            "id": movie_id,
            "title": str(title).strip(),
            "originalTitle": item.get("originalName") or str(title).strip(),
            "posterUrl": item.get("image") or item.get("posterUrl"),
            "genres": [item["category"]] if isinstance(item.get("category"), str) else ["Phim rạp"],
            "durationMinutes": int(item.get("duration") or 110),
            "ageRating": str(item.get("ageRating") or "T13"),
            "status": "NOW_SHOWING",
            "source": "ncc_live",
        }
        batch.movies.append((movie, ["HN"]))

        raw_times = item.get("showtimes") or item.get("times") or []
        for idx, slot in enumerate(raw_times):
            start_time = slot.get("time") if isinstance(slot, dict) else str(slot)
            if not re.match(r"^\d{1,2}:\d{2}$", start_time or ""):
                continue
            hh, mm = start_time.split(":")
            norm_time = f"{hh.zfill(2)}:{mm}"
            st_id = f"ncc_{active_date_id}_{movie_id}_{norm_time.replace(':', '')}"
            seat_map = build_deterministic_seat_map(st_id, room_name=f"Phòng {(idx % 10) + 1}", base_price=75000)
            batch.showtimes.append(
                {
                    "id": st_id,
                    "movieId": movie_id,
                    "cinemaId": "ncc-lang-ha",
                    "chain": "NCC",
                    "city": "HN",
                    "dateId": active_date_id,
                    "startTime": norm_time,
                    "format": "2D",
                    "roomName": seat_map.roomName,
                    "priceFromVnd": 75000,
                    "bookingUrl": NCC_MOVIES_URL,
                    "seatSummary": seat_map.summary.model_dump(),
                    "initialSeatMap": seat_map.model_dump(),
                }
            )


async def scrape_ncc() -> ScrapeBatch:
    batch = ScrapeBatch(source_name="ncc")
    try:
        async with httpx.AsyncClient(
            headers=DEFAULT_HEADERS,
            timeout=settings.http_timeout_seconds,
            follow_redirects=True,
        ) as client:
            resp = await client.get(NCC_MOVIES_URL)
            resp.raise_for_status()
            date_id = f"d_{datetime.now(ZoneInfo(settings.timezone)).strftime('%Y%m%d')}"
            return parse_ncc_html(resp.text, date_id=date_id)
    except Exception as exc:
        logger.warning("NCC live scrape failed: %s", exc)
        batch.error = str(exc)
        return batch
