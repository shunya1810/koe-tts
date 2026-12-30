"""Private local form for the native host. No model or audio files served."""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import audio, book
from .hardware import HW
from .normalize import normalize_japanese

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "models"
HOST = "127.0.0.1"
PORT = 8733
ORIGIN = f"http://{HOST}:{PORT}"
BUNDLED = ROOT.name == "Resources" and ROOT.parent.name == "Contents"
ENGINE = ROOT.parent / "MacOS" if BUNDLED else ROOT / "build"
RUNNER = Path(os.getenv("KOE_TTS_ENGINE", ENGINE / "koe-tts-engine"))
WEB = Path(os.getenv("KOE_TTS_WEB_DIR", ROOT / "web"))
SUPPORT = Path.home() / "Library/Application Support/koe-tts" if BUNDLED else ROOT
PRESETS = {"BF16": "bf16", "Q8": "q8", "F": "policy-F"}
BOOK_BATCH = dict.fromkeys(PRESETS, HW["book_batch"])
BOOK_MAX_SEQ = str(HW["book_max_seq"])
SPEAK_MAX_SEQ = "768"
BOOK_ANE_CPU_THREADS = str(HW["ane_cpu_threads"])
API = False
GUARD = [sys.executable, ROOT / "koe_tts/guard.py"]
SPEAK_IDLE_TIMEOUT = 180.0
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/ui.css": ("ui.css", "text/css; charset=utf-8"),
    "/ui.js": ("ui.js", "text/javascript; charset=utf-8"),
    "/mark.svg": ("mark.svg", "image/svg+xml"),
}
TOKEN = secrets.token_urlsafe(32)
LOCK = threading.Lock()
STOP = threading.Event()
FRAME_SIZE = 1920 * 4
MAX_LENGTH = book.SPAN
BOOK = book.Book(SUPPORT / "output/narration")


def available():
    return [
        k
        for k in dict.fromkeys([HW["preset"], "Q8", "BF16", "F"])
        if all(f.is_file() for f in model_files(k))
    ]


def check_ready(key):
    if HW["rss_limit_gb"] <= 0:
        raise RuntimeError("Memory guard: --max-rss-gb must be positive")
    if not all(f.is_file() for f in model_files(key)):
        raise RuntimeError(
            f"Missing {key} files in {WORK / PRESETS[key]}. Run scripts/setup.sh --download-models"
        )
    if not RUNNER.is_file():
        raise RuntimeError("Run scripts/setup.sh --no-models to build the engine")
    free = shutil.disk_usage(ROOT).free / 1e9
    if free < HW["min_free_gb"]:
        raise RuntimeError(
            f"Disk guard: {free:.1f} GB free, need {HW['min_free_gb']} GB"
        )


def model_files(key):
    folder = WORK / PRESETS[key]
    return folder / "talker.gguf", folder / "codec.gguf"


def clean_env(max_seq=SPEAK_MAX_SEQ, extra=None):
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("GGML_", "KOE_API_"))
    }
    env["KOE_CACHE"] = str(SUPPORT / "build/ane-cache")
    if max_seq:
        env.setdefault("KOE_MAX_SEQ_LEN", str(max_seq))
    if extra:
        for key, value in extra.items():
            env.setdefault(key, value)
    return env


def sanitize(payload, limit=MAX_LENGTH, normalize=True):
    if type(payload) is not dict or not isinstance(payload.get("text"), str):
        raise ValueError
    preset = payload.get("preset")
    if not isinstance(preset, str) or preset not in PRESETS:
        raise ValueError
    value = payload["text"]
    if not 0 < len(value) <= limit:
        raise ValueError
    value = re.sub(r"\s+", " ", value).strip()
    # Do not allow control tokens to alter the prompt.
    if not value or "\x00" in value or "<|" in value or "|>" in value:
        raise ValueError
    use_norm = (
        normalize
        and payload.get("normalize", True) is not False
        and os.environ.get("KOE_NO_NORMALIZE", "0") != "1"
    )
    source = normalize_japanese(payload["text"]) if use_norm else payload["text"]
    parts = list(book.utterances(source))
    if not parts:
        raise ValueError
    return ("\n".join(parts) + "\n").encode("utf-8"), preset


