"""Local, single-writer, resumable narration. Never persist the manuscript."""

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
import wave
from array import array
from concurrent.futures import ThreadPoolExecutor

from .hardware import HW
from .normalize import normalize_japanese

LIMIT = 500_000
SPAN = 150
PACK_TARGET = 110
LAME = HW["lame"]
LAME_CMD = [LAME, "--silent", "-r", "-s", "24", "-m", "m", "-b", "64", "-t", "-", "-"]


def utterances(text):
    """Reset the talker at list boundaries, without reading list bullets."""
    for line in text.splitlines():
        line = (
            line.strip().removesuffix("\\").rstrip()
            if line.rstrip().endswith(("。\\", "！\\", "？\\"))
            else line
        )
        line = re.sub(r"^\s*・(?=\s*\S)", "", line).strip()
        if not line:
            continue
        for sentence in re.split(r"(?<=[。！？])(?=[^」』）】！？。])", line):
            for part in segments(sentence):
                if part.strip():
                    yield part.strip()


def packed_utterances(text, target=PACK_TARGET):
    """Pack adjacent short sentences within each line up to target chars, preserving line/list boundaries."""
    if target <= 0:
        yield from utterances(text)
        return
    for line in text.splitlines():
        line = (
            line.strip().removesuffix("\\").rstrip()
            if line.rstrip().endswith(("。\\", "！\\", "？\\"))
            else line
        )
        line = re.sub(r"^\s*・(?=\s*\S)", "", line).strip()
        if not line:
            continue
        parts = [
            part.strip()
            for sentence in re.split(r"(?<=[。！？])(?=[^」』）】！？。])", line)
            for part in segments(sentence)
            if part.strip()
        ]
        if len(parts) <= 1:
            yield from parts
            continue
        buf = ""
        for part in parts:
            if not buf:
                buf = part
                continue
            sep = " " if buf[-1].isascii() and part[0].isascii() else ""
            if len(buf) + len(sep) + len(part) <= target:
                buf += sep + part
            else:
                yield buf
                buf = part
        if buf:
            yield buf


