# API contract

## Endpoints

- `POST /api/jobs` — multipart form: `video` (file), `preset` (`fast|preview|high|max`, default `high`), `pose_backend` (`colmap|da3`, default `colmap`). Returns `{"job_id": str}`. 409 if a job is already running.
- `GET /api/health` — `{"ok": bool, "checks": [{"name", "ok", "detail", "fix", "required"}]}`: whether each tool the pipeline runs actually starts. Same checks as `./run.sh doctor`.
- `GET /api/jobs` — finished jobs, newest first: `[{"job_id", "name", "preset", "created", "seconds", "stage", "thumb_url"}]`. Includes earlier sessions and command-line runs.
- `DELETE /api/jobs/{id}` — delete a finished job and its whole folder, uploaded video included. 409 while it is running.
- `GET /api/jobs/active` — `{"job_id": str | null}` for the currently running job (lets any tab attach).
- `GET /api/jobs/{id}` — JSON snapshot of job state (same shape as SSE `state` payload).
- `GET /api/jobs/{id}/events` — SSE stream. On connect, emits current state, then updates.
- `POST /api/jobs/{id}/cancel` — cancel the job (kills running stage process).
- `GET /api/jobs/{id}/files/{path}` — serves files from the job dir (frames, sparse.ply, checkpoints, exports).

Static mounts, in match order: `/vendor/spark` and `/vendor/three` (the two viewer libraries only — `vendor/` also holds the ~5 GB Brush source tree), `/viewer` (the viewer engine shared with the demo site), then `/` -> `web/`.

Requests must use a local host name, and anything but GET/HEAD must be same-origin; otherwise 403. This keeps other websites open in the same browser away from your videos. Behind a proxy or tunnel, list its host names in `SPLAT_ALLOWED_HOSTS` (comma-separated).

A job that fails leaves the traceback and tool output in `jobs/{id}/error.log`.

## SSE events

Every event is `event: state` with a full JSON job snapshot:

```json
{
  "job_id": "abc123",
  "name": "walkthrough",
  "preset": "high",
  "created": 1798000000.0,
  "seconds": 802,
  "thumb_url": "/api/jobs/abc123/files/thumb.jpg",
  "stage": "frames|poses|train|export|done|error|cancelled",
  "progress": 0.42,
  "message": "human-readable status line",
  "input_url": "/api/jobs/abc123/files/input.mp4",
  "frames": {"count": 200, "sample": ["/api/jobs/abc123/files/frames/00001.jpg"]},
  "sparse_url": "/api/jobs/abc123/files/sparse.ply",
  "cameras": [{"position": [x,y,z], "rotation": [qw,qx,qy,qz], "width": 2048, "height": 1152, "fov": 55.2}],
  "checkpoint": {"url": ".../checkpoints/splat_10000.ply", "step": 10000, "total_steps": 30000},
  "artifacts": [{"name": "scene.ply", "url": "...", "bytes": 123, "gaussians": 135575, "fill_ratio": 46.7}],
  "error": null
}
```

`input_url` is the uploaded video, set as soon as the upload lands and served with range
support so it can be scrubbed. The UI plays it beside the viewer for the whole run; the tab
that did the upload uses its own blob instead, so this is for reloads and second tabs.

Fields are null/absent until their stage produces them. `checkpoint` is what the viewer loads: during training an SH-degree-1 preview copy of the latest export (`checkpoints/preview_*.ply`, 2.6× smaller than the full checkpoint), the full-SH `.ply` once training ends, then `exports/scene-view.sog` once the export stage has built it (`step`/`total_steps` stay as they were).

`gaussians` and `fill_ratio` (average overdraw layers per pixel, from `splat-transform --stats`) are present per artifact when Node is available; `name`/`url`/`bytes` are always present.

## Export artifacts

- **Archive** — `scene.ply`, `scene.spz`: what the user downloads. Full resolution, SH3, only NaN/Inf/degenerate gaussians removed. No quality decision is applied.
- **View** — `scene-view.sog`: what the viewer loads. Same splats, compressed and Morton-reordered.

- **Share** — `flythrough.mp4` and `scene.html`: a video along the smoothed camera path, and the scene with a viewer in one offline file (`server/stages/flythrough.py`). If either fails it is left out of `artifacts`.

`cameras` are in capture order; `fov` is vertical, in degrees.

Without Node (`npx`), only the raw `scene.ply` checkpoint copy is produced and the viewer keeps the last training checkpoint.

## Job directory layout

`jobs/{id}/`: `input.<ext>`, `frames/*.jpg`, `colmap/` (db + sparse), `dataset/` (undistorted images + sparse for Brush), `sparse.ply`, `checkpoints/*.ply` (Brush's `export_*.ply`; only the last is kept once the export succeeds, plus at most two transient `preview_*.ply` stream copies while training runs), `exports/*`, `thumb.jpg`, and `job.json`, the saved state that lists the job after a restart
