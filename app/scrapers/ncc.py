"""Scraper thật cho Trung tâm Chiếu phim Quốc gia (chieuphimquocgia.com.vn) — cả Đang chiếu & Sắp chiếu."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime
from zoneinfo import ZoneInfo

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
NCC_HOME_URL = "https://chieuphimquocgia.com.vn/"
NCC_MOVIES_URL = "https://chieuphimquocgia.com.vn/movies"


def parse_ncc_home_html(html: str) -> list[tuple[dict, list[str]]]:
    """Parse toàn bộ phim Đang chiếu + Sắp chiếu từ trang chủ chieuphimquocgia.com.vn."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(["header", "nav", "footer", "aside"]):
        tag.decompose()

    results: list[tuple[dict, list[str]]] = []
    seen_ids: set[str] = set()
    movie_href_pattern = re.compile(r"/movies/\d+")
    age_pattern = re.compile(r"\b(T18|T16|T13|C18|C16|C13|K|P)\b")
    date_pattern = re.compile(r"\b(\d{2}/\d{2}/\d{4})\b")

    # Thử đọc __NEXT_DATA__ trước nếu có
    next_script = soup.find("script", id="__NEXT_DATA__")
    if next_script and next_script.string:
        try:
            payload = json.loads(next_script.string)
            props = payload.get("props", {}).get("pageProps", {})
            for key, status in [
                ("nowShowing", "NOW_SHOWING"),
                ("moviesShowing", "NOW_SHOWING"),
                ("comingSoon", "COMING_SOON"),
                ("moviesComing", "COMING_SOON"),
                ("upcomingMovies", "COMING_SOON"),
            ]:
                arr = props.get(key)
                if isinstance(arr, list):
                    for item in arr:
                        if not isinstance(item, dict):
                            continue
                        raw_title = item.get("name") or item.get("title") or item.get("movieName")
                        if not is_valid_movie_title(str(raw_title) if raw_title else None):
                            continue
                        title = str(raw_title).strip()
                        movie_id = f"mov-{slugify_id(title)}"
                        if movie_id in seen_ids:
                            continue
                        seen_ids.add(movie_id)
                        results.append(
                            (
                                {
                                    "id": movie_id,
                                    "title": title,
                                    "originalTitle": item.get("originalName") or title,
                                    "posterUrl": item.get("image") or item.get("posterUrl"),
                                    "genres": [item["category"]] if isinstance(item.get("category"), str) else ["Phim rạp"],
                                    "durationMinutes": int(item.get("duration") or 120),
                                    "ageRating": str(item.get("ageRating") or "T13"),
                                    "releaseDate": item.get("releaseDate"),
                                    "status": status,
                                    "source": "ncc_live",
                                },
                                ["HN", "HCMC"],
                            )
                        )
        except Exception as exc:
            logger.debug("NCC home __NEXT_DATA__ skipped: %s", exc)

    # Quét DOM theo từng section (Phim đang chiếu / Phim sắp chiếu)
    for section in soup.find_all(["section", "div"]):
        heading = section.find(["h1", "h2", "h3"])
        if not heading:
            continue
        heading_text = heading.get_text(" ", strip=True).lower()
        if "sắp chiếu" in heading_text:
            section_status = "COMING_SOON"
        elif "đang chiếu" in heading_text:
            section_status = "NOW_SHOWING"
        else:
            continue

        # Tránh quét các wrapper quá to chứa cả 2 section
        if "đang chiếu" in heading_text and "sắp chiếu" in section.get_text(" ", strip=True).lower():
            if section.name == "div" and len(section.find_all(["h2", "h3"])) > 25:
                continue

        for link in section.find_all("a", href=movie_href_pattern):
            card = link.find_parent(["li", "article", "div"]) or link
            card_text = card.get_text(" ", strip=True)
            if len(card_text) > 500:
                card_text = link.get_text(" ", strip=True)

            title_el = card.find(["h3", "h4", "h2"]) or link
            title = title_el.get_text(" ", strip=True) if title_el else ""
            if not is_valid_movie_title(title):
                alt_title = link.get_text(" ", strip=True)
                if not is_valid_movie_title(alt_title):
                    continue
                title = alt_title

            movie_id = f"mov-{slugify_id(title)}"
            if movie_id in seen_ids:
                continue
            seen_ids.add(movie_id)

            age_match = age_pattern.search(card_text) or age_pattern.search(title)
            date_match = date_pattern.search(card_text)
            img = card.find("img")
            poster_url = img.get("src") if img and img.get("src") else None

            results.append(
                (
                    {
                        "id": movie_id,
                        "title": title,
                        "originalTitle": title,
                        "posterUrl": poster_url,
                        "genres": ["Phim rạp"],
                        "durationMinutes": 120,
                        "ageRating": age_match.group(1) if age_match else "T13",
                        "releaseDate": date_match.group(1) if date_match else None,
                        "status": section_status,
                        "source": "ncc_live",
                    },
                    ["HN", "HCMC"],
                )
            )

    return results


