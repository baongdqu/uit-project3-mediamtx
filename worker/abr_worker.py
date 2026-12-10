#!/usr/bin/env python3
"""
abr_worker.py — bù phần MediaMTX KHÔNG có: transcode ABR + convert VOD.

MediaMTX gốc không transcode. Worker này:
  1. Poll API MediaMTX (:9997) để biết path `live` đang có publisher.
  2. Khi có: chạy 3 ffmpeg tạo rendition 360/720/1080 ghi HLS ra /hls,
     rồi sinh /hls/master.m3u8 (ABR ladder, GOP căn mốc 2 giây).
  3. Khi publisher tắt: dừng ffmpeg, dọn rendition.
  4. HTTP API nhỏ (:8099) cho convert VOD và xem trạng thái.

Chỉ dùng thư viện chuẩn Python + ffmpeg.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

MTX_API = os.getenv("MTX_API", "http://mediamtx:9997")
MTX_RTMP = os.getenv("MTX_RTMP", "rtmp://mediamtx:1935")
SOURCE_PATH = os.getenv("SOURCE_PATH", "live")
OUT = Path(os.getenv("ABR_DIR", "/hls"))
VOD_DIR = Path(os.getenv("VOD_DIR", "/vod"))
VOD_SRC = Path(os.getenv("VOD_SRC", "/media/vod"))
PORT = int(os.getenv("WORKER_PORT", "8099"))

# thang chất lượng: cao:bitrate:maxrate:bufsize:audio
LADDER = [
    ("1080", "3000k", "3300k", "6000k", "128k"),
    ("720", "1500k", "1650k", "3000k", "96k"),
    ("360", "600k", "660k", "1200k", "64k"),
]
GOP = 60

_lock = threading.Lock()
_procs: dict[str, subprocess.Popen] = {}
_state = {"online": False, "since": None, "error": ""}


# ----------------------------------------------------------------------
def _api(path: str) -> dict:
    with urllib.request.urlopen(MTX_API + path, timeout=6) as r:
        return json.loads(r.read())


def _path_online() -> bool:
    try:
        d = _api("/v3/paths/list")
        for it in d.get("items", []):
            if it.get("name") == SOURCE_PATH and it.get("online"):
                return True
    except Exception:
        return False
    return False


def _spawn(height: str, vbit: str, maxr: str, buf: str, abit: str) -> subprocess.Popen:
    out = OUT / height
    out.mkdir(parents=True, exist_ok=True)
    args = [
        "ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostdin",
        "-i", f"{MTX_RTMP}/{SOURCE_PATH}",
        "-vf", f"scale=-2:'min({height},ih)'",
        "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
        "-profile:v", "main", "-pix_fmt", "yuv420p",
        "-b:v", vbit, "-maxrate", maxr, "-bufsize", buf,
        "-g", str(GOP), "-keyint_min", str(GOP), "-sc_threshold", "0",
        "-c:a", "aac", "-b:a", abit, "-ar", "44100",
        "-f", "hls", "-hls_time", "2", "-hls_list_size", "6",
        "-hls_flags", "delete_segments+independent_segments",
        "-hls_segment_filename", str(out / "seg_%05d.ts"),
        str(out / "index.m3u8"),
    ]
    return subprocess.Popen(args, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)


def _master() -> None:
    """Sinh master playlist ABR từ rendition đang có."""
    lines = ["#EXTM3U", "#EXT-X-VERSION:3"]
    codecs = 'avc1.4d401f,mp4a.40.2'
    for height, vbit, *_ in LADDER:
        pl = OUT / height / "index.m3u8"
        if not pl.exists():
            continue
        bw = int(re.sub(r"[^\d]", "", vbit) or "0") * 1000
        w = int(round(int(height) * 16 / 9 / 2)) * 2
        lines += [f'#EXT-X-STREAM-INF:BANDWIDTH={bw},RESOLUTION={w}x{height},'
                  f'CODECS="{codecs}"', f"/abr/{height}/index.m3u8"]
    try:
        (OUT / "master.m3u8").write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def _start() -> None:
    with _lock:
        if _procs:
            return
        for h, vb, mr, bf, ab in LADDER:
            try:
                _procs[h] = _spawn(h, vb, mr, bf, ab)
            except Exception as exc:  # noqa: BLE001
                _state["error"] = f"spawn {h}: {exc}"
        _state.update(online=True, since=time.time())
        print(f"[abr] bắt đầu {len(_procs)} rendition", flush=True)


def _stop() -> None:
    with _lock:
        for h, p in list(_procs.items()):
            try:
                p.terminate()
                p.wait(6)
            except Exception:
                p.kill()
        _procs.clear()
        _state.update(online=False, since=None)
        print("[abr] dừng rendition", flush=True)


# ----------------------------------------------------------------------
def monitor() -> None:
    """Vòng lặp chính: bật/tắt transcode theo trạng thái publisher."""
    while True:
        try:
            online = _path_online()
            if online and not _state["online"]:
                OUT.mkdir(parents=True, exist_ok=True)
                _start()
            elif not online and _state["online"]:
                _stop()
            if _state["online"]:
                _master()
                # nếu 1 rendition chết thì khởi động lại
                with _lock:
                    for h, vb, mr, bf, ab in LADDER:
                        p = _procs.get(h)
                        if p and p.poll() is not None:
                            _procs[h] = _spawn(h, vb, mr, bf, ab)
        except Exception as exc:  # noqa: BLE001
            _state["error"] = str(exc)
        time.sleep(3)


# ----------------------------------------------------------------------
def convert_vod(name: str) -> dict:
    """mp4 → HLS VOD (đa mức) + master, phục vụ qua /vod/<ten>/."""
    src = VOD_SRC / name
    if not src.exists():
        return {"ok": False, "error": f"không thấy {src}"}
    out = VOD_DIR / src.stem
    out.mkdir(parents=True, exist_ok=True)
    args = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(src),
        "-filter_complex",
        "[0:v]split=2[v1][v2];[v1]scale=-2:720[v1o];[v2]scale=-2:360[v2o]",
        "-map", "[v1o]", "-map", "0:a?", "-c:v:0", "libx264", "-preset", "veryfast",
        "-b:v:0", "1500k", "-g", "50",
        "-map", "[v2o]", "-map", "0:a?", "-c:v:1", "libx264", "-preset", "veryfast",
        "-b:v:1", "600k", "-g", "50",
        "-c:a", "aac", "-b:a", "96k",
        "-f", "hls", "-hls_time", "6", "-hls_playlist_type", "vod",
        "-hls_flags", "independent_segments",
        "-hls_segment_filename", str(out / "v%v_seg_%05d.ts"),
        "-master_pl_name", "master.m3u8",
        "-var_stream_map", "v:0,a:0,name:720p v:1,a:1,name:360p",
        str(out / "%v" / "index.m3u8"),
    ]

    def _run() -> None:
        for sub in ("0", "1"):
            (out / sub).mkdir(parents=True, exist_ok=True)
        subprocess.run(args, timeout=1800)

    threading.Thread(target=_run, daemon=True).start()
    return {"ok": True, "output": f"/vod/{src.stem}/master.m3u8",
            "note": "đang convert trong nền, chờ vài chục giây"}


def vod_list() -> list[dict]:
    out = []
    if VOD_DIR.exists():
        for p in sorted(VOD_DIR.iterdir()):
            if p.is_dir() and (p / "master.m3u8").exists():
                out.append({"name": p.name, "url": f"/vod/{p.name}/master.m3u8"})
    return out


# ----------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # tắt log ồn
        pass

    def _json(self, code: int, obj) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/health":
            return self._json(200, {"status": "ok"})
        if u.path == "/abr":
            rends = {}
            for h, *_ in LADDER:
                pl = OUT / h / "index.m3u8"
                rends[h] = pl.exists()
            return self._json(200, {
                "online": _state["online"],
                "renditions": rends,
                "master": (OUT / "master.m3u8").exists(),
                "error": _state["error"],
            })
        if u.path == "/vod":
            return self._json(200, {"items": vod_list()})
        if u.path == "/sources":
            items = []
            if VOD_SRC.exists():
                for p in sorted(VOD_SRC.iterdir()):
                    if p.suffix.lower() in {".mp4", ".mkv", ".mov"}:
                        items.append({"name": p.name,
                                      "size": p.stat().st_size})
            return self._json(200, {"items": items})
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path == "/vod/convert":
            name = (q.get("file") or [""])[0]
            if not name:
                return self._json(400, {"error": "thiếu ?file="})
            return self._json(200, convert_vod(name))
        return self._json(404, {"error": "not found"})


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=monitor, daemon=True).start()
    print(f"[worker] API :{PORT}  ABR → {OUT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
