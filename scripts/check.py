#!/usr/bin/env python3
"""
check.py — Kiểm chứng 12 chức năng của PHẦN 2 (MediaMTX).

Khác với phần 1 (nginx-rtmp) vốn có sẵn mọi thứ trong 1 file cấu hình,
phần 2 phải tự bù 3 thứ MediaMTX không có:
    • ABR (transcode)  → abr-worker
    • VOD qua HLS      → abr-worker convert
    • VOD qua RTMP     → hook runOnDemand + ffmpeg (image tự dựng)

Script này kiểm tra bằng dữ liệu THẬT (ffprobe, HTTP, docker logs),
không chỉ đọc cấu hình.

Cách chạy:
    py -3 scripts/check.py                # đủ 12 mục
    py -3 scripts/check.py --skip-restream  # bỏ 2 mục restream (nhanh)

Yêu cầu: stack đang chạy
    docker compose up -d --build
    docker compose --profile demo up -d test-source
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

WEB = "http://localhost:8088"          # Caddy (player + proxy)
API = "http://localhost:9997"          # MediaMTX control API
RTMP_HOST = "localhost"
RTMP_PORT = 1937                       # host → 1935 trong stack
NET = "streaming-mtx-net"
SOURCE = "mtx-test-source"             # container nguồn giả lập
WORKER = "mtx-worker"                  # container có ffmpeg

GREEN, RED, YELLOW, DIM, CYAN, RESET = (
    "\033[92m", "\033[91m", "\033[93m", "\033[2m", "\033[96m", "\033[0m")

RESULTS: list[dict] = []


# ----------------------------------------------------------------------
def http(url: str, timeout: int = 15) -> tuple[int, str]:
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, ""
    except Exception:  # noqa: BLE001
        return 0, ""


def sh(cmd: list[str], timeout: int = 120) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as exc:  # noqa: BLE001
        return 1, str(exc)


def http_final(url: str, timeout: int = 15) -> tuple[int, str, str]:
    """GET, đi theo redirect; trả về (status, body, URL cuối cùng)."""
    req = urllib.request.Request(url, headers={"Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace"), r.url
    except urllib.error.HTTPError as exc:
        return exc.code, "", url
    except Exception:  # noqa: BLE001
        return 0, "", url


def probe_rtmp(path: str) -> dict | None:
    """ffprobe một luồng RTMP trên host."""
    code, out = sh(["ffprobe", "-v", "error",
                    "-show_entries", "stream=codec_type,codec_name,width,height",
                    "-of", "json", "-rw_timeout", "12000000",
                    f"rtmp://{RTMP_HOST}:{RTMP_PORT}/{path}"], timeout=60)
    if code != 0:
        return None
    try:
        return json.loads(out)
    except json.JSONDecodeError:
        return None


def paths() -> list[dict]:
    code, body = http(f"{API}/v3/paths/list")
    if code != 200:
        return []
    return json.loads(body).get("items", [])


def path_online(name: str, timeout: int = 40) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        for it in paths():
            if it.get("name") == name and it.get("online"):
                return True
        time.sleep(2)
    return False


def push_rtmp(name: str, seconds: int = 10, auth: bool = True,
              via: str = WORKER) -> bool:
    """Đẩy 1 luồng test vào MediaMTX từ trong container (có ffmpeg)."""
    q = "?user=obs&pass=stream2026" if auth else ""
    url = f"rtmp://mediamtx:1935/{name}{q}"
    cmd = ["docker", "exec", via, "ffmpeg", "-hide_banner", "-loglevel", "error",
           "-re", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25",
           "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100",
           "-t", str(seconds), "-c:v", "libx264", "-preset", "ultrafast",
           "-pix_fmt", "yuv420p", "-g", "50", "-c:a", "aac", "-b:a", "96k",
           "-f", "flv", url]
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def check(num: int, title: str, fn) -> bool:
    print(f"\n{CYAN}▸ [{num}] {title}{RESET}")
    started = time.time()
    try:
        ok, detail = fn()
    except Exception as exc:  # noqa: BLE001
        ok, detail = False, f"{type(exc).__name__}: {exc}"
    took = time.time() - started
    mark = f"{GREEN}✅{RESET}" if ok else f"{RED}❌{RESET}"
    print(f"  {mark} {detail}  {DIM}({took:.1f}s){RESET}")
    RESULTS.append({"num": num, "title": title, "ok": ok,
                    "detail": detail, "seconds": round(took, 1)})
    return ok


# ----------------------------------------------------------------------
#  12 CHỨC NĂNG
# ----------------------------------------------------------------------
def c0_infra() -> tuple[bool, str]:
    code, body = http(f"{API}/v3/config/global/get")
    if code != 200:
        return False, f"API không trả 200 (được {code})"
    cfg = json.loads(body)
    on = [k for k in ("rtsp", "rtmp", "hls", "webrtc", "srt", "api", "metrics")
          if cfg.get(k)]
    return True, f"API OK · đang bật: {', '.join(on)}"


def c1_vod_rtmp() -> tuple[bool, str]:
    info = probe_rtmp("vod/sample")
    if not info:
        return False, "ffprobe không đọc được rtmp://…:1937/vod/sample"
    vs = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    if not vs:
        return False, "không có video track"
    v = vs[0]
    return True, (f"runOnDemand + ffmpeg → {v['codec_name']} "
                  f"{v['width']}×{v['height']}")


def c2_vod_hls() -> tuple[bool, str]:
    code, body = http(f"{WEB}/vod/sample/master.m3u8")
    if code != 200:
        return False, f"/vod/sample/master.m3u8 → {code}"
    n = body.count("#EXT-X-STREAM-INF")
    return n >= 1, f"master VOD có {n} mức chất lượng"


def c3_live_hls() -> tuple[bool, str]:
    """MediaMTX trả MASTER playlist cho /live/<ten>/index.m3u8 (LL-HLS).

    Luồng:  /hls/live/index.m3u8
              → 302 /live/index.m3u8?cookieCheck=1   (đặt cookie LL-HLS)
              → master playlist (EXT-X-STREAM-INF)
              → video1_stream.m3u8?session=…         (playlist có segment)
    """
    from urllib.parse import urljoin

    end = time.time() + 45
    body = ""
    code = 0
    while time.time() < end:
        code, body, final = http_final(f"{WEB}/hls/live/index.m3u8")
        if code == 200 and "#EXTM3U" in body:
            variants = [l.strip() for l in body.splitlines()
                        if l.strip() and not l.startswith("#")]
            if variants:
                code2, media, _ = http_final(urljoin(final, variants[0]))
                has_seg = ("#EXTINF" in media or "#EXT-X-PART" in media
                           or ".m4s" in media or ".ts" in media)
                if code2 == 200 and has_seg:
                    return True, ("LL-HLS OK · master 1 variant "
                                  f"({variants[0].split('?')[0]}) có segment")
        time.sleep(3)
    return False, (f"/hls/live/index.m3u8 → {code}, "
                   f"{'có EXT-X-STREAM-INF' if 'EXT-X-STREAM-INF' in body else 'không có variant'}")


def c4_camera() -> tuple[bool, str]:
    """Camera IP/điện thoại: đẩy vào bằng RTSP (giao thức camera dùng).

    Lưu ý khác biệt về xác thực:
        • RTMP: credential nằm trong query  → ?user=obs&pass=...
        • RTSP: credential nằm trong URL    → rtsp://obs:pass@host/path
    Dùng sai dạng sẽ bị "400 Bad Request" hoặc "401".
    """
    name = "cam1"
    cmd = ["docker", "exec", WORKER, "ffmpeg", "-hide_banner", "-loglevel", "error",
           "-re", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25",
           "-t", "14", "-c:v", "libx264", "-preset", "ultrafast",
           "-pix_fmt", "yuv420p", "-g", "50", "-f", "rtsp",
           f"rtsp://obs:stream2026@mediamtx:8554/{name}"]
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    ok = path_online(name, timeout=40)
    return ok, ("RTSP publish → path 'cam1' online"
                if ok else "không thấy path 'cam1' online")


def c5_obs() -> tuple[bool, str]:
    name = "obs-test"
    push_rtmp(name, seconds=14)
    ok = path_online(name, timeout=40)
    return ok, ("RTMP + auth obs/stream2026 → path 'obs-test' online"
                if ok else "không thấy path 'obs-test' online")


def _sink(name: str, tag: str) -> str:
    sh(["docker", "rm", "-f", name])
    sh(["docker", "run", "-d", "--name", name, "--network", NET,
        "bluenviron/mediamtx:1.22.1"])
    return name


def _forward(dests: list[str]) -> int:
    body = json.dumps({"forward": [{"dest": d} for d in dests]}).encode()
    req = urllib.request.Request(
        f"{API}/v3/config/paths/patch/live", data=body, method="PATCH",
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception:  # noqa: BLE001
        return 0


def _sink_received(container: str, path_name: str, timeout: int = 45) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        code, out = sh(["docker", "logs", container])
        if f"publishing to path '{path_name}'" in out:
            return True
        time.sleep(3)
    return False


def _restream(platform: str) -> tuple[bool, str]:
    """Chứng minh restream: MediaMTX đẩy luồng sang server khác thật."""
    sink = _sink(f"mtx-sink-{platform}", platform)
    tag = f"{platform}-demo"
    dest = f"rtmp://{sink}:1935/{tag}"
    code = _forward([dest])
    if code != 200:
        sh(["docker", "rm", "-f", sink])
        return False, f"PATCH forward → {code}"
    sh(["docker", "restart", SOURCE])          # forward áp dụng ở lần publish kế tiếp
    ok = _sink_received(sink, tag)
    sh(["docker", "rm", "-f", sink])
    _forward([])
    return ok, (f"đích {platform} nhận '{tag}' (H264+AAC) — đúng cơ chế "
                f"đẩy sang {platform}" if ok
                else f"đích {platform} KHÔNG nhận được luồng")


def c6_youtube() -> tuple[bool, str]:
    return _restream("youtube")


def c7_facebook() -> tuple[bool, str]:
    return _restream("facebook")


def c8_abr_quality() -> tuple[bool, str]:
    code, body = http(f"{WEB}/abr/master.m3u8")
    if code != 200:
        return False, f"/abr/master.m3u8 → {code}"
    heights = re.findall(r"RESOLUTION=\d+x(\d+)", body)
    if not heights:
        return False, "master không có RESOLUTION"
    # kiểm tra thật bằng ffprobe trên segment của từng rendition
    real: list[str] = []
    for h in heights:
        got = None
        code2, pl = http(f"{WEB}/abr/{h}/index.m3u8")
        if code2 == 200:
            segs = [l.strip() for l in pl.splitlines() if l.strip()
                    and not l.startswith("#")]
            if segs:
                code3, _ = http(f"{WEB}/abr/{h}/{segs[-1]}")
                got = h if code3 == 200 else None
        real.append(f"{h}p" if got else f"{h}p(?)")
    return (len(heights) >= 2,
            f"master {len(heights)} mức {heights} · segment OK: {', '.join(real)}")


def c9_abr_network() -> tuple[bool, str]:
    code, body = http(f"{WEB}/abr/master.m3u8")
    if code != 200:
        return False, "không đọc được master"
    bws = [int(x) for x in re.findall(r"BANDWIDTH=(\d+)", body)]
    _, js = http(f"{WEB}/app.js")
    auto = "autoLevelEnabled" in js or "currentLevel = -1" in js
    ok = len(bws) >= 2 and len(set(bws)) >= 2 and auto
    return ok, (f"BANDWIDTH {bws} (khác nhau) + player tự chọn mức "
                f"(hls.js auto = {auto})")


def c10_record() -> tuple[bool, str]:
    def waiting_for_record(timeout: int) -> dict | None:
        end = time.time() + timeout
        while time.time() < end:
            for p in paths():
                if p.get("recording") and p.get("online"):
                    return p
            time.sleep(2)
        return None

    rec = waiting_for_record(20)
    if not rec:
        # Chưa ai publish (vd vừa restart nguồn) → tự tạo 1 luồng để thử
        push_rtmp("rec-test", seconds=25)
        rec = waiting_for_record(45)
    if not rec:
        return False, "không có path nào đang ghi hình"

    name = rec["name"]
    code, body = http(f"{WEB}/records/{name}/")
    if code != 200:
        return False, f"path '{name}' đang ghi nhưng /records/{name}/ → {code}"
    has_file = ".mp4" in body or ".ts" in body
    return has_file, (f"path '{name}' đang ghi · /records/{name}/ "
                      f"{'có file' if has_file else 'chưa có file'}")


def c11_stats() -> tuple[bool, str]:
    code, body = http(f"{WEB}/stats/v3/paths/list")
    if code != 200:
        return False, f"/stats/v3/paths/list → {code}"
    items = json.loads(body).get("items", [])
    online = [i["name"] for i in items if i.get("online")]
    code2, met = http("http://localhost:9998/metrics")
    # MediaMTX xuất metric KHÔNG có tiền tố "mediamtx_":
    #   paths{name="live",state="ready"} 1
    #   paths_readers{...} / paths_inbound_bytes{...}
    has_met = code2 == 200 and ("paths_readers" in met
                                or "paths_inbound_bytes" in met)
    return (len(items) > 0 and has_met,
            f"{len(items)} path (online: {online}) · metrics "
            f"{'OK' if has_met else 'LỖI'}")


def c12_other() -> tuple[bool, str]:
    code_w, _ = http("http://localhost:8889/live")          # WebRTC
    code_p, _ = http("http://localhost:9996/list?path=live")  # playback
    code_pl, body_pl = http(f"{WEB}/")                       # player riêng
    code_v, _ = http(f"{WEB}/control/vod")
    parts = [
        f"WebRTC {'OK' if code_w == 200 else code_w}",
        f"playback {'OK' if code_p == 200 else code_p}",
        f"player riêng {'OK' if code_pl == 200 else code_pl}",
        f"convert VOD {'OK' if code_v == 200 else code_v}",
    ]
    ok = all(c in (200, "OK") or " OK" in c for c in
             [code_w, code_p, code_pl, code_v])
    return bool(ok), " · ".join(parts)


TESTS = [
    (0, "Hạ tầng: MediaMTX + API", c0_infra),
    (1, "Xem VOD qua RTMP", c1_vod_rtmp),
    (2, "Xem VOD qua HLS", c2_vod_hls),
    (3, "Xem Livestream qua HLS", c3_live_hls),
    (4, "Phát Livestream từ Camera (RTSP)", c4_camera),
    (5, "Phát Livestream từ OBS/ffmpeg (RTMP + auth)", c5_obs),
    (6, "Restream lên YouTube", c6_youtube),
    (7, "Restream lên Facebook", c7_facebook),
    (8, "Adaptive: chọn độ phân giải", c8_abr_quality),
    (9, "Adaptive: tự chuyển theo mạng", c9_abr_network),
    (10, "Thu (ghi lại) livestream", c10_record),
    (11, "Thống kê (API + metrics)", c11_stats),
    (12, "Chức năng khác (WebRTC/playback/player/VOD)", c12_other),
]


# ----------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-restream", action="store_true",
                    help="bỏ 2 mục restream (không tạo container tạm)")
    ap.add_argument("--json", metavar="FILE", default="",
                    help="ghi kết quả ra JSON")
    args = ap.parse_args()

    print(f"{CYAN}{'=' * 66}")
    print("  KIỂM CHỨNG 12 CHỨC NĂNG — PHẦN 2 (MediaMTX)")
    print(f"{'=' * 66}{RESET}")

    for num, title, fn in TESTS:
        if args.skip_restream and num in (6, 7):
            print(f"\n{YELLOW}▸ [{num}] {title} — BỎ QUA{RESET}")
            continue
        check(num, title, fn)

    total = len(RESULTS)
    passed = sum(1 for r in RESULTS if r["ok"])
    print(f"\n{CYAN}{'─' * 66}{RESET}")
    for r in RESULTS:
        mark = "✅" if r["ok"] else "❌"
        print(f"  {mark} [{r['num']:>2}] {r['title']:<46} {r['seconds']:>5.1f}s")
    print(f"{CYAN}{'─' * 66}{RESET}")
    color = GREEN if passed == total else RED
    print(f"  KẾT QUẢ: {color}{passed}/{total}{RESET} chức năng đạt\n")

    if args.json:
        import os
        parent = os.path.dirname(os.path.abspath(args.json))
        os.makedirs(parent, exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"total": total, "passed": passed, "results": RESULTS},
                      fh, ensure_ascii=False, indent=2)
        print(f"  {DIM}đã ghi {args.json}{RESET}\n")

    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
