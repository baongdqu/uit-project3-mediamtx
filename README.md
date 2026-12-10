# 🎥 PHẦN 2 — Hệ thống Streaming trên nền MediaMTX

> Project 3 · Công nghệ Truyền thông Đa phương tiện · UIT
>
> Bản này dùng **MediaMTX** (thay cho nginx-rtmp của phần 1) và **tự bổ sung**
> những gì MediaMTX không có: **transcode ABR**, **convert VOD**, **player riêng**.

---

## 🧱 Kiến trúc

```
  OBS / Larix / camera / ffmpeg
              │ RTMP :1935 (trong stack) — host :1937
              ▼
   ┌──────────────────────────────┐      ┌─────────────────────────────┐
   │  MediaMTX  (Go)              │      │  abr-worker  (Python+ffmpeg)│
   │  RTMP · HLS · WebRTC · SRT   │◄─────┤  poll API :9997             │
   │  Record · Playback · API     │      │  3 rendition 360/720/1080   │
   └──────────────┬───────────────┘      │  master.m3u8 + convert VOD  │
                  │ HLS :8888            └──────────────┬──────────────┘
                  │                                     │ /hls /vod
                  ▼                                     ▼
              ┌──────────────────────────────────────────────┐
              │  Caddy :8088                                 │
              │  /        player (hls.js)                    │
              │  /hls/*   → MediaMTX HLS                     │
              │  /abr/*   → ABR ladder (worker)              │
              │  /vod/*   → VOD HLS (worker)                 │
              │  /records/* → bản ghi MediaMTX               │
              │  /stats/* → MediaMTX API                     │
              │  /control/* → worker API                     │
              └──────────────────────────────────────────────┘
```

**Vì sao cần `abr-worker`?** MediaMTX **không có bộ transcode** — không có một
khoá cấu hình nào về bitrate/rendition. Muốn ABR phải tự chạy ffmpeg và tự
sinh master playlist, đúng như worker này làm.

---

## 🚀 Chạy

```bash
cd 02-mediamtx
docker compose up -d --build
docker compose --profile demo up -d test-source   # nguồn giả lập (tuỳ chọn)
```

Mở: **http://localhost:8088/**

### Cổng (đặt khác phần 1 để chạy song song)

| Dịch vụ | Host | Trong stack |
|---|---|---|
| RTMP | **1937** | 1935 |
| HLS | 8888 | 8888 |
| WebRTC | 8889 | 8889 |
| SRT | 8890/udp | 8890 |
| Playback (xem lại bản ghi) | 9996 | 9996 |
| API | 9997 | 9997 |
| Metrics | 9998 | 9998 |
| Web player | **8088** | 8088 |

> Phần 1 (nginx-rtmp) đang dùng **80 / 1935**; `mock-ingest` dùng **1936 / 8081**.
> Vì vậy phần 2 map RTMP ra **1937**.

---

## 🎥 Đẩy luồng vào

| Nguồn | URL |
|---|---|
| OBS (RTMP) | Server `rtmp://localhost:1937`, Stream key `live?user=obs&pass=stream2026` |
| ffmpeg | `-f flv "rtmp://localhost:1937/live?user=obs&pass=stream2026"` |
| WebRTC (đọc) | <http://localhost:8889/live> |
| SRT | `srt://localhost:8890?streamid=publish:live` |
| RTSP | `rtsp://localhost:8554/live` |

> ⚠️ MediaMTX nhận credential qua **query string** (`?user=obs&pass=...`).
> Dạng `user:pass@host` sẽ bị **401** (đã kiểm chứng).

---

## ✅ Đối chiếu 12 chức năng

| # | Chức năng | Trạng thái | Cách làm / bằng chứng |
|--:|---|:--:|---|
| 1 | VOD qua RTMP | ⚠️ | MediaMTX không có thư viện file; dùng HLS cho VOD (hoặc `runOnDemand` + ffmpeg loop) |
| 2 | VOD qua HLS | ✅ | `POST /control/vod/convert?file=…` → `/vod/sample/master.m3u8` (2 mức) |
| 3 | Livestream qua HLS | ✅ | `/hls/live/index.m3u8` → 200 |
| 4 | Livestream từ Camera | ✅ | nhận RTSP/WebRTC/RTMP (Larix → `/live`) |
| 5 | Livestream từ OBS | ✅ | RTMP + auth `obs` |
| 6 | Restream YouTube | ✅ | `forward` (đã kiểm chứng bằng sink MediaMTX) |
| 7 | Restream Facebook | ✅ | như trên |
| 8 | ABR chọn độ phân giải | ✅ | 3 rendition 360/720/1080 + master có `RESOLUTION` |
| 9 | ABR theo mạng | ✅ | master + hls.js `auto` |
| 10 | Record | ✅ | `record: yes` → `recording: true`, file ở `/records/live/` |
| 11 | Thống kê | ✅ | `/stats/v3/paths/list`, metrics `:9998`, trang Thống kê |
| 12 | Chức năng khác | ✅ | player tự viết, convert VOD, WebRTC/SRT |

