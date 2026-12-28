"""ffprobe / FFmpeg wrappers. Input files are untrusted: argv lists only (no shell), protocol whitelist
restricted to local files, timeouts, thread caps and (on POSIX) an address-space limit."""
import json
import re
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_settings


class MediaError(Exception):
    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


class Cancelled(Exception):
    pass


def _preexec():
    limit = get_settings().subprocess_memory_limit_bytes
    if sys.platform == "win32" or not limit:
        return None

    def apply():  # pragma: no cover - POSIX only
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    return apply


def run_cmd(args: list[str], *, timeout: float, cancel: threading.Event | None = None,
            on_line: Callable[[str], None] | None = None) -> str:
    """Run a command, streaming stderr lines to on_line. Returns stdout. Kills on cancel/timeout."""
    proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            preexec_fn=_preexec())  # noqa: PLW1509
    tail: deque[str] = deque(maxlen=20)
    out_chunks: list[bytes] = []

    def read_err():
        for raw in proc.stderr:  # type: ignore[union-attr]
            line = raw.decode("utf-8", "replace").rstrip()
            tail.append(line)
            if on_line:
                try:
                    on_line(line)
                except Exception:  # noqa: BLE001,S110 - progress parsing must never break the job
                    pass

    def read_out():
        out_chunks.append(proc.stdout.read())  # type: ignore[union-attr]

    threads = [threading.Thread(target=read_err, daemon=True), threading.Thread(target=read_out, daemon=True)]
    for t in threads:
        t.start()
    deadline = time.monotonic() + timeout
    try:
        while proc.poll() is None:
            if cancel is not None and cancel.is_set():
                proc.kill()
                raise Cancelled()
            if time.monotonic() > deadline:
                proc.kill()
                raise MediaError("TIMEOUT", "media command timed out")
            time.sleep(0.1)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        for t in threads:
            t.join(timeout=5)
    if proc.returncode != 0:
        # stderr may include file metadata; keep it out of job records, expose only a code.
        raise MediaError("MEDIA_COMMAND_FAILED", f"exit {proc.returncode}")
    return b"".join(out_chunks).decode("utf-8", "replace")


@dataclass
class ProbeResult:
    container: str
    duration_ms: int
    has_audio: bool
    width: int | None
    height: int | None
    rotation: int
    video_codec: str | None
    audio_codec: str | None
    needs_proxy: bool


ALLOWED_CONTAINERS = {"mp4", "mov", "webm", "matroska"}
_BROWSER_OK = [({"mp4"}, {"h264", "av1"}, {"aac", "mp3", "opus", None}),
               ({"webm"}, {"vp8", "vp9", "av1"}, {"opus", "vorbis", None})]


def _input_args(path: Path) -> list[str]:
    # Only local files and only the container demuxers we accept: playlist/concat style inputs (HLS, concat,
    # ...) that could make FFmpeg open other local files or URLs are refused before any parsing happens.
    return ["-protocol_whitelist", "file", "-format_whitelist", "mov,mp4,matroska,webm", "-i", str(path)]


def probe(path: Path) -> ProbeResult:
    s = get_settings()
    args = [s.ffprobe_path, "-v", "error", "-print_format", "json", "-show_format", "-show_streams",
            *_input_args(path)]
    try:
        info = json.loads(run_cmd(args, timeout=60))
    except (MediaError, json.JSONDecodeError) as e:
        raise MediaError("UNSUPPORTED_MEDIA", "file is not a readable video") from e
    fmt = info.get("format") or {}
    names = set((fmt.get("format_name") or "").split(","))
    if not names & ALLOWED_CONTAINERS:
        raise MediaError("UNSUPPORTED_FORMAT", "container is not MP4/MOV/WebM")
    streams = info.get("streams") or []
    video = next((x for x in streams if x.get("codec_type") == "video"
                  and not (x.get("disposition") or {}).get("attached_pic")), None)
    audio = next((x for x in streams if x.get("codec_type") == "audio"), None)
    if video is None:
        raise MediaError("NO_VIDEO_STREAM", "no video stream")
    try:
        duration = float(fmt.get("duration") or video.get("duration") or 0)
    except ValueError:
        duration = 0
    if duration <= 0:
        raise MediaError("UNSUPPORTED_MEDIA", "duration could not be determined")
    rotation = 0
    for sd in video.get("side_data_list") or []:
        if "rotation" in sd:
            rotation = int(float(sd["rotation"])) % 360
    if (video.get("tags") or {}).get("rotate"):
        rotation = int(video["tags"]["rotate"]) % 360
    # ISO-BMFF brands tell MP4 from QuickTime MOV (ffprobe reports both as "mov,mp4,...").
    brand = ((fmt.get("tags") or {}).get("major_brand") or "").strip().lower()
    if "webm" in names and "matroska" in names:
        container = "webm" if (video.get("codec_name") in {"vp8", "vp9", "av1"}) else "matroska"
    elif "mov" in names or "mp4" in names:
        container = "mov" if brand == "qt" else "mp4"
    else:
        container = sorted(names)[0]
    vcodec, acodec = video.get("codec_name"), (audio or {}).get("codec_name")
    pix_ok = video.get("pix_fmt") in (None, "yuv420p", "yuvj420p")
    browser_ok = pix_ok and any(container in c and vcodec in v and acodec in a for c, v, a in _BROWSER_OK)
    return ProbeResult(container=container, duration_ms=int(round(duration * 1000)), has_audio=audio is not None,
                       width=video.get("width"), height=video.get("height"), rotation=rotation,
                       video_codec=vcodec, audio_codec=acodec, needs_proxy=not browser_ok)