def _read_exact(fd, nbytes, connection, deadline):
    buf = bytearray()
    while len(buf) < nbytes:
        if STOP.is_set():
            raise RuntimeError("stopped")
        if time.monotonic() > deadline:
            raise TimeoutError
        ready, _, _ = select.select([connection, fd], [], [], 0.2)
        if connection in ready and not connection.recv(1, socket.MSG_PEEK):
            raise ConnectionAbortedError
        if fd not in ready:
            continue
        chunk = os.read(fd, nbytes - len(buf))
        if not chunk:
            raise RuntimeError(
                f"Engine exited. Check RAM (limit {HW['rss_limit_gb']} GB), swap and disk space."
            )
        buf.extend(chunk)
    return bytes(buf)


def _read_line(fd, connection, deadline, limit=128):
    buf = bytearray()
    while len(buf) < limit:
        b = _read_exact(fd, 1, connection, deadline)
        buf.extend(b)
        if b == b"\n":
            return bytes(buf)
    raise ValueError("line too long")


class ResidentSpeaker:
    """Keep a single guarded koe-tts-engine child warm for short /speak requests."""

    def __init__(self):
        self.child = None
        self.preset = None
        self.last_used = 0.0

    def close(self):
        child = self.child
        self.child = None
        self.preset = None
        if not child:
            return
        try:
            if child.stdin:
                child.stdin.close()
        except OSError:
            pass
        try:
            if child.poll() is None:
                child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            if child.poll() is None:
                child.send_signal(signal.SIGINT)
                try:
                    child.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=2)
        finally:
            try:
                if child.stdout:
                    child.stdout.close()
            except OSError:
                pass

    def ensure(self, preset, connection, deadline):
        if (
            self.child is not None
            and self.child.poll() is None
            and self.preset == preset
        ):
            return self.child
        self.close()
        talker, codec = model_files(preset)
        cmd = [
            *GUARD,
            RUNNER,
            talker,
            codec,
            "0.08",
            "--pcm-framed",
        ]
        child = subprocess.Popen(
            cmd,
            cwd=ROOT,
            env=clean_env(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            bufsize=0,
        )
        self.child = child
        self.preset = preset
        try:
            line = _read_line(child.stdout.fileno(), connection, deadline)
            float(line)
        except Exception:
            self.close()
            raise
        self.last_used = time.monotonic()
        return child

    def reap_if_idle(self):
        if self.child is None:
            return
        if time.monotonic() - self.last_used < SPEAK_IDLE_TIMEOUT:
            return
        if LOCK.acquire(blocking=False):
            try:
                if self.child is not None and (
                    time.monotonic() - self.last_used >= SPEAK_IDLE_TIMEOUT
                ):
                    self.close()
            finally:
                LOCK.release()


SPEAKER = ResidentSpeaker()


def _idle_reaper():
    while not STOP.wait(15.0):
        SPEAKER.reap_if_idle()


def _pack_utterances(lines, min_chars=20, max_chars=MAX_LENGTH):
    """Merge adjacent short utterances so Qwen3-TTS avoids isolated short-sentence hallucinations."""
    packed = []
    buf = ""
    for raw in lines:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        if not text:
            continue
        if not buf:
            buf = text
            continue
        sep = " " if buf[-1].isascii() and text[0].isascii() else ""
        if len(buf) < min_chars and len(buf) + len(sep) + len(text) <= max_chars:
            buf += sep + text
        else:
            packed.append(buf)
            buf = text
    if buf:
        if packed:
            sep = " " if packed[-1][-1].isascii() and buf[0].isascii() else ""
            if (
                len(buf) < min_chars
                and len(packed[-1]) + len(sep) + len(buf) <= max_chars
            ):
                packed[-1] += sep + buf
            else:
                packed.append(buf)
        else:
            packed.append(buf)
    return [s.encode("utf-8") for s in packed]


def generate(data, preset, connection):
    """Stream raw PCM from the resident guarded worker. Tear down on abort or error."""
    lines = _pack_utterances([ln for ln in data.splitlines() if ln])
    if not lines:
        raise ValueError("empty input")
    deadline = time.monotonic() + 240 * min(6, len(lines))
    child = SPEAKER.ensure(preset, connection, deadline)
    fd = child.stdout.fileno()
    size = 0
    ok = False
    try:
        for ln in lines:
            child.stdin.write(ln + b"\n")
            child.stdin.flush()
            while True:
                hdr = _read_exact(fd, 4, connection, deadline)
                nbytes = struct.unpack("<I", hdr)[0]
                if nbytes == 0:
                    break
                if nbytes > 2048 * FRAME_SIZE:
                    raise RuntimeError("oversized frame")
                remaining = nbytes
                while remaining > 0:
                    want = min(remaining, 65536)
                    chunk = _read_exact(fd, want, connection, deadline)
                    size += len(chunk)
                    remaining -= len(chunk)
                    yield chunk
        if size == 0 or size % FRAME_SIZE:
            raise RuntimeError("incomplete synthesis")
        SPEAKER.last_used = time.monotonic()
        ok = True
    finally:
        if not ok or STOP.is_set() or child.poll() is not None:
            SPEAKER.close()


def start_book(text, key, requested, job):
    if not book.LAME and not HW["afconvert"]:
        raise RuntimeError("Install LAME or restore /usr/bin/afconvert")
    # Never keep a resident /speak model loaded alongside /book.
    SPEAKER.close()
    n_parts = max(1, len(list(book.packed_utterances(text))))
    batch = min(requested, n_parts)
    env = clean_env(
        BOOK_MAX_SEQ,
        {
            "KOE_ANE_CODEC": "1",
            "KOE_ANE_CPU_THREADS": BOOK_ANE_CPU_THREADS,
            "KOE_BUCKET_ORDER": "desc",
            "KOE_BUCKET_WINDOW": os.getenv("KOE_BUCKET_WINDOW", "512"),
        },
    )
    cmd = [
        *GUARD,
        RUNNER,
        *model_files(key),
        "0",
        "--batch",
        str(batch),
        "--s16",
    ]
    job.start(text, key, cmd, env, LOCK, STOP)


class LocalUI(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "koe-tts"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(12)

    def log_message(self, fmt, *args):
        # Never log prompt text, paths, or session tokens.
        pass

    def headers_for(self, status, mime, length=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; connect-src 'self'; "
            "style-src 'self' 'unsafe-inline'; media-src 'self' blob:; "
            "img-src 'self' data:; object-src 'none'; base-uri 'none'; "
            "frame-ancestors 'none'; form-action 'self'",
        )
        if length is None:
            self.send_header("Transfer-Encoding", "chunked")
        else:
            self.send_header("Content-Length", str(length))
        self.end_headers()

    def local(self):
        return self.headers.get_all("Host") == [self.origin().split("//")[1]]

    def origin(self):
        # A wildcard bind is reached through a specific interface, never trust arbitrary Host.
        if HOST == "0.0.0.0":
            return (
                f"http://{self.connection.getsockname()[0]}:{self.server.server_port}"
            )
        return ORIGIN

    def reject(self, status, message=None):
        self.close_connection = True
        self.json_response(
            {"error": {"message": message or self.responses[status][0]}}, status
        )

    def json_response(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.headers_for(status, "application/json", len(body))
        self.wfile.write(body)

    def authorized(self):
        if not API:
            self.reject(404)
            return False
        key = os.getenv("KOE_API_KEY")
        if key and not hmac.compare_digest(
            self.headers.get("Authorization", "").encode(), ("Bearer " + key).encode()
        ):
            self.reject(401)
            return False
        return True

    def speech(self):
        if not self.authorized():
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if (
                not 0 < size <= 65536
                or self.headers.get("Transfer-Encoding")
                or self.headers.get_content_type() != "application/json"
            ):
                return self.reject(400)
            req = json.loads(self.rfile.read(size))
            if not isinstance(req, dict) or req.get("voice", "default") != "default":
                raise ValueError
            fmt = req.get("response_format", "wav")
            if fmt not in ("mp3", "wav", "pcm"):
                raise ValueError
            key = req.get("model", "longtail-tts").upper()
            if key == "LONGTAIL-TTS":
                key = next(iter(available()), HW["preset"])
            data, key = sanitize(
                dict(
                    text=req["input"],
                    preset=key,
                    normalize=req.get("normalize", True),
                ),
                4096,
            )
        except (KeyError, ValueError, AttributeError, RecursionError):
            return self.reject(
                400, "Check model, input (1–4096 characters), voice and response_format"
            )
        if not LOCK.acquire(False):
            return self.reject(409)
        try:
            check_ready(key)
            body = audio.encode(b"".join(generate(data, key, self.connection)), fmt)
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
            return self.reject(503, str(exc) or "Check memory and disk limits")
        finally:
            LOCK.release()
        self.headers_for(
            200,
            {
                "wav": "audio/wav",
                "mp3": "audio/mpeg",
                "pcm": "application/octet-stream",
            }[fmt],
            len(body),
        )
        self.wfile.write(body)

    def do_GET(self):
        if (
            not self.local()
            or self.headers.get("Origin", self.origin()) != self.origin()
        ):
            return self.reject(403)
        if self.path == "/health":
            return self.json_response(
                dict(
                    hardware=HW,
                    presets=available(),
                    engine=RUNNER.is_file(),
                    book_format="MP3" if book.LAME else "M4A",
                )
            )
        if self.path == "/v1/models":
            if self.authorized():
                self.json_response(
                    dict(
                        object="list",
                        data=[
                            dict(
                                id=k.lower(),
                                object="model",
                                created=0,
                                owned_by="local",
                            )
                            for k in available()
                        ],
                    )
                )
            return
        if self.path == "/ping":
            body = b"koe-tts-v1"
            mime = "text/plain"
        elif self.path in ASSETS:
            filename, mime = ASSETS[self.path]
            body = (WEB / filename).read_bytes()
            if self.path == "/":
                body = body.replace(b"__PAGE_TOKEN__", TOKEN.encode()).replace(
                    b"__PRESETS__", ",".join(available()).encode()
                )
        else:
            return self.reject(404)
        self.headers_for(200, mime, len(body))
        self.wfile.write(body)

    def progress(self):
        body = json.dumps(BOOK.state).encode()
        self.headers_for(200, "application/json", len(body))
        self.wfile.write(body)

    def do_POST(self):
        if self.path == "/v1/audio/speech":
            if (
                not self.local()
                or self.headers.get("Origin", self.origin()) != self.origin()
            ):
                return self.reject(403)
            return self.speech()
        if self.path not in ("/speak", "/book", "/progress", "/pause", "/folder"):
            return self.reject(404)
        if (
            not self.local()
            or self.headers.get_all("Origin") != [self.origin()]
            or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
            or not hmac.compare_digest(
                self.headers.get("X-Local-Form", "").encode(), TOKEN.encode()
            )
        ):
            return self.reject(403)
        if self.headers.get_content_type() != "application/json" or self.headers.get(
            "Transfer-Encoding"
        ):
            return self.reject(415)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 1 <= size <= (6_000_000 if self.path == "/book" else 8192):
                return self.reject(413)
            payload = json.loads(self.rfile.read(size).decode("utf-8"))
            if self.path in ("/progress", "/pause", "/folder"):
                if self.path == "/pause":
                    BOOK.pause.set()
                if self.path == "/folder" and BOOK.folder.is_dir():
                    subprocess.Popen(["/usr/bin/open", BOOK.folder])
                return self.progress()
            data, key = sanitize(
                payload, book.LIMIT if self.path == "/book" else MAX_LENGTH
            )
        except (ValueError, RecursionError):
            return self.reject(400)
        try:
            check_ready(key)
        except RuntimeError as exc:
            return self.reject(503, str(exc))
        if not LOCK.acquire(blocking=False):
            return self.reject(409)
        if self.path == "/book":
            try:
                start_book(payload["text"], key, BOOK_BATCH[key], BOOK)
            except (ValueError, OSError, RuntimeError, TypeError) as exc:
                LOCK.release()
                return self.reject(
                    503, str(exc) or "Check the narration checkpoint and output folder"
                )
            return self.progress()
        started = False
        stream = generate(data, key, self.connection)
        try:
            for block in stream:
                if not started:
                    self.headers_for(200, "application/octet-stream")
                    started = True
                self.wfile.write(b"%x\r\n" % len(block) + block + b"\r\n")
            self.wfile.write(b"0\r\n\r\n")
        except (OSError, RuntimeError, subprocess.SubprocessError):
            self.close_connection = True
            if not started:
                self.reject(503, "Check available memory, disk space and engine status")
        finally:
            try:
                stream.close()
            finally:
                LOCK.release()


class PrivateHTTP(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def shutdown(signum, frame):
    raise KeyboardInterrupt


def serve(host, port, api=False, launch=False):
    global HOST, PORT, ORIGIN, API
    HOST, PORT = host, port
    API = api or os.getenv("KOE_ENABLE_API") == "1"
    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)
    threading.Thread(target=_idle_reaper, daemon=True).start()
    with PrivateHTTP((HOST, PORT), LocalUI) as server:
        ORIGIN = f"http://{HOST}:{server.server_port}"
        print("koe-tts", ORIGIN, flush=True)
        if launch:
            webbrowser.open(ORIGIN.replace("://0.0.0.0:", "://127.0.0.1:"))
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            STOP.set()
            if LOCK.acquire(timeout=8):
                try:
                    SPEAKER.close()
                finally:
                    LOCK.release()
