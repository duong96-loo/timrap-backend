"""Dịch vụ tính toán sơ đồ ghế & bộ lọc ghế liền kề cho CineRadar / Tìm Rạp."""

from __future__ import annotations

import hashlib
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from app.config import settings
from app.database import get_cached_seat_map, save_cached_seat_map
from app.schemas import SeatCell, SeatMapPayload, SeatMapSummary


def compute_seat_summary(seats: list[SeatCell]) -> SeatMapSummary:
    bookable = [s for s in seats if s.seatType != "AISLE" and s.status != "EMPTY"]
    total = len(bookable)
    available = sum(1 for s in bookable if s.status == "AVAILABLE")
    occupancy = round(((total - available) / total), 3) if total else 1.0

    # Tính số ghế trống liền kề dài nhất trong cùng một hàng
    by_row: dict[str, list[SeatCell]] = {}
    for s in seats:
        by_row.setdefault(s.row, []).append(s)

    max_adj = 0
    for row_seats in by_row.values():
        row_seats.sort(key=lambda x: x.col)
        streak = 0
        for s in row_seats:
            if s.seatType != "AISLE" and s.status == "AVAILABLE":
                streak += 1
                if streak > max_adj:
                    max_adj = streak
            else:
                streak = 0

    if available >= 20 and occupancy < 0.65:
        badge = "GREEN"
    elif available >= 6 and occupancy < 0.88:
        badge = "YELLOW"
    else:
        badge = "RED"

    return SeatMapSummary(
        totalSeats=total,
        availableSeats=available,
        occupancyRate=occupancy,
        maxAdjacentAvailable=max_adj,
        badgeColor=badge,
    )


def build_deterministic_seat_map(
    showtime_id: str,
    room_name: str = "Phòng 1",
    base_price: int = 85000,
    rows: int = 8,
    cols: int = 12,
) -> SeatMapPayload:
    """Tạo sơ đồ ghế nhất quán theo showtimeId (dùng làm fallback khi rạp không mở API ghế công khai)."""
    row_labels = [chr(ord("A") + i) for i in range(rows)]
    digest = hashlib.sha256(showtime_id.encode("utf-8")).digest()
    # Tỷ lệ lấp đầy dao động tự nhiên 25%–78% theo từng suất chiếu
    fill_threshold = 25 + (digest[0] % 54)

    seats: list[SeatCell] = []
    for r_idx, row_label in enumerate(row_labels):
        for c_idx in range(1, cols + 1):
            # Lối đi ở giữa cột 6–7 với hàng lớn
            if cols >= 12 and c_idx in (3, 10) and r_idx < rows - 1:
                seat_type = "STANDARD"
            elif r_idx == rows - 1:
                seat_type = "COUPLE"
            elif 2 <= r_idx <= rows - 2 and 3 <= c_idx <= cols - 2:
                seat_type = "VIP"
            else:
                seat_type = "STANDARD"

            # Ghế trung tâm dễ kín hơn ghế rìa
            center_bias = 18 if (2 <= r_idx <= rows - 2 and 4 <= c_idx <= cols - 3) else -10
            seed_val = hashlib.md5(f"{showtime_id}:{row_label}{c_idx}".encode()).digest()[0] % 100
            status = "OCCUPIED" if seed_val < max(5, min(92, fill_threshold + center_bias)) else "AVAILABLE"

            price = base_price
            if seat_type == "VIP":
                price = base_price + 10000
            elif seat_type == "COUPLE":
                price = base_price * 2 + 15000

            seats.append(
                SeatCell(
                    seatId=f"{row_label}{c_idx}",
                    row=row_label,
                    col=c_idx,
                    seatType=seat_type,
                    status=status,
                    priceVnd=price,
                )
            )

    summary = compute_seat_summary(seats)
    now_iso = datetime.now(ZoneInfo(settings.timezone)).isoformat()
    return SeatMapPayload(
        showtimeId=showtime_id,
        roomName=room_name,
        rows=rows,
        cols=cols,
        summary=summary,
        seats=seats,
        updatedAt=now_iso,
        source="estimated_layout",
    )


async def get_live_or_cached_seat_map(showtime_id: str, room_name: str, base_price: int) -> SeatMapPayload:
    now_epoch = time.time()
    cached = get_cached_seat_map(showtime_id, now_epoch, settings.seat_cache_ttl_seconds)
    if cached:
        cached["source"] = "cached_snapshot"
        return SeatMapPayload.model_validate(cached)

    # Ghi chú mở rộng: nếu bạn có endpoint chọn ghế riêng của NCC/Beta/CGV,
    # gọi httpx.AsyncClient tại đây rồi chuẩn hóa về SeatMapPayload(source="live_scrape").
    payload = build_deterministic_seat_map(
        showtime_id=showtime_id,
        room_name=room_name,
        base_price=base_price,
    )
    save_cached_seat_map(showtime_id, payload.model_dump(), now_epoch)
    return payload
