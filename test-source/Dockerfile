FROM alpine:3.20
RUN apk add --no-cache ffmpeg bash curl
COPY loop.sh /loop.sh
RUN chmod +x /loop.sh
ENTRYPOINT ["/loop.sh"]
