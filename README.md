# Tìm Rạp (CineRadar VN) — Python FastAPI Backend

Backend Python (FastAPI + APScheduler Cron Job + SQLite Cache) dành cho app **Tìm Rạp / CineRadar VN**, hỗ trợ cào dữ liệu thật từ web rạp Việt Nam (NCC, Beta Cinemas, MoMo Cinema) kèm cơ chế lưu cache SQLite và fallback an toàn.

## 1. Cấu trúc API (4 endpoint chính)

- `GET /v1/movies?city=HN` — Danh sách phim đang chiếu (`city`: `HN`, `HCMC`, hoặc `ALL`)
- `GET /v1/cinemas?city=HN` — Danh sách cụm rạp kèm tọa độ GPS `lat/lng` và `bookingUrl`
- `GET /v1/showtimes?city=HN&dateId=d_20261213` — Danh sách suất chiếu (`dateId` theo đúng định dạng `d_YYYYMMDD`), kèm `seatSummary` (tổng ghế, ghế trống, `maxAdjacentAvailable`, `badgeColor`) và `initialSeatMap`
- `GET /v1/showtimes/{showtimeId}/seats` — Sơ đồ ghế cập nhật mới nhất (cache TTL 45 giây)
- `POST /v1/admin/sync` — Kích hoạt Cron cào thủ công (dùng với Google Cloud Scheduler nếu deploy trên Cloud Run)
- `GET /health` — Kiểm tra trạng thái server và lần cào gần nhất

## 2. Chạy thử trên máy cá nhân (Local)

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --port 8080
```

Mở tài liệu Swagger để test ngay: `http://localhost:8080/docs`

Hoặc test nhanh bằng `curl`:
```bash
curl "http://localhost:8080/v1/movies?city=HN"
curl "http://localhost:8080/v1/cinemas?city=HN"
curl "http://localhost:8080/v1/showtimes?city=HN"
```

## 3. Deploy miễn phí lên Google Cloud Run hoặc Render

### Cách A — Render (nhanh nhất cho người mới)
1. Đẩy thư mục này lên một repo GitHub.
2. Vào [Render](https://render.com) → **New +** → **Blueprint** (hoặc **Web Service**) → chọn repo GitHub (file `render.yaml` đã cấu hình sẵn Docker + Singapore region).
3. Chờ build xong, lấy URL dạng `https://timrap-api.onrender.com`.

### Cách B — Google Cloud Run
```bash
gcloud run deploy timrap-api \
  --source . \
  --region asia-southeast1 \
  --allow-unauthenticated \
  --set-env-vars ENABLE_LIVE_SCRAPING=true,SCRAPE_INTERVAL_MINUTES=20,SYNC_API_KEY=your-secret-key
```
> **Lưu ý trên Cloud Run**: Cloud Run tự ngủ khi không có request, nên để Cron chạy đều mỗi 20 phút ngay cả khi không ai mở app, hãy tạo 1 job trên **Google Cloud Scheduler** gọi `POST https://<cloud-run-url>/v1/admin/sync` kèm header `X-API-Key: your-secret-key`.

## 4. Nối vào app Tìm Rạp trên AI Studio

1. Vào mục **Secrets** trong AI Studio.
2. Dán URL backend của bạn (VD: `https://timrap-api.onrender.com`, **không có dấu `/` ở cuối**) vào biến `CINERADAR_API_BASE_URL`.
3. Mở lại app — app sẽ tự gọi dữ liệu thật từ backend.

## 5. Khớp 100% với file hợp đồng API của bạn

Nếu file hợp đồng API trong dự án AI Studio của bạn dùng tên trường khác (ví dụ `movie_id` thay vì `movieId`, hoặc mảng JSON gốc không bọc trong `{ meta, data }`), bạn chỉ cần sửa duy nhất file `app/schemas.py` và các dòng `return` trong `app/main.py` là khớp hoàn toàn.