def _progress_parser(duration_ms: int, cb: Callable[[float], None] | None):
    rx = re.compile(r"out_time_(?:us|ms)=(\d+)")

    def on_line(line: str):
        m = rx.match(line)
        if m and cb and duration_ms > 0:
            cb(min(1.0, int(m.group(1)) / 1000 / duration_ms))
    return on_line


def _base() -> list[str]:
    s = get_settings()
    return [s.ffmpeg_path, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-threads", str(s.ffmpeg_threads)]


def extract_audio(src: Path, dst: Path, duration_ms: int, cancel=None, progress=None) -> None:
    """16 kHz mono PCM for recognition."""
    args = [*_base(), "-progress", "pipe:2", "-nostats", *_input_args(src), "-vn", "-ac", "1", "-ar", "16000",
            "-c:a", "pcm_s16le", str(dst)]
    run_cmd(args, timeout=get_settings().ffmpeg_timeout_seconds, cancel=cancel,
            on_line=_progress_parser(duration_ms, progress))


def extract_frame(src: Path, dst: Path, timestamp_ms: int, cancel=None, max_width: int | None = None) -> None:
    """Grab one frame (FFmpeg applies rotation metadata by default, so display orientation is preserved)."""
    args = [*_base(), "-ss", f"{timestamp_ms / 1000:.3f}", *_input_args(src), "-frames:v", "1", "-an"]
    if max_width:
        args += ["-vf", f"scale='min({max_width},iw)':-2"]
    args += ["-q:v", "2", "-update", "1", str(dst)]
    run_cmd(args, timeout=120, cancel=cancel)
    if not dst.is_file() or dst.stat().st_size == 0:
        raise MediaError("FRAME_NOT_AVAILABLE", "no frame at the requested time")


def detect_scene_changes(src: Path, duration_ms: int, threshold: float = 0.3, cancel=None, progress=None) -> list[int]:
    """Scene-change timestamps (ms) using FFmpeg's scene score on a downscaled stream."""
    times: list[int] = []
    rx = re.compile(r"pts_time:([0-9.]+)")
    prog = _progress_parser(duration_ms, progress)

    def on_line(line: str):
        m = rx.search(line)
        if m and "Parsed_showinfo" in line:
            times.append(int(float(m.group(1)) * 1000))
        else:
            prog(line)

    args = [*_base()[:-4], "-loglevel", "info", "-threads", str(get_settings().ffmpeg_threads), "-progress", "pipe:2",
            "-nostats", *_input_args(src), "-an", "-vf", f"scale=320:-2,select='gt(scene,{threshold})',showinfo",
            "-f", "null", "-"]
    run_cmd(args, timeout=get_settings().ffmpeg_timeout_seconds, cancel=cancel, on_line=on_line)
    return times


def make_proxy(src: Path, dst: Path, probe_result: ProbeResult, cancel=None, progress=None) -> None:
    """Browser-playable MP4 (H.264/AAC, faststart). Stream-copies when codecs already qualify."""
    copy_v = probe_result.video_codec == "h264" and probe_result.rotation == 0
    copy_a = probe_result.audio_codec in ("aac", "mp3")
    args = [*_base(), "-progress", "pipe:2", "-nostats", *_input_args(src), "-map", "0:v:0", "-map", "0:a:0?"]
    args += ["-c:v", "copy"] if copy_v else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                                             "-pix_fmt", "yuv420p", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"]
    if probe_result.has_audio:
        args += ["-c:a", "copy"] if copy_a else ["-c:a", "aac", "-b:a", "128k"]
    args += ["-movflags", "+faststart", "-f", "mp4", str(dst)]
    run_cmd(args, timeout=get_settings().ffmpeg_timeout_seconds, cancel=cancel,
            on_line=_progress_parser(probe_result.duration_ms, progress))
