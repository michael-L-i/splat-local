import asyncio
import json
import os
import shutil
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import doctor, pipeline
from .presets import DEFAULT_PRESET, PRESETS
from .pipeline import Job


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    pipeline.shutdown()


app = FastAPI(lifespan=lifespan)

# Binding to 127.0.0.1 keeps other machines out, not other websites: any page open in the
# same browser can send requests here. Answer only to a local name (which stops DNS
# rebinding from reading videos and scenes) and refuse posts that come from another site.
_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"} | {
    h.strip() for h in os.environ.get("SPLAT_ALLOWED_HOSTS", "").split(",") if h.strip()
}


@app.middleware("http")
async def local_only(request: Request, call_next):
    host = request.headers.get("host", "")
    if urlsplit(f"//{host}").hostname not in _ALLOWED_HOSTS:
        return JSONResponse({"detail": "unknown host; see SPLAT_ALLOWED_HOSTS"}, 403)
    origin = request.headers.get("origin")
    if origin and request.method not in ("GET", "HEAD") and urlsplit(origin).netloc != host:
        return JSONResponse({"detail": "cross-origin request refused"}, 403)
    return await call_next(request)


# Every job this process has seen, running or finished, so its state and files
# stay reachable after it ends. Which one is *running* is pipeline's to say.
JOBS: dict[str, Job] = {}
# Held only so the event loop cannot garbage-collect a running pipeline task.
_background_tasks: set[asyncio.Task] = set()


@app.post("/api/jobs")
async def create_job(
    video: UploadFile,
    preset: str = Form(DEFAULT_PRESET),
    pose_backend: str = Form("colmap"),
):
    if preset not in PRESETS:
        raise HTTPException(400, f"unknown preset '{preset}'")
    if pose_backend not in ("colmap", "da3"):
        raise HTTPException(400, f"unknown pose_backend '{pose_backend}'")

    job_id = uuid4().hex[:12]
    job = Job(job_id, preset, pose_backend, name=Path(video.filename or "").stem[:80])
    if not pipeline.try_start(job):
        raise HTTPException(409, "a job is already running")

    # The slot is claimed but the job has not started, so nothing else can free
    # it: an upload that dies here has to hand it back itself.
    try:
        job.work.mkdir(parents=True, exist_ok=True)
        ext = Path(video.filename or "input.mp4").suffix or ".mp4"
        with (job.work / f"input{ext}").open("wb") as f:
            # Off the event loop: a 4K clip is gigabytes, and every other tab waits on it.
            await asyncio.to_thread(shutil.copyfileobj, video.file, f)
    except Exception:
        pipeline.release(job)
        raise

    # Published so any tab can show the footage next to the reconstruction —
    # the one that uploaded still has the bytes, but a reload or a second tab
    # only has the job id.
    job.update(input_url=job.file_url(f"input{ext}"))

    JOBS[job_id] = job
    task = asyncio.create_task(pipeline.start(job))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    return {"job_id": job_id}


def _discover() -> None:
    """Pick up scenes from earlier sessions and from the command line."""
    for work in pipeline.saved_job_dirs():
        if work.name not in JOBS and (job := pipeline.load(work)):
            JOBS[job.id] = job


def _find(job_id: str) -> Job:
    if job_id not in JOBS:
        _discover()
    if job_id not in JOBS:
        raise HTTPException(404, "job not found")
    return JOBS[job_id]


@app.get("/api/jobs")
def list_jobs():
    """Finished jobs, newest first. Just enough of each to draw a list."""
    _discover()
    keys = ("job_id", "name", "preset", "created", "seconds", "stage", "thumb_url")
    states = [job.snapshot()[0] for job in list(JOBS.values()) if not job.running]
    return sorted(({k: s.get(k) for k in keys} for s in states),
                  key=lambda s: s["created"] or 0, reverse=True)


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: str):
    """Delete a job and everything in its folder, including the uploaded video."""
    job = _find(job_id)
    if job.running:
        raise HTTPException(409, "job is still running")
    shutil.rmtree(job.work)
    JOBS.pop(job_id, None)
    return {"deleted": job_id}


@app.get("/api/health")
def health():
    """Whether the tools a reconstruction needs are working, and how to fix them if not."""
    return doctor.report()


@app.get("/api/jobs/active")
async def active_job():
    """The running job, if any — lets a fresh tab attach to a run in progress."""
    return {"job_id": pipeline.active_job_id()}


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    job = _find(job_id)
    state, _ = job.snapshot()
    return state


@app.get("/api/jobs/{job_id}/events")
async def job_events(job_id: str, request: Request):
    job = _find(job_id)

    async def stream():
        last_version = None
        last_sent = 0.0
        while True:
            if await request.is_disconnected():
                return
            state, version = job.snapshot()
            if version != last_version:
                yield f"event: state\ndata: {json.dumps(state)}\n\n"
                last_version = version
                last_sent = time.monotonic()
                if state["stage"] in pipeline.TERMINAL_STAGES:
                    return
            elif time.monotonic() - last_sent > 15:
                yield ": heartbeat\n\n"
                last_sent = time.monotonic()
            await asyncio.sleep(0.5)

    return StreamingResponse(stream(), media_type="text/event-stream")


@app.post("/api/jobs/{job_id}/cancel")
async def cancel_job(job_id: str):
    job = _find(job_id)
    job.cancel()
    state, _ = job.snapshot()
    return state


@app.get("/api/jobs/{job_id}/files/{path:path}")
async def job_file(job_id: str, path: str):
    job = _find(job_id)
    root = job.work.resolve()
    target = (root / path).resolve()
    if root not in target.parents and target != root:
        raise HTTPException(403, "invalid path")
    if not target.is_file():
        raise HTTPException(404, "file not found")
    return FileResponse(target)


# Mount the two viewer libraries individually rather than all of vendor/: that
# directory also holds the Brush source tree and its build output (~5 GB), none
# of which the browser has any business fetching.
app.mount("/vendor/spark", StaticFiles(directory="vendor/spark"), name="vendor_spark")
app.mount("/vendor/three", StaticFiles(directory="vendor/three"), name="vendor_three")
# The viewer engine web/ and site/ share; pages resolve it via the "splat-viewer/"
# import map entry, so this path and the site's ./viewer/ can differ freely.
app.mount("/viewer", StaticFiles(directory="viewer"), name="viewer")
app.mount("/", StaticFiles(directory="web", html=True), name="web")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server.main:app", host="127.0.0.1", port=8000)