---

## 🔬 Bằng chứng đã đo

```bash
# path online + đang ghi
curl -s localhost:8088/stats/v3/paths/list
# → "name":"live","online":true,"recording":true

# HLS gốc
curl -s -L -o /dev/null -w '%{http_code}' localhost:8088/hls/live/index.m3u8   # 200

# ABR
curl -s localhost:8088/control/abr
# → {"online":true,"renditions":{"1080":true,"720":true,"360":true},"master":true}

curl -s localhost:8088/abr/master.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=3000000,RESOLUTION=1920x1080,CODECS="avc1.4d401f,mp4a.40.2"
#EXT-X-STREAM-INF:BANDWIDTH=1500000,RESOLUTION=1280x720,CODECS="avc1.4d401f,mp4a.40.2"
#EXT-X-STREAM-INF:BANDWIDTH=600000,RESOLUTION=640x360,CODECS="avc1.4d401f,mp4a.40.2"

# ffprobe từng rendition
360p  → h264 640x360
720p  → h264 1280x720
1080p → h264 1280x720   (nguồn 720p, không upscale)

# VOD
curl -s localhost:8088/control/vod        # → sample
curl -s localhost:8088/vod/sample/master.m3u8   # 2 mức 720p/360p

# Bản ghi
curl -s localhost:8088/records/           # → live/
```

---

## 📡 Restream (forward)

Thêm đích bằng API, **không cần restart**:

```bash
curl -X PATCH "http://localhost:9997/v3/config/paths/patch/live" \
  -H "Content-Type: application/json" \
  -d '{"forward":[{"dest":"rtmp://a.rtmp.youtube.com/live2/<KEY>"}]}'
```

Hoặc khai báo trong `config/mediamtx.yml`:

```yaml
paths:
  live:
    source: publisher
    forward:
      - dest: rtmp://a.rtmp.youtube.com/live2/<KEY>
```

> ⚠️ Danh sách `forward` chỉ áp dụng cho **lần publish kế tiếp**.
> Đã kiểm chứng: forward tới một MediaMTX khác nhận được
> `sink/mtx-demo` (H264 + AAC).

---

## ⚖️ So với phần 1 (nginx-rtmp)

| Tiêu chí | Phần 1 | Phần 2 |
|---|---|---|
| Giao thức | RTMP, HLS | RTMP, HLS, **WebRTC**, RTSP, **SRT** |
| Độ trễ | 6–12 s | **< 1 s** (WebRTC / LL-HLS) |
| ABR | có sẵn (`exec_push`) | **tự viết** (worker) |
| Cấu hình | file + reload | file **hoặc API** (đổi lúc chạy) |
| Đóng gói | nginx build từ source | 1 image chính thức |
| Cài đặt | phức tạp | đơn giản |

---

## ⚠️ Hạn chế đã biết

| Hạn chế | Ghi chú |
|---|---|
| **VOD qua RTMP** | MediaMTX không có khái niệm thư viện file; chỉ HLS |
| 1080p từ nguồn 720p | giữ nguyên 720p (không upscale) — đúng hành vi |
| Forward tới **host port** trên Windows | container→`host.docker.internal` bị EOF; dùng container trong cùng network hoặc URL công khai |
| `record: fmp4` | cần player hỗ trợ; hoặc đổi `recordFormat: mpegts` |
| Không có transcode phần cứng | ffmpeg CPU (có thể thêm `h264_qsv`) |

---

## 📁 Cấu trúc

```
02-mediamtx/
├── docker-compose.yml        # mediamtx + abr-worker + caddy (+ test-source)
├── Caddyfile                 # định tuyến /hls /abr /vod /records /stats /control
├── config/mediamtx.yml       # cấu hình MediaMTX (api/metrics 0.0.0.0, auth, record)
├── worker/
│   ├── abr_worker.py         # ABR transcode + VOD convert + HTTP API
│   └── Dockerfile
├── web/                      # player (index.html, app.js, style.css)
├── test-source/              # nguồn giả lập (profile demo)
└── docs/
    └── THONG_TIN_TU_TRAO_DOI.md   # (nội bộ, không public)
```
