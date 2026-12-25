"""Check that every tool the pipeline shells out to actually runs.

Being installed is not enough: a Homebrew upgrade of a codec library leaves an
`ffmpeg` on PATH that dies in the dynamic loader, and a virtualenv whose folder
moved keeps launchers that point at a Python that is gone. So each check runs
the tool instead of looking for it.

    ./run.sh doctor
"""
import importlib.util
import platform
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass

from .stages.export import SPLAT_TRANSFORM
from .stages.train_brush import _resolve_bin

MIN_FREE_GB = 10


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str
    fix: str = ""
    required: bool = True


def _runs(cmd: list[str], timeout: float = 30) -> tuple[bool, str]:
    """Whether cmd exits cleanly, and the most telling line of what it printed."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, "not found"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    lines = [line.strip() for line in (proc.stdout + "\n" + proc.stderr).splitlines() if line.strip()]
    first = lines[0] if lines else ""
    if proc.returncode != 0:
        return False, first or f"exited with status {proc.returncode}"
    return True, first


def _check_media_tool(name: str) -> Check:
    ok, detail = _runs([name, "-version"])
    if ok:
        return Check(name, True, " ".join(detail.split()[:3]))
    found = shutil.which(name) is not None
    return Check(
        name, False,
        f"installed but does not start: {detail}" if found else "not found",
        "brew upgrade ffmpeg" if found else "brew install ffmpeg",
    )


def _check_module(name: str, module: str) -> Check:
    ok = importlib.util.find_spec(module) is not None
    return Check(name, ok, "installed" if ok else "not installed", "" if ok else "uv sync")


def _check_brush() -> Check:
    ok, detail = _runs([_resolve_bin(), "--version"])
    return Check("brush", ok, detail, "" if ok else "./setup.sh")


def _check_node() -> Check:
    ok, detail = _runs(["node", "--version"])
    fix = "brew install node"
    if ok:
        major = detail.lstrip("v").split(".")[0]
        if major.isdigit() and int(major) < 22:
            ok, detail = False, f"{detail} is too old for {SPLAT_TRANSFORM}"
            fix = "brew upgrade node  (22 or newer)"
    return Check(
        "node", ok,
        detail if ok else f"{detail}; exports will be .ply only",
        "" if ok else fix, required=False,
    )


def _check_disk() -> Check:
    free = shutil.disk_usage(".").free / 1e9
    ok = free >= MIN_FREE_GB
    return Check(
        "disk", ok, f"{free:.0f} GB free",
        "" if ok else f"free up space: a run can use several GB (want {MIN_FREE_GB} GB)",
        required=False,
    )


def _check_platform() -> Check:
    ok = sys.platform == "darwin" and platform.machine() == "arm64"
    return Check(
        "platform", ok, f"{platform.system()} {platform.machine()}",
        "" if ok else "the native pipeline is only tested on Apple Silicon Macs", required=False,
    )


def run_checks() -> list[Check]:
    return [
        _check_platform(),
        _check_media_tool("ffmpeg"),
        _check_media_tool("ffprobe"),
        _check_module("colmap", "pycolmap"),
        _check_module("sharp-frames", "sharp_frames"),
        _check_brush(),
        _check_node(),
        _check_disk(),
    ]


def report() -> dict:
    """The checks as JSON for the app. `ok` means a reconstruction can run."""
    checks = run_checks()
    return {
        "ok": all(c.ok for c in checks if c.required),
        "checks": [asdict(c) for c in checks],
    }


def main() -> int:
    checks = run_checks()
    width = max(len(c.name) for c in checks)
    for c in checks:
        mark = "ok  " if c.ok else ("FAIL" if c.required else "warn")
        print(f"  {mark}  {c.name.ljust(width)}  {c.detail}")
        if c.fix:
            print(f"        {' ' * width}  -> {c.fix}")
    broken = [c.name for c in checks if c.required and not c.ok]
    print(f"\nNot ready: fix {', '.join(broken)}." if broken else "\nReady to reconstruct.")
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
