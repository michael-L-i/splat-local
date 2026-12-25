"""Reconstruct a video from the command line, without the app.

    ./run.sh walkthrough.mp4
    ./run.sh walkthrough.mp4 --preset max --out ~/Desktop/kitchen

The run is an ordinary job, so the scene is also listed in the app afterwards.
"""
import argparse
import os
import shutil
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

from . import pipeline
from .doctor import run_checks
from .presets import DEFAULT_PRESET, PRESETS


def _clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def _follow(job, worker: threading.Thread, live: bool) -> None:
    """Show progress until the worker ends: one updating line in a terminal, one line per
    stage in a log."""
    started, last = time.monotonic(), None
    while worker.is_alive():
        state, _ = job.snapshot()
        if live:
            line = f"  {_clock(time.monotonic() - started)}  {state['stage']:<7}{state['progress']:>5.0%}  {state['message']}"
            width = shutil.get_terminal_size().columns - 1
            print("\r" + line.replace("\n", " ")[:width].ljust(width), end="", flush=True)
        elif state["stage"] != last:
            print(f"  {_clock(time.monotonic() - started)}  {state['stage']}", flush=True)
        last = state["stage"]
        worker.join(0.25)
    if live:
        print()


def _free_folder(path: Path) -> Path:
    """path, or path-2, path-3... so an earlier result is never overwritten."""
    candidate, n = path, 2
    while candidate.exists():
        candidate, n = path.with_name(f"{path.name}-{n}"), n + 1
    return candidate


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="./run.sh", description="Turn a video into a 3D Gaussian splat.")
    parser.add_argument("video", type=Path)
    parser.add_argument("--preset", choices=PRESETS, default=DEFAULT_PRESET)
    parser.add_argument("--poses", choices=("colmap", "da3"), default="colmap", help="pose backend")
    parser.add_argument("--out", type=Path, help="folder for the results (default: <video name>-splat)")
    args = parser.parse_args(argv)

    # run.sh changes into the checkout; paths are relative to where the user typed them.
    caller = Path(os.environ.get("SPLAT_CWD") or ".")
    video = (caller / args.video.expanduser()).resolve()
    if not video.is_file():
        print(f"No such file: {video}", file=sys.stderr)
        return 2
    broken = [c for c in run_checks() if c.required and not c.ok]
    if broken:
        for c in broken:
            print(f"{c.name}: {c.detail}\n  -> {c.fix}", file=sys.stderr)
        return 1

    wanted = args.out.expanduser() if args.out else Path(f"{video.stem}-splat")
    out = _free_folder((caller / wanted).resolve())
    job = pipeline.Job(uuid4().hex[:12], args.preset, args.poses, name=video.stem)
    job.work.mkdir(parents=True)
    shutil.copyfile(video, job.work / f"input{video.suffix or '.mp4'}")
    job.update(input_url=job.file_url(f"input{video.suffix or '.mp4'}"))

    print(f"{video.name}  ({args.preset})")
    worker = threading.Thread(target=pipeline._run_sync, args=(job,), daemon=True)
    worker.start()
    try:
        _follow(job, worker, sys.stdout.isatty())
    except KeyboardInterrupt:
        print("\nCancelling...")
        job.cancel()
        worker.join(10)
        return 130

    state, _ = job.snapshot()
    if state["stage"] != "done":
        print(f"\nFailed: {state['error'] or state['message']}", file=sys.stderr)
        return 1
    out.mkdir(parents=True)
    for artifact in state["artifacts"]:
        shutil.copyfile(job.work / "exports" / artifact["name"], out / artifact["name"])
    print(f"\nDone in {_clock(state['seconds'])}. {out}")
    for artifact in state["artifacts"]:
        print(f"  {artifact['name']:<16} {artifact['bytes'] / 1e6:8.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
