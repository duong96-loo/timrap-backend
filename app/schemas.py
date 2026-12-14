from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


CityCode = Literal["HN", "HCMC", "DN", "ALL"]


class MovieItem(BaseModel):
    id: str
    title: str
    originalTitle: str | None = None
    posterUrl: str | None = None
    genres: list[str] = Field(default_factory=list)
    durationMinutes: int = 100
    ageRating: str = "P"
    releaseDate: str | None = None
    status: Literal["NOW_SHOWING", "COMING_SOON"] = "NOW_SHOWING"
    rating: float | None = None
    synopsis: str | None = None
    source: str = "aggregated"


class CinemaItem(BaseModel):
    id: str
    chain: str
    name: str
    city: str
    address: str
    lat: float
    lng: float
    bookingUrl: str
    deepLinkUrl: str | None = None
    logoUrl: str | None = None


class SeatCell(BaseModel):
    seatId: str
    row: str
    col: int
    seatType: Literal["STANDARD", "VIP", "COUPLE", "AISLE"] = "STANDARD"
    status: Literal["AVAILABLE", "OCCUPIED", "BLOCKED", "EMPTY"] = "AVAILABLE"
    priceVnd: int = 85000


class SeatMapSummary(BaseModel):
    totalSeats: int
    availableSeats: int
    occupancyRate: float
    maxAdjacentAvailable: int
    badgeColor: Literal["GREEN", "YELLOW", "RED"]


class SeatMapPayload(BaseModel):
    showtimeId: str
    roomName: str
    rows: int
    cols: int
    summary: SeatMapSummary
    seats: list[SeatCell]
    updatedAt: str
    source: Literal["live_scrape", "cached_snapshot", "estimated_layout"] = "estimated_layout"


class ShowtimeItem(BaseModel):
    id: str
    movieId: str
    cinemaId: str
    chain: str
    city: str
    dateId: str = Field(..., description="Định dạng d_YYYYMMDD, ví dụ d_20261213")
    startTime: str = Field(..., description="Giờ chiếu HH:MM theo giờ Việt Nam")
    endTime: str | None = None
    format: str = "2D Phụ đề"
    roomName: str = "Phòng 1"
    priceFromVnd: int = 80000
    bookingUrl: str
    seatSummary: SeatMapSummary
    initialSeatMap: SeatMapPayload | None = None


class ApiMeta(BaseModel):
    city: str
    count: int
    dataSource: str
    lastSyncedAt: str | None = None


class MoviesResponse(BaseModel):
    meta: ApiMeta
    data: list[MovieItem]


class CinemasResponse(BaseModel):
    meta: ApiMeta
    data: list[CinemaItem]


class ShowtimesResponse(BaseModel):
    meta: ApiMeta
    data: list[ShowtimeItem]


class SeatMapResponse(BaseModel):
    meta: ApiMeta
    data: SeatMapPayload


class SyncStatusResponse(BaseModel):
    status: str
    syncedAt: str
    sources: dict[str, dict[str, int | str]]
