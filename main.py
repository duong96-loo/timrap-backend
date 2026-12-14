from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import (
    get_showtime_by_id,
    get_sync_state,
    init_db,
    normalize_city,
    query_cinemas,
    query_movies,
    query_showtimes,
)
from app.schemas import (
    ApiMeta,
    CinemasResponse,
    MoviesResponse,
    SeatMapResponse,
    ShowtimesResponse,
    SyncStatusResponse,
)
from app.services.seat_service import get_live_or_cached_seat_map
from app.services.sync_service import run_sync_job

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler(timezone=settings.timezone)


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    asyncio.create_task(run_sync_job())
    scheduler.add_job(
        run_sync_job,
        trigger="interval",
        minutes=settings.scrape_interval_minutes,
        id="cinema_sync_cron",
        replace_existing=True,
    )
    scheduler.start()
    logger.info("APScheduler started (every %s minutes)", settings.scrape_interval_minutes)
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan,
)

origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _build_meta(city: str, count: int) -> ApiMeta:
    sync_state = get_sync_state("last_sync") or {}
    return ApiMeta(
        city=normalize_city(city),
        count=count,
        dataSource=sync_state.get("dataSource", "initializing"),
        lastSyncedAt=sync_state.get("updatedAt"),
    )


@app.get("/")
async def root():
    return {"status": "ok", "service": settings.app_name, "docs": "/docs"}


@app.get("/health")
async def health():
    sync_state = get_sync_state("last_sync")
    return {
        "status": "ok",
        "service": settings.app_name,
        "lastSync": sync_state,
    }


@app.get("/v1/movies", response_model=MoviesResponse)
async def list_movies(city: str = Query(default="HCMC", description="Mã thành phố: HN, HANOI, HCMC hoặc ALL")):
    items = query_movies(city)
    return MoviesResponse(meta=_build_meta(city, len(items)), data=items)


@app.get("/v1/cinemas", response_model=CinemasResponse)
async def list_cinemas(city: str = Query(default="HCMC", description="Mã thành phố: HN, HANOI, HCMC hoặc ALL")):
    items = query_cinemas(city)
    return CinemasResponse(meta=_build_meta(city, len(items)), data=items)


@app.get("/v1/showtimes", response_model=ShowtimesResponse)
async def list_showtimes(
    city: str = Query(default="HCMC", description="Mã thành phố: HN, HANOI, HCMC hoặc ALL"),
    dateId: str | None = Query(default=None, description="Định dạng d_YYYYMMDD, VD d_20261214"),
    date: str | None = Query(default=None, description="Alias của dateId"),
    movieId: str | None = Query(default=None),
    cinemaId: str | None = Query(default=None),
    includeSeatMap: bool = Query(default=True, description="Trả kèm sơ đồ ghế ban đầu"),
):
    effective_date = dateId or date
    items = query_showtimes(city=city, date_id=effective_date, movie_id=movieId, cinema_id=cinemaId)
    if not includeSeatMap:
        for item in items:
            item["initialSeatMap"] = None
    return ShowtimesResponse(meta=_build_meta(city, len(items)), data=items)


@app.get("/v1/showtimes/{showtime_id}/seats", response_model=SeatMapResponse)
async def get_showtime_seats(showtime_id: str):
    showtime = get_showtime_by_id(showtime_id)
    if not showtime:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy suất chiếu: {showtime_id}")

    seat_map = await get_live_or_cached_seat_map(
        showtime_id=showtime_id,
        room_name=showtime.get("roomName", "Phòng 1"),
        base_price=int(showtime.get("priceFromVnd", 85000)),
    )
    return SeatMapResponse(
        meta=_build_meta(showtime.get("city", "ALL"), seat_map.summary.availableSeats),
        data=seat_map,
    )


@app.post("/v1/admin/sync", response_model=SyncStatusResponse)
async def trigger_manual_sync(x_api_key: str | None = Header(default=None)):
    """Endpoint cho phép Google Cloud Scheduler / cron ngoài gọi ép đồng bộ ngay lập tức."""
    if settings.sync_api_key and x_api_key != settings.sync_api_key:
        raise HTTPException(status_code=401, detail="Invalid X-API-Key")
    result = await run_sync_job()
    return SyncStatusResponse(**result)
