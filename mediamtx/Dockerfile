# =====================================================================
#  Image MediaMTX "đủ dùng" cho project
#
#  Vì sao cần image riêng?
#  -----------------------
#  Image chính thức `bluenviron/mediamtx` là distroless: chỉ có đúng một
#  file nhị phân Go, KHÔNG có shell, KHÔNG có ffmpeg. Vì vậy các hook như
#  `runOnDemand` không thể chạy được (chúng cần một tiến trình bên ngoài).
#
#  Ở đây ta giữ NGUYÊN binary chính thức (COPY từ image gốc, không tự
#  build lại) rồi thêm ffmpeg vào. Nhờ vậy:
#    • Vẫn là MediaMTX chính thức, đúng phiên bản (1.22.1)
#    • Có thêm ffmpeg để làm VOD-qua-RTMP bằng `runOnDemand`
#    • Có shell để debug (docker exec ... sh)
#
#  Base: Debian 13 (trixie) — đúng gợi ý của bạn Hải trong trao đổi.
# =====================================================================
FROM bluenviron/mediamtx:1.22.1 AS upstream

FROM debian:trixie-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg \
        ca-certificates \
        tzdata \
        curl \
    && rm -rf /var/lib/apt/lists/*

# Lấy nguyên file nhị phân chính thức — không biên dịch lại
COPY --from=upstream /mediamtx /usr/local/bin/mediamtx

# MediaMTX đọc cấu hình tại /mediamtx.yml (giữ đúng mặc định của image gốc)
WORKDIR /
EXPOSE 8554 1935 8888 8889 8890 9996 9997 9998

ENTRYPOINT ["/usr/local/bin/mediamtx"]
