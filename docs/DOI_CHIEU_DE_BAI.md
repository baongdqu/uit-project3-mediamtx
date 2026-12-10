# 📋 ĐỐI CHIẾU ĐỀ BÀI — PHẦN 2 (MediaMTX)

> Project 3 · Công nghệ Truyền thông Đa phương tiện · UIT
>
> Tài liệu này trả lời 3 câu hỏi: **đề yêu cầu gì**, **đã làm được gì**,
> và **bằng chứng nằm ở đâu** (lệnh chạy được, kết quả thật).

---

## 1. 🎯 Đề bài yêu cầu gì

12 chức năng của một hệ thống streaming hoàn chỉnh:

| # | Chức năng |
|--:|---|
| 1 | Xem **VOD qua RTMP** |
| 2 | Xem **VOD qua HLS** |
| 3 | Xem **Livestream qua HLS** |
| 4 | Phát Livestream từ **Camera** |
| 5 | Phát Livestream từ **Software Encoder (OBS)** |
| 6 | **Restream** lên YouTube |
| 7 | **Restream** lên Facebook |
| 8 | **Adaptive streaming** — tuỳ chọn độ phân giải |
| 9 | **Adaptive streaming** — tự thích ứng theo mạng |
| 10 | **Thu (record)** livestream |
| 11 | Xem **thông số, số liệu thống kê** |
| 12 | **Chức năng khác** |

Đề gợi ý nginx + nginx-rtmp-module. **Giảng viên đã cho phép dùng giải pháp
khác** (nginx-rtmp chỉ là tài liệu tham khảo) → phần 2 dùng **MediaMTX**.

---

## 2. ✅ Bảng đối chiếu 1-1

| # | Chức năng | MediaMTX gốc | Phần 2 | Bằng chứng |
|--:|---|:--:|:--:|---|
| 1 | VOD qua RTMP | ❌ | ✅ | `ffprobe rtmp://localhost:1937/vod/sample` → `h264 1280x720` + `aac` |
| 2 | VOD qua HLS | ❌ | ✅ | `curl /vod/sample/master.m3u8` → 2 mức (720p/360p) |
| 3 | Livestream qua HLS | ✅ | ✅ | `curl /hls/live/index.m3u8` → master + `video1_stream.m3u8` có segment |
| 4 | Livestream từ Camera | ✅ | ✅ | `ffmpeg -f rtsp rtsp://obs:…@…:8554/cam1` → path `cam1` online |
| 5 | Livestream từ OBS | ✅ | ✅ | RTMP + auth `obs` → path `obs-test` online |
| 6 | Restream YouTube | ✅ | ✅ | `forward` → server đích logs `publishing to path 'youtube-demo'` |
| 7 | Restream Facebook | ✅ | ✅ | như trên, đẩy **nhiều đích đồng thời** |
| 8 | ABR chọn độ phân giải | ❌ | ✅ | master 3 mức `1080/720/360` + dropdown chất lượng trên player |
| 9 | ABR theo mạng | ❌ | ✅ | master có `BANDWIDTH` khác nhau; hls.js `autoLevelEnabled` |
| 10 | Record | ✅ | ✅ | `paths/list` → `"recording": true`; `/records/live/` có file |
| 11 | Thống kê | ✅ | ✅ | `/stats/v3/paths/list` (JSON) + `:9998/metrics` (Prometheus) |
| 12 | Chức năng khác | ⚠️ | ✅ | WebRTC, LL-HLS, SRT, playback, player tự viết, convert VOD |

**Kết quả tự động:** `py -3 scripts/check.py` → **13/13** (12 chức năng + hạ tầng).

---

## 3. 🔧 Ba thứ MediaMTX **không** có, phải tự bù

