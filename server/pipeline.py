import asyncio
import json
import os
import signal
import subprocess
import threading
import time
import traceback
from pathlib import Path

from . import presets

JOBS_DIR = Path("jobs")

TERMINAL_STAGES = ("done", "error", "cancelled")
STATE_FILE = "job.json"


class JobCancelled(Exception):
    pass


class Job:
    def __init__(self, job_id: str, preset_name: str, pose_backend: str, name: str = ""):
        self.id = job_id
        self.work = JOBS_DIR / job_id
        self.preset_name = preset_name
        self.preset = presets.PRESETS[preset_name]
        self.pose_backend = pose_backend
        self.cancelled = False
        self.proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self.version = 0
        self.state = {
            "job_id": job_id,
            "name": name or job_id,
            "preset": preset_name,
            "created": time.time(),
            "seconds": None,
            "thumb_url": None,
            "stage": "frames",
            "progress": 0.0,
            "message": "queued",
            "input_url": None,
            "frames": None,
            "sparse_url": None,
            "cameras": None,
            "checkpoint": None,
            "artifacts": None,
            "error": None,
        }

    def file_url(self, rel_path: str) -> str:
        return f"/api/jobs/{self.id}/files/{rel_path}"

    def update(self, **fields):
        with self._lock:
            self.state.update(fields)
            self.version += 1

    def snapshot(self):
        with self._lock:
            return dict(self.state), self.version

    def save(self) -> None:
        """Write the job's state beside its files, so the scene outlives this process."""
        state, _ = self.snapshot()
        target = self.work / STATE_FILE
        partial = target.with_suffix(".tmp")
        try:
            partial.write_text(json.dumps({"pid": os.getpid(), "state": state}))
            partial.replace(target)
        except OSError:
            pass  # a full disk must not take the reconstruction down with it

    @property
    def running(self) -> bool:
        state, _ = self.snapshot()
        return state["stage"] not in TERMINAL_STAGES

    def check_cancelled(self):
        if self.cancelled:
            raise JobCancelled()

    def cancel(self):
        self.cancelled = True
        _kill_group(self.proc)


def _kill_group(proc: subprocess.Popen | None):
    if proc is not None and proc.poll() is None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except ProcessLookupError:
            pass


def run_subprocess(
    job: Job, cmd: list[str], cwd: Path | None = None, timeout: float | None = None
) -> subprocess.CompletedProcess:
    """Run a blocking subprocess in its own process group so it can be killed on cancel.

    `timeout` (seconds) bounds the run so a wedged tool can't hang the job forever; on
    expiry the whole group is killed and subprocess.TimeoutExpired is raised.
    """
    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        start_new_session=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    job.proc = proc
    if job.cancelled:  # cancelled between the last check and now: nobody else will kill it
        _kill_group(proc)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        proc.communicate()
        job.proc = None
        job.check_cancelled()
        raise
    job.proc = None
    job.check_cancelled()
    if proc.returncode != 0:
        raise subprocess.CalledProcessError(proc.returncode, cmd, stdout, stderr)
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


# One reconstruction at a time: the trainer wants the whole GPU. This slot is
# the single source of truth for "is something running" — the job registry in
# main.py only remembers finished jobs so their files stay reachable.
_active_job: Job | None = None
_active_lock = threading.Lock()


def try_start(job: Job) -> bool:
    """Claim the active slot for `job`; fails if another job is still running."""
    global _active_job
    with _active_lock:
        if _active_job is not None and _active_job.running:
            return False
        _active_job = job
        return True


def release(job: Job) -> None:
    """Hand the slot back for a job that claimed it but never ran.

    Without this, a claim that fails before `start()` (an upload that dies
    mid-copy, say) leaves the slot held by a job that will never reach a
    terminal stage, and every later job is refused until the server restarts.
    """
    global _active_job
    with _active_lock:
        if _active_job is job:
            _active_job = None


def active_job_id() -> str | None:
    job = _active_job
    return job.id if job is not None and job.running else None


def _describe(exc: Exception) -> str:
    """One readable reason. A CalledProcessError's own text is the whole command line and
    none of what the tool said, so quote the tool's last line instead."""
    if isinstance(exc, subprocess.CalledProcessError):
        cmd = exc.cmd[0] if isinstance(exc.cmd, (list, tuple)) else exc.cmd
        said = [line for line in (exc.stderr or exc.stdout or "").splitlines() if line.strip()]
        return f"{Path(str(cmd)).name} failed: {said[-1].strip() if said else f'exit status {exc.returncode}'}"
    return str(exc) or type(exc).__name__


