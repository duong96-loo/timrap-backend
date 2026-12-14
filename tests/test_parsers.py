"""Unit test kiểm tra parser cào lịch chiếu, định dạng dateId và thuật toán ghế liền kề."""

from app.scrapers.ncc import parse_ncc_html
from app.services.seat_service import build_deterministic_seat_map


SAMPLE_NCC_HTML = """
<html><body>
  <article>
    <h3>ĐƠN HÀNG MA ÁM-T18 (LỒNG TIẾNG)</h3>
    <p>2D · Kinh dị · 99 phút · Lịch chiếu: 19:15 21:30 23:10</p>
  </article>
</body></html>
"""


def test_ncc_parser():
    batch = parse_ncc_html(SAMPLE_NCC_HTML, date_id="d_20261213")
    assert batch.live_success is True
    assert len(batch.movies) == 1
    assert len(batch.showtimes) == 3
    assert batch.showtimes[0]["dateId"] == "d_20261213"
    assert batch.showtimes[0]["cinemaId"] == "ncc-lang-ha"


def test_seat_map_summary():
    seat_map = build_deterministic_seat_map("ncc_d_20261213_test_1915", room_name="Phòng 2", base_price=75000)
    assert seat_map.summary.totalSeats == 96
    assert 0 <= seat_map.summary.availableSeats <= 96
    assert seat_map.summary.badgeColor in ("GREEN", "YELLOW", "RED")
    assert seat_map.summary.maxAdjacentAvailable >= 0


if __name__ == "__main__":
    test_ncc_parser()
    test_seat_map_summary()
    print("ALL PARSER & SEAT TESTS PASSED")