| Thiếu gì | Vì sao | Cách bù |
|---|---|---|
| **1. Transcode / ABR** | MediaMTX không có một khoá cấu hình nào về bitrate, rendition, scale | `worker/abr_worker.py` — poll API, chạy 3 ffmpeg (360/720/1080), tự sinh `master.m3u8` |
| **2. VOD** | Không có khái niệm "thư viện file", chỉ nhận publisher | HLS: worker convert mp4 → HLS đa mức. **RTMP:** hook `runOnDemand` + ffmpeg (`vod/<tên>` → `rtmp://…:1937/vod/<tên>`) |
| **3. Chức năng phụ** | Không có snapshot/clip/đổi cấu hình lúc chạy | Worker HTTP API: `/control/abr`, `/control/vod`, `/control/sources`; cấu hình đổi qua REST API của MediaMTX |

---

## 4. 🐞 Các lỗi phải sửa so với repo gốc

Repo tham khảo **không chạy được ngay**. Danh sách lỗi và cách xử lý:

| # | Lỗi | Hậu quả | Đã sửa |
|--:|---|---|---|
| 1 | `pass: {your_password}` còn nguyên placeholder | YAML parse lỗi → **server không khởi động** | dùng mật khẩu thật, đưa vào cấu hình |
| 2 | `dest: rtmp://{website}/live#{Stream_key}` | `ERR: invalid 'forward'` | bỏ placeholder, dùng URL hợp lệ |
| 3 | Thiếu `mediamtx/mediamtx.yml` (chỉ có `.default.yml`) | Docker tạo **thư mục** thay vì file → mount lỗi | tạo file cấu hình thật |
| 4 | `api: 127.0.0.1:9997` | container khác (UI/worker) không gọi được | `apiAddress: :9997` |
| 5 | Thiếu quyền `api`/`metrics` cho user | **401** khi dashboard gọi API | thêm `action: api` / `metrics` |
| 6 | `ips: [127.0.0.1]` cho người xem | người ngoài bị **401** | bỏ giới hạn IP |
| 7 | `.env` thiếu `MEDIAMTX_IMAGE`, `PLAYBACK_PORT` | `no port specified: :<empty>` | khai báo đủ biến (hoặc bỏ biến hoá) |
| 8 | Bind-mount `./:/app` che mất `dist` | UI **404** | build frontend rồi không mount đè `dist` |
| 9 | Cấu hình chỉ khai báo `live` | OBS đặt key khác → `path '…' is not configured` | thêm `all_others:` |
| 10 | LL-HLS trả `302 /live/…`, Caddy chỉ proxy `/hls/*` | player nhận **HTML** thay vì playlist | proxy thêm nhánh `/live/*` |

---

## 5. 🔐 Xác thực — mỗi giao thức một kiểu

| Giao thức | Dạng đúng | Dạng **sai** |
|---|---|---|
| RTMP | `rtmp://host:1937/live?user=obs&pass=stream2026` | `rtmp://obs:pass@host/live` → **401** |
| RTSP | `rtsp://obs:stream2026@host:8554/cam1` | `…/cam1?user=obs&pass=…` → **400 Bad Request** |
| SRT | `srt://host:8890?streamid=publish:live` | — |

> Lưu ý: trong tài liệu trao đổi ban đầu, stream key được ghi là
> `live/?user=obs#pass={your_pass}` — **dấu `#` phải là `&`**, nếu không mọi
> thứ sau `#` bị coi là fragment và mất.

---

## 6. 📌 Cổng sử dụng

| Dịch vụ | Host | Trong stack |
|---|---|---|
| RTMP | **1937** | 1935 |
| HLS | 8888 | 8888 |
| WebRTC | 8889 | 8889 |
| SRT | 8890/udp | 8890 |
| Playback | 9996 | 9996 |
| API | 9997 | 9997 |
| Metrics | 9998 | 9998 |
| Web player | **8088** | 8088 |

> Đặt lệch khỏi phần 1 (80/1935) để **chạy song song** trên cùng một máy.

---

## 7. 🧾 Kết luận

- Đủ **12/12** chức năng, có kiểm chứng tự động (`scripts/check.py`).
- Phần khó nhất — **adaptive streaming** — được xử lý bằng worker tự viết,
  vì MediaMTX không hỗ trợ transcode.
- Toàn bộ cấu hình + mã nguồn nằm trong repo, `docker compose up -d --build`
  là chạy được, không phụ thuộc máy cá nhân.