def _write_error_log(job: Job, exc: Exception) -> Path | None:
    """Keep the traceback and tool output next to the job, for bug reports."""
    text = "".join(traceback.format_exception(exc))
    for name in ("stdout", "stderr"):
        if output := getattr(exc, name, None):
            text += f"\n--- {name} ---\n{output}"
    path = job.work / "error.log"
    try:
        path.write_text(text)
    except OSError:
        return None
    return path


def shutdown() -> None:
    """Stop the running job, if any. The tools run in their own process groups, so without
    this Ctrl-C on the server leaves Brush training on the GPU with nobody listening."""
    job = _active_job
    if job is not None and job.running:
        job.cancel()


def _run_sync(job: Job):
    # Imported here, not at module scope: the stages import back from this
    # module for run_subprocess and JobCancelled.
    from .stages import export as export_stage
    from .stages import frames as frames_stage
    from .stages import poses_colmap
    from .stages import poses_da3
    from .stages import train_brush

    job.work.mkdir(parents=True, exist_ok=True)
    poses_stage = poses_da3 if job.pose_backend == "da3" else poses_colmap
    stages = [
        ("frames", frames_stage.run),
        ("poses", poses_stage.run),
        ("train", train_brush.run),
        ("export", export_stage.run),
    ]
    started = time.time()
    try:
        for name, fn in stages:
            job.check_cancelled()
            job.update(stage=name, progress=0.0, message=f"starting {name}")
            job.save()
            fn(job, job.work, job.preset)
        job.check_cancelled()
        job.update(stage="done", progress=1.0, message="done", seconds=round(time.time() - started))
    except JobCancelled:
        job.update(stage="cancelled", message="cancelled")
    except Exception as exc:
        log = _write_error_log(job, exc)
        reason = _describe(exc)
        job.update(stage="error", error=f"{reason}\n\nFull log: {log}" if log else reason, message=reason)


    job.save()


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except (ProcessLookupError, TypeError, ValueError):
        return False
    except PermissionError:
        pass
    return True


def load(work: Path) -> Job | None:
    """The job saved in a folder, or None if there is nothing to show for it."""
    try:
        saved = json.loads((work / STATE_FILE).read_text())
        state = saved["state"]
    except FileNotFoundError:
        return _adopt(work)
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if state.get("stage") not in TERMINAL_STAGES:
        if _alive(saved.get("pid")):
            return None  # still running, here or from the command line
        state.update(stage="error", error="The app was closed before this finished.")
    preset = state.get("preset")
    job = Job(work.name, preset if preset in presets.PRESETS else presets.DEFAULT_PRESET, "colmap")
    job.work = work
    job.update(**state)
    return job


def _adopt(work: Path) -> Job | None:
    """Scenes made before jobs were saved: list them from the files they left behind."""
    files = sorted((work / "exports").glob("scene*"))
    scene = work / "exports" / "scene.ply"
    if scene not in files:
        return None
    job = Job(work.name, presets.DEFAULT_PRESET, "colmap")
    job.work = work
    frames = sorted((work / "frames").glob("*.jpg"))
    sog = [f for f in files if f.suffix == ".sog"]
    shown = sog[0] if sog else scene
    video = next(work.glob("input.*"), None)
    job.update(
        stage="done", progress=1.0, message="done", preset=None,
        created=scene.stat().st_mtime,
        input_url=job.file_url(video.name) if video else None,
        thumb_url=job.file_url(f"frames/{frames[len(frames) // 2].name}") if frames else None,
        sparse_url=job.file_url("sparse.ply") if (work / "sparse.ply").is_file() else None,
        checkpoint={"url": job.file_url(f"exports/{shown.name}"), "step": None, "total_steps": None},
        artifacts=[{"name": f.name, "url": job.file_url(f"exports/{f.name}"), "bytes": f.stat().st_size}
                   for f in files],
    )
    return job


def saved_job_dirs() -> list[Path]:
    # "_eval" and "_bench" hold development runs, not scenes.
    if not JOBS_DIR.is_dir():
        return []
    return [d for d in JOBS_DIR.iterdir() if d.is_dir() and not d.name.startswith(("_", "."))]


async def start(job: Job):
    await asyncio.to_thread(_run_sync, job)