def parse_ncc_html(html: str, date_id: str | None = None) -> ScrapeBatch:
    """Parse lịch chiếu hôm nay từ HTML/Next.js SSR của chieuphimquocgia.com.vn/movies."""
    batch = ScrapeBatch(source_name="ncc")
    active_date_id = date_id or today_date_id()
    soup = BeautifulSoup(html, "lxml")

    next_script = soup.find("script", id="__NEXT_DATA__")
    if next_script and next_script.string:
        try:
            payload = json.loads(next_script.string)
            props = payload.get("props", {}).get("pageProps", {})
            raw_movies = props.get("movies") or props.get("films") or props.get("showtimes") or []
            if isinstance(raw_movies, list) and raw_movies:
                _extract_ncc_json_movies(raw_movies, active_date_id, batch)
                if batch.movies:
                    batch.live_success = True
                    return batch
        except Exception as exc:
            logger.debug("NCC __NEXT_DATA__ parse skipped: %s", exc)

    for tag in soup.find_all(["header", "nav", "footer", "aside"]):
        tag.decompose()

    seen_movies: set[str] = set()
    time_pattern = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
    duration_pattern = re.compile(r"(\d{2,3})\s*phút", re.IGNORECASE)
    age_pattern = re.compile(r"\b(T18|T16|T13|C18|C16|C13|K|P)\b")
    movie_href_pattern = re.compile(r"/movies/\d+")

    candidate_blocks = soup.find_all(["li", "article", "div", "section"])
    for block in candidate_blocks:
        if len(block.find_all(["h2", "h3", "h4"])) > 3:
            continue

        text = block.get_text(" ", strip=True)
        if len(text) < 15 or len(text) > 1000:
            continue

        has_movie_link = bool(block.find("a", href=movie_href_pattern))
        dur_match = duration_pattern.search(text)
        if not (has_movie_link or dur_match):
            continue

        times = sorted(set(f"{h.zfill(2)}:{m}" for h, m in time_pattern.findall(text)))
        if not times:
            continue

        title = ""
        for selector in [
            block.find(["h2", "h3", "h4"]),
            block.find("a", href=movie_href_pattern),
        ]:
            if selector:
                candidate = selector.get_text(" ", strip=True)
                if is_valid_movie_title(candidate):
                    title = candidate
                    break
        if not is_valid_movie_title(title):
            continue

        movie_id = f"mov-{slugify_id(title)}"
        if movie_id in seen_movies:
            continue
        seen_movies.add(movie_id)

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
        if not is_valid_movie_title(str(title) if title else None):
            continue
        title_clean = str(title).strip()
        movie_id = f"mov-{slugify_id(title_clean)}"
        movie = {
            "id": movie_id,
            "title": title_clean,
            "originalTitle": item.get("originalName") or title_clean,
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
            movies_resp, home_resp = await asyncio.gather(
                client.get(NCC_MOVIES_URL),
                client.get(NCC_HOME_URL),
                return_exceptions=True,
            )

            date_id = f"d_{datetime.now(ZoneInfo(settings.timezone)).strftime('%Y%m%d')}"
            if not isinstance(movies_resp, Exception) and movies_resp.status_code == 200:
                batch = parse_ncc_html(movies_resp.text, date_id=date_id)

            existing_ids = {m["id"] for m, _ in batch.movies}
            if not isinstance(home_resp, Exception) and home_resp.status_code == 200:
                home_movies = parse_ncc_home_html(home_resp.text)
                for movie, cities in home_movies:
                    if movie["id"] not in existing_ids:
                        existing_ids.add(movie["id"])
                        batch.movies.append((movie, cities))

            batch.live_success = bool(batch.movies or batch.showtimes)
            return batch
    except Exception as exc:
        logger.warning("NCC live scrape failed: %s", exc)
        batch.error = str(exc)
        return batch
