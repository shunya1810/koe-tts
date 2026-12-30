import argparse
import errno
import json
import math
import os
import subprocess
import sys
from pathlib import Path

from . import audio, book
from . import server as app
from .hardware import HW


def main():
    parser = argparse.ArgumentParser(prog="koe-tts")
    sub = parser.add_subparsers(required=True, dest="action")
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8733)
    serve.add_argument("--api", action="store_true")
    serve.add_argument("--open", action="store_true")
    speak = sub.add_parser("speak")
    speak.add_argument("text")
    speak.add_argument("-o", type=Path, default=Path("out.wav"))
    long = sub.add_parser("book")
    long.add_argument("input", type=Path)
    long.add_argument("-o", type=Path, required=True)
    long.add_argument("--batch", type=int, default=HW["book_batch"])
    doctor = sub.add_parser("doctor")
    for cmd in (serve, speak, long, doctor):
        cmd.add_argument("--engine-path", type=Path, default=app.RUNNER)
        cmd.add_argument("--models-dir", type=Path, default=app.WORK)
        cmd.add_argument("--output-dir", type=Path, default=app.BOOK.folder)
        cmd.add_argument("--max-rss-gb", type=float, default=HW["rss_limit_gb"])
        cmd.add_argument("--min-free-gb", type=float, default=HW["min_free_gb"])
    for cmd in (speak, long):
        cmd.add_argument("--preset", type=str.upper, choices=app.PRESETS)
        cmd.add_argument("--no-normalize", action="store_true")
    args = parser.parse_args()
    if not all(
        math.isfinite(x) and x >= 0 for x in (args.max_rss_gb, args.min_free_gb)
    ):
        parser.error("Memory and disk limits must be finite nonnegative numbers")
    app.RUNNER = args.engine_path.resolve()
    app.WORK = args.models_dir.resolve()
    app.BOOK.folder = args.output_dir.resolve()
    HW.update(rss_limit_gb=args.max_rss_gb, min_free_gb=args.min_free_gb)
    app.GUARD.extend(
        ["--max-rss-gb", str(args.max_rss_gb), "--min-free-gb", str(args.min_free_gb)]
    )
    if args.action == "doctor":
        print(
            json.dumps(
                dict(
                    HW,
                    engine=app.RUNNER.is_file(),
                    models=app.available(),
                    directory=str(app.WORK),
                ),
                indent=2,
            )
        )
        return
    try:
        if args.action == "serve":
            return app.serve(args.host, args.port, args.api, args.open)
        key = args.preset or next(iter(app.available()), HW["preset"])
        app.check_ready(key)
        args.o.parent.mkdir(parents=True, exist_ok=True)
        if args.action == "speak":
            data, key = app.sanitize(
                dict(text=args.text, preset=key, normalize=not args.no_normalize), 4096
            )
            result = subprocess.run(
                [*app.GUARD, app.RUNNER, *app.model_files(key), "0.08", "--pcm"],
                env=app.clean_env(),
                input=data,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            if result.returncode:
                raise RuntimeError(result.stderr.decode(errors="replace")[-800:])
            args.o.write_bytes(audio.encode(result.stdout, "wav"))
        else:
            if not 1 <= args.batch <= 128:
                parser.error("--batch must be 1..128")
            manuscript = args.input.read_text(encoding="utf-8-sig")
            if args.no_normalize:
                os.environ["KOE_NO_NORMALIZE"] = "1"
            app.sanitize(
                dict(text=manuscript, preset=key, normalize=not args.no_normalize),
                book.LIMIT,
            )
            target = args.o if book.LAME else args.o.with_suffix(".m4a")
            if target.suffix.lower() != (".mp3" if book.LAME else ".m4a"):
                parser.error("Use .mp3 for LAME")
            if target.resolve() == args.input.resolve():
                parser.error("Choose a separate output file")
            job = book.Book(target.parent.resolve())
            app.LOCK.acquire()
            app.start_book(manuscript, key, args.batch, job)
            try:
                while not app.LOCK.acquire(timeout=1):
                    print(job.state, flush=True)
            except KeyboardInterrupt:
                job.pause.set()
                app.LOCK.acquire()
                raise SystemExit("Paused. Repeat the same command to resume.")
            if job.state["phase"] != "done":
                raise RuntimeError("Narration stopped. Check disk and memory limits.")
            path = job.folder / job.state["file"]
            if path != target.resolve():
                path.replace(target)
                path.with_suffix(".mp3.json" if book.LAME else ".pcm.json").unlink(
                    missing_ok=True
                )
                if not book.LAME:
                    path.with_suffix(".pcm").unlink(missing_ok=True)
            args.o = target
        print(args.o)
    except OSError as exc:
        if args.action == "serve" and exc.errno == errno.EADDRINUSE:
            sys.exit(f"Port {args.port} is busy. Choose another --port.")
        sys.exit(str(exc))
    except (ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc) or "Invalid input")


if __name__ == "__main__":
    main()
