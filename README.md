# Personal Library — Stremio Addon (FastAPI)

Addon Stremio tự host (self-hosted) cho **nguồn dữ liệu cá nhân / API công khai
mà Boss có quyền sử dụng**. Bản đóng gói sẵn dùng dữ liệu mẫu là các phim mở
(open movie) của Blender Foundation phát hành theo giấy phép Creative Commons
(Big Buck Bunny, Sintel, Tears of Steel) để kiểm tra toàn bộ luồng
catalog → meta → stream. Hãy thay dữ liệu mẫu trong `provider.py` bằng thư
viện/API của riêng Boss.

> Chỉ kết nối nội dung Boss sở hữu, được cấp phép, thuộc phạm vi công cộng
> hoặc có API chính thức. Không dùng addon này để trích xuất/phát lại luồng
> từ trang bên thứ ba không có quyền.

## Cấu trúc

```text
.
├── main.py            # FastAPI server + endpoint Stremio + CORS + playlist.m3u
├── provider.py        # MediaProvider: get_catalog/search_media/get_meta/get_stream
├── requirements.txt
├── Dockerfile
└── README.md
```

## Endpoint

| Endpoint | Mô tả |
| --- | --- |
| `GET /manifest.json` | Manifest addon (`catalog`, `meta`, `stream`; `movie` + `series`; có `search` và `skip`) |
| `GET /catalog/{type}/{id}.json` | Danh sách meta preview. `id` là `personal_movies` hoặc `personal_series` |
| `GET /catalog/{type}/{id}/search={query}.json` | Tìm kiếm trong catalog |
| `GET /catalog/{type}/{id}/skip={n}.json` | Phân trang (cũng hỗ trợ `search=...&skip=...`) |
| `GET /meta/{type}/{id}.json` | Chi tiết meta; phim bộ có mảng `videos` (từng tập) |
| `GET /stream/{type}/{id}.json` | Luồng phát; tập phim bộ dùng id dạng `personal_series_<slug>:<season>:<episode>` |
| `GET /playlist.m3u` | Playlist M3U từ cùng nguồn dữ liệu |
| `GET /health` | Kiểm tra server sống |

Quy ước ID mẫu:

- Phim lẻ: `personal_movie_<slug>`
- Phim bộ: `personal_series_<slug>`
- Tập: `personal_series_<slug>:<season>:<episode>`

## Chạy local

Yêu cầu Python 3.10+.

```bash
cd stremio-personal-addon
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 7000
```

Kiểm tra nhanh:

```bash
curl http://localhost:7000/manifest.json
curl http://localhost:7000/catalog/movie/personal_movies.json
curl "http://localhost:7000/catalog/movie/personal_movies/search=bunny.json"
curl http://localhost:7000/meta/series/personal_series_blender_open_movies.json
curl "http://localhost:7000/stream/series/personal_series_blender_open_movies:1:1.json"
curl http://localhost:7000/playlist.m3u
```

Cài vào Stremio: mở Stremio → Addons → dán URL manifest
`http://localhost:7000/manifest.json` (trên cùng máy) hoặc URL HTTPS công
khai sau khi deploy, ví dụ `https://<domain>/manifest.json`.

## Chạy bằng Docker

```bash
docker build -t stremio-personal-addon .
docker run --rm -p 7000:7000 stremio-personal-addon
```

## Deploy

Server đọc cổng từ biến môi trường `PORT` (mặc định `7000`), phù hợp với
Render/Railway/Fly.io.

### Render

1. Đẩy thư mục này lên một Git repository.
2. Render Dashboard → **New → Web Service** → chọn repo.
3. Runtime: **Docker** (Render tự dùng `Dockerfile`), hoặc Python với:
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn main:app --host 0.0.0.0 --port $PORT`
4. Deploy xong, manifest nằm tại `https://<service>.onrender.com/manifest.json`.

### Railway

1. **New Project → Deploy from GitHub repo** (Railway tự nhận `Dockerfile`).
2. Trong **Settings → Networking**, bấm **Generate Domain**.
3. Manifest: `https://<domain>.up.railway.app/manifest.json`.

Lưu ý: gói miễn phí thường "ngủ" khi không dùng, lần mở đầu tiên có thể chậm.
Stremio cần URL HTTPS công khai để cài addon trên thiết bị khác; `localhost`
chỉ dùng được trên cùng máy/mạng nội bộ (khi đó dùng IP LAN của máy chủ).

## Thay nguồn dữ liệu của Boss vào `provider.py`

`main.py` chỉ gọi 4 hàm của `MediaProvider`, nên Boss chỉ cần sửa
`provider.py`:

- `get_catalog(media_type, catalog_id, skip=0)` → list meta preview
  (`id`, `type`, `name`, tuỳ chọn `poster`, `genres`, `description`,
  `releaseInfo`, `year`).
- `search_media(media_type, catalog_id, query)` → list meta preview khớp từ khoá.
- `get_meta(media_type, media_id)` → meta đầy đủ; phim bộ thêm mảng `videos`
  gồm `id`, `title`, `season`, `episode`, `released`, `overview`.
- `get_stream(media_type, media_id)` → list stream:

```python
{
    "name": "Personal Library",
    "title": "1080p",
    "url": "https://cdn.example.com/video.m3u8",  # hoặc .mp4
    "headers": {                                   # tuỳ chọn
        "User-Agent": "...",
        "Referer": "https://example.com/",
    },
}
```

Khi `headers` có dữ liệu, `main.py` tự gắn
`behaviorHints.proxyHeaders.request` cho Stremio và xuất thêm
`#EXTVLCOPT:http-user-agent` / `#EXTVLCOPT:http-referrer` trong
`/playlist.m3u`. Chỉ thêm header khi CDN của chính Boss yêu cầu.

Đọc khóa API từ biến môi trường, không hard-code vào mã nguồn:

```bash
export MEDIA_API_BASE_URL="https://api.example.com"
export MEDIA_API_KEY="..."
```

`provider.py` đã đọc sẵn hai biến này (`self.api_base_url`, `self.api_key`)
và `httpx` đã có trong `requirements.txt` để Boss gọi API của mình.
Nếu gọi API đồng bộ tốn thời gian, hãy thêm cache (ví dụ `functools.lru_cache`
kèm TTL tự quản) để catalog/meta không bị chậm.

## Biến môi trường tuỳ chọn

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `PORT` | `7000` | Cổng server |
| `ADDON_ID` | `org.personal.library` | ID addon trong manifest |
| `ADDON_NAME` | `Personal Library` | Tên hiển thị |
| `ADDON_VERSION` | `1.0.0` | Phiên bản |
| `MEDIA_API_BASE_URL` | _(trống)_ | Base URL API của Boss |
| `MEDIA_API_KEY` | _(trống)_ | Khóa API của Boss |
