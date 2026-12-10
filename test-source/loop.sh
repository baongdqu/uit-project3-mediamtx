#!/bin/sh
# Nguồn livestream giả lập cho phần 2 (đẩy RTMP vào MediaMTX).
RTMP_URL="${RTMP_URL:-rtmp://mediamtx:1935/live?user=obs&pass=stream2026}"

echo "🎥 test-source (MediaMTX) → $RTMP_URL"

while true; do
  ffmpeg -hide_banner -loglevel warning -nostdin -re \
    -f lavfi -i "testsrc2=size=1280x720:rate=30" \
    -f lavfi -i "sine=frequency=440:sample_rate=44100" \
    -c:v libx264 -preset ultrafast -tune zerolatency \
    -profile:v main -pix_fmt yuv420p -g 60 -keyint_min 60 -b:v 1500k \
    -c:a aac -b:a 128k -ar 44100 \
    -f flv "$RTMP_URL"
  echo "⚠️ ffmpeg thoát, thử lại sau 3s…"
  sleep 3
done
