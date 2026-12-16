"""Bộ điều phối Cron Job: cào đa nguồn (tuần tự cho browser để tiết kiệm RAM) -> chuẩn hóa -> lưu SQLite."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.config import settings
from app.data.cinemas_catalog import CINEMAS_CATALOG
from app.database import (
    query_showtimes,
    replace_showtimes_for_source,
    set_sync_state,
    upsert_cinemas,
    upsert_movies,
)
from app.scrapers.base import ScrapeBatch, format_date_id
from app.scrapers.betacinemas import scrape_beta
from app.scrapers.browser import ScrapeContext
from app.scrapers.momo import scrape_momo
from app.scrapers.ncc import scrape_ncc
from app.services.seat_service import build_deterministic_seat_map

logger = logging.getLogger(__name__)


def _seed_fallback_data(now: datetime) -> tuple[list[tuple[dict, list[str]]], list[dict]]:
    movies = [
        (
            {
                "id": "mov-don-hang-ma-am",
                "title": "Đơn Hàng Ma Ám",
                "originalTitle": "Don Hang Ma Am",
                "posterUrl": "https://chieuphimquocgia.com.vn/movies",
                "genres": ["Kinh dị"],
                "durationMinutes": 99,
                "ageRating": "T18",
                "status": "NOW_SHOWING",
                "rating": 8.1,
                "source": "seed_fallback",
            },
            ["HN", "HCMC"],
        ),
        (
            {
                "id": "mov-con-mat-thu-ba",
                "title": "Con Mắt Thứ Ba",
                "originalTitle": "Con Mat Thu Ba",
                "posterUrl": "https://chieuphimquocgia.com.vn/movies",
                "genres": ["Kinh dị", "Tâm lý"],
                "durationMinutes": 125,
                "ageRating": "T18",
                "status": "NOW_SHOWING",
                "rating": 8.4,
                "source": "seed_fallback",
            },
            ["HN", "HCMC"],
        ),
    ]

    showtimes: list[dict] = []
    time_slots = ["19:00", "20:15", "21:30"]
    for day_offset in range(0, 2):
        date_id = format_date_id(now + timedelta(days=day_offset))
        for cinema in CINEMAS_CATALOG:
            base_price = 70000 if cinema["chain"] in ("NCC", "Beta") else 105000
            for m_idx, (movie, _) in enumerate(movies):
                slot = time_slots[(m_idx + day_offset) % len(time_slots)]
                st_id = f"seed_{date_id}_{cinema['id']}_{movie['id']}_{slot.replace(':', '')}"
                seat_map = build_deterministic_seat_map(
                    showtime_id=st_id,
                    room_name=f"Phòng {(m_idx % 5) + 1}",
                    base_price=base_price,
                )
                showtimes.append(
                    {
                        "id": st_id,
                        "movieId": movie["id"],
                        "cinemaId": cinema["id"],
                        "chain": cinema["chain"],
                        "city": cinema["city"],
                        "dateId": date_id,
                        "startTime": slot,
                        "format": "2D Phụ đề",
                        "roomName": seat_map.roomName,
                        "priceFromVnd": base_price,
                        "bookingUrl": cinema["bookingUrl"],
                        "seatSummary": seat_map.summary.model_dump(),
                        "initialSeatMap": seat_map.model_dump(),
                    }
                )
    return movies, showtimes


async def run_sync_job() -> dict:
    now = datetime.now(ZoneInfo(settings.timezone))
    now_iso = now.isoformat()

    upsert_cinemas(CINEMAS_CATALOG, now_iso)

    sources_report: dict[str, dict[str, int | str]] = {}
    any_live_success = False

    if settings.enable_live_scraping:
        ctx = ScrapeContext()
        runners = [("ncc", scrape_ncc), ("beta", scrape_beta), ("momo", scrape_momo)]

        async def _run_one(item) -> ScrapeBatch:
            name, fn = item
            if name != "ncc":
                await ctx.polite_pause(1.0, 2.2)
            return await fn()

        batches: list[ScrapeBatch] = await ctx.each(runners, _run_one)
        for batch in batches:
            if batch.movies:
                upsert_movies(batch.movies, now_iso)
            if batch.live_success and (batch.showtimes or batch.movies):
                any_live_success = True
                if batch.showtimes:
                    replace_showtimes_for_source(f"{batch.source_name}_", batch.showtimes, now_iso)
                sources_report[batch.source_name] = {
                    "status": "live_ok",
                    "movies": len(batch.movies),
                    "showtimes": len(batch.showtimes),
                }
            else:
                sources_report[batch.source_name] = {
                    "status": "fallback",
                    "error": batch.error or "empty_parse",
                    "movies": 0,
                    "showtimes": 0,
                }
    else:
        sources_report["live_scraping"] = {"status": "disabled"}

    if not any_live_success and not query_showtimes("ALL"):
        seed_movies, seed_showtimes = _seed_fallback_data(now)
        upsert_movies(seed_movies, now_iso)
        replace_showtimes_for_source("seed_", seed_showtimes, now_iso)
        sources_report["seed_fallback"] = {
            "status": "active",
            "movies": len(seed_movies),
            "showtimes": len(seed_showtimes),
        }

    state = {
        "dataSource": "live_scrape" if any_live_success else "seed_fallback",
        "sources": sources_report,
    }
    set_sync_state("last_sync", state, now_iso)
    logger.info("Sync completed: %s", state)
    return {"status": "ok", "syncedAt": now_iso, "sources": sources_report}
