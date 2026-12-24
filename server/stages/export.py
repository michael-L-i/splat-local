import json
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from ..pipeline import JobCancelled, run_subprocess
from . import flythrough

# Pinned, along with the formats below. An unpinned npx picks up new major output formats the
# day they ship: 3.x started writing SOG v3 and SPZ v4 by default, which the vendored Spark
# draws as smeared splats and refuses to open, respectively. Bump this together with Spark.
SPLAT_TRANSFORM = "@playcanvas/splat-transform@3.13.1"
_NPX_CMD = ["npx", "--yes", SPLAT_TRANSFORM]
_FORMAT_FLAGS = ["--sog-version", "2", "--spz-version", "3"]

# Ceilings, not expectations: a 136K-splat scene converts in seconds and stats take ~0.1s.
# They exist so a wedged splat-transform can never sit on a job forever.
_TRANSFORM_TIMEOUT = 900
_STATS_TIMEOUT = 120
# The first call downloads the package, which takes longer than running it.
_INSTALL_TIMEOUT = 180

# The archive is what the user downloads and keeps: full resolution, SH3, and only
# NaN/Inf/degenerate gaussians removed. No quality decision is ever applied here.
_ARCHIVE_NAMES = ("scene.ply", "scene.spz")

# The view artifact is what the browser loads: same splats, compressed and reordered so they
# are quick to load and render.
_VIEW_NAME = "scene-view.sog"

# For sharing: the scene and a viewer in one HTML file that works offline, and a video.
_HTML_NAME = "scene.html"
_VIDEO_NAME = "flythrough.mp4"


def _step_of(p: Path) -> int:
    m = re.search(r"export_(\d+)\.ply", p.name)
    return int(m.group(1)) if m else -1


def _npx_available() -> bool:
    try:
        subprocess.run(_NPX_CMD + ["--version"], capture_output=True, text=True, timeout=_INSTALL_TIMEOUT, check=True)
        return True
    except Exception:
        return False


def _transform(job, name: str, args: list[str]) -> bool:
    """Publish a successful conversion atomically, preserving any existing output."""
    target = Path(args[-1])
    try:
        with TemporaryDirectory(dir=target.parent, prefix=".export-") as temp:
            output = Path(temp) / target.name  # Keep the extension for format detection.
            run_subprocess(job, _NPX_CMD + ["-w", *_FORMAT_FLAGS, *args[:-1], str(output)], timeout=_TRANSFORM_TIMEOUT)
            if not output.is_file() or output.stat().st_size == 0:
                raise RuntimeError("conversion produced no data")
            job.check_cancelled()
            output.replace(target)
        return True
    except JobCancelled:
        raise
    except Exception:
        job.update(message=f"splat-transform failed for {name}, skipping")
        return False


def _stats(job, path: Path) -> dict | None:
    """Splat count and fill ratio (average overdraw layers per pixel) for one artifact."""
    try:
        proc = run_subprocess(
            job, _NPX_CMD + ["-q", str(path), "--stats", "json", "null"], timeout=_STATS_TIMEOUT
        )
        data = json.loads(proc.stdout)
    except JobCancelled:
        raise
    except Exception:
        return None
    lods = data.get("stats") or [{}]
    return {"gaussians": data.get("numGaussians"), "fill_ratio": lods[0].get("fillRatio")}


def _share(job, scene: Path, exports_dir: Path, cameras: list[dict]) -> list[Path]:
    """Build the files meant for sending to someone. Extras: a failure here only skips them."""
    made = []
    job.update(message="building shareable page", progress=0.7)
    settings = exports_dir / ".viewer-settings.json"
    settings.write_text(json.dumps(flythrough.viewer_settings(cameras)))
    try:
        if _transform(job, _HTML_NAME, [
            "--viewer-settings", str(settings),
            str(scene),
            "--filter-nan",
            str(exports_dir / _HTML_NAME),
        ]):
            made.append(exports_dir / _HTML_NAME)
    finally:
        settings.unlink(missing_ok=True)

    job.update(message="rendering fly-through video", progress=0.75)
    try:
        flythrough.render_video(job, _NPX_CMD, scene, cameras, exports_dir / _VIDEO_NAME)
        made.append(exports_dir / _VIDEO_NAME)
    except JobCancelled:
        raise
    except Exception:
        job.update(message="fly-through video failed, skipping")
    return made


def run(job, work: Path, preset):
    checkpoints = sorted((work / "checkpoints").glob("export_*.ply"), key=_step_of)
    if not checkpoints:
        raise RuntimeError("no trained checkpoint to export")
    checkpoint = checkpoints[-1]

    exports_dir = work / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    scene_ply = exports_dir / "scene.ply"
    shutil.copyfile(checkpoint, scene_ply)
    files = [scene_ply]

    job.update(message="exporting scene", progress=0.3)

    stats: dict[str, dict] = {}
    view_path = exports_dir / _VIEW_NAME

    if not _npx_available():
        job.update(message="Node 22+ not available: exporting scene.ply only")
    else:
        for name in _ARCHIVE_NAMES:
            path = exports_dir / name
            if _transform(job, name, [str(checkpoint), "--filter-nan", str(path)]) and path != scene_ply:
                files.append(path)

        job.update(message="building viewer scene", progress=0.6)
        # Morton order improves render/sort locality. Nothing is filtered out: most splats are
        # faint, and together they carry shading (docs/viewer-fidelity.md).
        view_ok = _transform(job, _VIEW_NAME, [
            str(checkpoint),
            "--filter-nan",
            "--morton-order",
            str(view_path),
        ])
        if view_ok:
            files.append(view_path)

        cameras = job.snapshot()[0].get("cameras") or []
        shared = _share(job, scene_ply, exports_dir, cameras) if len(cameras) > 1 else []

        job.update(message="measuring artifacts", progress=0.9)
        for path in files:
            measured = _stats(job, path)
            if measured:
                stats[path.name] = measured
        files += shared

        state, _ = job.snapshot()
        if view_ok and view_path.is_file() and state.get("checkpoint"):
            # Hand the viewer the lightened scene. The download links are untouched.
            job.update(checkpoint={**state["checkpoint"], "url": job.file_url(f"exports/{_VIEW_NAME}")})

    job.update(message="collecting artifacts", progress=0.95)

    # Only advertise this run's successful artifacts, archive first.
    artifacts = [
        {
            "name": p.name,
            "url": job.file_url(f"exports/{p.name}"),
            "bytes": p.stat().st_size,
            **stats.get(p.name, {}),
        }
        for p in files
    ]
    # Every earlier checkpoint only existed to be watched. At ~100 MB each they are most of
    # what a finished job weighs.
    for old in checkpoints[:-1]:
        old.unlink(missing_ok=True)

    job.update(artifacts=artifacts, progress=1.0, message="export complete")