def segments(text):
    text = re.sub(r"\s+", " ", text).strip()
    start = 0
    while start < len(text):
        end = min(start + SPAN, len(text))
        if end < len(text):
            for stops in ("。！？!?", "、，,；; "):
                cut = max(text.rfind(c, start + SPAN // 3, end) for c in stops)
                if cut >= 0:
                    end = cut + 1
                    break
        yield text[start:end]
        start = end


def encode_s16(pcm_bytes):
    if not LAME:
        return pcm_bytes
    result = subprocess.run(
        LAME_CMD,
        input=pcm_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=25,
        check=True,
    )
    if not result.stdout:
        raise ValueError
    return result.stdout


def encode(raw):
    samples = array("f", raw)
    pcm = array("h", (max(-32768, min(32767, round(x * 32768))) for x in samples))
    return encode_s16(pcm.tobytes())


def render(child, part):
    child.stdin.write(part.strip().encode() + b"\n")
    child.stdin.flush()
    fields = child.stdout.readline(256).split()
    if len(fields) != 5:
        raise ValueError
    count = int(fields[-1])
    if not 0 < count < 2048 * 1920:
        raise ValueError
    raw = child.stdout.read(count * 4)
    if len(raw) != count * 4:
        raise ValueError
    return encode(raw)


def _batch_size_from_command(command):
    for i, arg in enumerate(command):
        if str(arg) == "--batch" and i + 1 < len(command):
            return int(command[i + 1])
    return 0


def _feed_order(parts, start, window, desc=True):
    if window <= 1:
        yield from range(start, len(parts))
        return
    for ws in range(start, len(parts), window):
        indices = range(ws, min(ws + window, len(parts)))
        yield from sorted(
            indices, key=lambda i: (-len(parts[i]) if desc else len(parts[i]), i)
        )


class Book:
    def __init__(self, folder):
        self.folder = folder
        self.pause = threading.Event()
        self.state = {"phase": "idle"}

    def start(self, text, key, command, env, lock, stop):
        settings = os.environ if env is None else env
        pack_target = int(settings.get("KOE_PACK_TARGET", PACK_TARGET))
        use_norm = str(settings.get("KOE_NO_NORMALIZE", "0")) != "1"
        source = normalize_japanese(text) if use_norm else text
        parts = list(packed_utterances(source, pack_target))
        if not parts:
            raise ValueError
        norm_tag = "n1/" if use_norm else ""
        prefix = f"v4/{norm_tag}p{pack_target}/" if pack_target > 0 else f"v2/{norm_tag}"
        name = hashlib.sha256((prefix + key + "/" + text).encode()).hexdigest()[:24]
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.folder / (name + (".mp3" if LAME else ".pcm"))
        index = path.with_suffix(path.suffix + ".json")
        done = size = 0
        if index.exists():
            done, size = json.loads(index.read_text())
            if not 0 <= done <= len(parts) or not 0 <= size <= path.stat().st_size:
                raise ValueError
        elif path.exists() and path.stat().st_size:
            raise ValueError
        self.pause.clear()
        self.state = dict(
            phase="running",
            done=done,
            total=len(parts),
            size=size,
            preset=key,
            file=path.name if LAME else path.with_suffix(".m4a").name,
        )
        threading.Thread(
            target=self.run,
            args=(parts, path, index, command, env, lock, stop),
            daemon=True,
        ).start()

    def _run_batched(
        self, parts, out, index, child, stop, batch_size, is_s16, set_deadline, env=None
    ):
        done = self.state["done"]
        initial = done
        initial_size = out.tell()
        total = len(parts)

        # Prefix sums of utterance character lengths for accurate ETA
        cum_chars = [0] * (total + 1)
        for i, p in enumerate(parts):
            cum_chars[i + 1] = cum_chars[i] + max(1, len(p))

        self.state = dict(self.state, chars_done=cum_chars[done], seconds=0)
        sample_bytes = 2 if is_s16 else 4
        encode_fn = encode_s16 if is_s16 else encode
        max_in_flight = batch_size + max(8, batch_size // 2)
        default_window = 512
        settings = os.environ if env is None else env
        window = int(settings.get("KOE_BUCKET_WINDOW", default_window))
        desc = str(settings.get("KOE_BUCKET_ORDER", "desc")).lower() != "asc"
        # Even the last submission in the first unwritten window fits the budget.
        max_ahead = max(window * 2, batch_size * 8)

        cv = threading.Condition()
        sent = done
        received = done
        feeder_err = threading.Event()

        def feeder():
            nonlocal sent
            try:
                for idx in _feed_order(parts, initial, window, desc=desc):
                    with cv:
                        while (
                            (
                                sent - received >= max_in_flight
                                or sent - done >= max_ahead
                            )
                            and not self.pause.is_set()
                            and not stop.is_set()
                            and not feeder_err.is_set()
                        ):
                            cv.wait(timeout=0.15)
                        if self.pause.is_set() or stop.is_set() or feeder_err.is_set():
                            break
                        sent += 1
                    line = f"{idx}\t{parts[idx].strip()}\n".encode("utf-8")
                    child.stdin.write(line)
                    child.stdin.flush()
            except OSError:
                feeder_err.set()
            finally:
                try:
                    child.stdin.close()
                except OSError:
                    pass

        feed_thread = threading.Thread(target=feeder, daemon=True)
        feed_thread.start()

        start = time.monotonic()
        last_sync = start
        unsynced = 0
        pending = {}
        received_chars = 0

        def commit_checkpoint():
            nonlocal last_sync, unsynced
            out.flush()
            os.fsync(out.fileno())
            tmp = index.with_suffix(".tmp")
            tmp.write_text(json.dumps([done, out.tell()]))
            tmp.replace(index)
            last_sync = time.monotonic()
            unsynced = 0

        # Count out-of-order audio for ETA, but expose only the written prefix for resume.
        def update_eta():
            rem_chars = cum_chars[total] - cum_chars[initial] - received_chars
            elapsed = max(1e-6, time.monotonic() - start)
            eta = elapsed * rem_chars / received_chars if received_chars else 0.0
            self.state = dict(
                self.state,
                seconds=round(eta),
            )

        def update_written():
            done_chars = cum_chars[done] - cum_chars[initial]
            rem_chars = cum_chars[total] - cum_chars[done]
            written_now = out.tell() - initial_size
            est_rem_bytes = (
                (written_now * rem_chars / done_chars)
                if done_chars > 0 and written_now > 0
                else ((total - done) * out.tell() / done if done > 0 else 0.0)
            )
            available = shutil.disk_usage(self.folder).free - HW["min_free_gb"] * 1e9
            self.state = dict(
                self.state,
                done=done,
                size=out.tell(),
                chars_done=cum_chars[done],
                low_space=(est_rem_bytes > available),
            )

        def drain_ready(wait_all=False):
            nonlocal done, unsynced
            while done in pending:
                fut = pending[done]
                # Reserve a full batch of input before blocking on another header.
                # Otherwise the feeder and reader could both wait on a ready MP3.
                if not wait_all and len(pending) <= max_ahead - batch_size:
                    if not fut.done():
                        break
                pending.pop(done)
                block = fut.result()
                out.write(block)
                unsynced += 1
                with cv:
                    done += 1
                    cv.notify_all()
                now = time.monotonic()
                if unsynced >= 16 or (now - last_sync) >= 2.0:
                    commit_checkpoint()
                update_written()

        with ThreadPoolExecutor(max_workers=3) as pool:
            try:
                while True:
                    hdr = child.stdout.readline(256)
                    if not hdr or (stop.is_set() and not hdr.endswith(b"\n")):
                        break
                    fields = hdr.split()
                    if len(fields) != 2:
                        raise ValueError
                    idx = int(fields[0])
                    count = int(fields[1])
                    if not (initial <= idx < total) or not (0 < count < 2048 * 1920):
                        raise ValueError
                    nbytes = count * sample_bytes
                    raw = child.stdout.read(nbytes)
                    if len(raw) != nbytes:
                        if stop.is_set():
                            break
                        raise ValueError
                    set_deadline(time.monotonic() + 300)
                    if idx < done or idx in pending:
                        raise ValueError
                    pending[idx] = pool.submit(encode_fn, raw)
                    with cv:
                        received += 1
                        cv.notify_all()
                    received_chars += len(parts[idx])
                    update_eta()
                    drain_ready(wait_all=False)
                feed_thread.join(timeout=6)
                if feeder_err.is_set() and not stop.is_set():
                    raise ValueError
                drain_ready(wait_all=True)
                if unsynced > 0:
                    commit_checkpoint()
                    update_written()
                interrupted = self.pause.is_set() or stop.is_set()
                if not interrupted and (pending or done < total):
                    raise ValueError
                rc = child.wait(timeout=10)
                if rc != 0 and not stop.is_set():
                    raise ValueError
            except Exception:
                feeder_err.set()
                with cv:
                    cv.notify_all()
                if unsynced > 0:
                    try:
                        commit_checkpoint()
                        update_written()
                    except OSError:
                        pass
                raise

        return done

    def run(self, parts, path, index, command, env, lock, stop):
        child = None
        phase = "error"
        try:
            done, size = self.state["done"], self.state["size"]
            path.touch(mode=0o600, exist_ok=True)
            if done == len(parts):
                phase = "done"
                return
            batch_size = _batch_size_from_command(command)
            is_s16 = any(str(a) == "--s16" for a in command)
            with path.open("r+b") as out:
                out.truncate(size)
                out.seek(size)
                child = subprocess.Popen(
                    command,
                    cwd=self.folder.parent,
                    env=env,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )

                deadline = time.monotonic() + 300

                def set_deadline(val):
                    nonlocal deadline
                    deadline = val

                def monitor():
                    while child.poll() is None:
                        if stop.wait(0.25) or time.monotonic() > deadline:
                            child.send_signal(signal.SIGINT)
                            return

                threading.Thread(target=monitor, daemon=True).start()
                float(child.stdout.readline(128))
                if batch_size > 0:
                    done = self._run_batched(
                        parts,
                        out,
                        index,
                        child,
                        stop,
                        batch_size,
                        is_s16,
                        set_deadline,
                        env,
                    )
                else:
                    start = time.monotonic()
                    initial = done
                    while (
                        done < len(parts)
                        and not self.pause.is_set()
                        and not stop.is_set()
                    ):
                        deadline = time.monotonic() + 300
                        block = render(child, parts[done])
                        out.write(block)
                        out.flush()
                        os.fsync(out.fileno())
                        tmp = index.with_suffix(".tmp")
                        tmp.write_text(json.dumps([done + 1, out.tell()]))
                        tmp.replace(index)
                        done += 1
                        remaining = len(parts) - done
                        eta = (time.monotonic() - start) * remaining / (done - initial)
                        available = (
                            shutil.disk_usage(self.folder).free
                            - HW["min_free_gb"] * 1e9
                        )
                        self.state = dict(
                            self.state,
                            done=done,
                            size=out.tell(),
                            seconds=round(eta),
                            low_space=(remaining * out.tell() / done > available),
                        )
                phase = "done" if done == len(parts) else "paused"
        except (OSError, ValueError, OverflowError, subprocess.SubprocessError):
            pass
        finally:
            try:
                if child:
                    try:
                        child.stdin.close()
                    except OSError:
                        pass
                    try:
                        child.stdout.close()
                    except OSError:
                        pass
                    child.wait(timeout=6)
            except (OSError, subprocess.TimeoutExpired):
                if child.poll() is None:
                    child.send_signal(signal.SIGINT)
                    try:
                        child.wait(timeout=6)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait()
            finally:
                if phase == "done" and not LAME:
                    try:
                        wav = path.with_suffix(".wav")
                        with wave.open(str(wav), "wb") as dest, path.open("rb") as src:
                            dest.setparams((1, 2, 24000, 0, "NONE", ""))
                            for chunk in iter(lambda: src.read(1048576), b""):
                                dest.writeframesraw(chunk)
                        tmp = path.with_suffix(".partial.m4a")
                        tmp.unlink(missing_ok=True)
                        subprocess.run(
                            [
                                HW["afconvert"],
                                "-f",
                                "m4af",
                                "-d",
                                "aac",
                                "-b",
                                "64000",
                                wav,
                                tmp,
                            ],
                            check=True,
                        )
                        tmp.replace(path.with_suffix(".m4a"))
                        self.state["size"] = path.with_suffix(".m4a").stat().st_size
                    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
                        phase = "error"
                    finally:
                        path.with_suffix(".wav").unlink(missing_ok=True)
                self.state = dict(self.state, phase=phase)
                lock.release()
