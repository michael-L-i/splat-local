"""Things to share: a fly-through video, and the camera settings for the one-file HTML scene.

Both follow the path the footage was filmed on, smoothed. That is where a splat looks best,
because every view along it is close to one that was trained on. viewer/path.js flies the
in-app tour along the same path: keep the two alike.
"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ..pipeline import run_subprocess

FPS = 30
LONG_EDGE = 1280
SECONDS_MIN, SECONDS_MAX = 6.0, 24.0
_RENDER_TIMEOUT = 900

# Splats are written y-down (COLMAP). splat-transform and its HTML viewer turn that upright by
# half a turn about z, so positions handed to them need the same turn.
_TO_VIEWER = np.array([-1.0, -1.0, 1.0])


def _smooth(rows: np.ndarray, sigma: float) -> np.ndarray:
    index = np.arange(len(rows))
    weights = np.exp(-((index[:, None] - index[None, :]) ** 2) / (2 * sigma * sigma))
    weights[np.abs(index[:, None] - index[None, :]) > np.ceil(sigma * 3)] = 0
    return weights @ rows / weights.sum(axis=1, keepdims=True)


def _unit(rows: np.ndarray) -> np.ndarray:
    return rows / np.maximum(np.linalg.norm(rows, axis=1, keepdims=True), 1e-9)


def camera_path(cameras: list[dict], fps: int = FPS) -> tuple[np.ndarray, np.ndarray]:
    """Positions and view directions, one per video frame, from poses in capture order."""
    sigma = max(1.0, len(cameras) / 40)
    positions = _smooth(np.array([c["position"] for c in cameras], dtype=float), sigma)
    w, x, y, z = np.array([c["rotation"] for c in cameras], dtype=float).T
    forwards = np.stack([2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y)], axis=1)
    forwards = _unit(_smooth(forwards, sigma))

    # Progress counts turning as well as travel, or a pan in place would be a jump cut.
    moves = np.linalg.norm(np.diff(positions, axis=0), axis=1)
    turns = np.arccos(np.clip((forwards[1:] * forwards[:-1]).sum(axis=1), -1, 1))
    progress = np.concatenate([[0.0], np.cumsum(moves / (moves.sum() or 1.0) + turns / np.pi)])

    seconds = float(np.clip(6 + turns.sum() / np.pi * 6, SECONDS_MIN, SECONDS_MAX))
    t = np.linspace(0, 1, max(2, round(seconds * fps)))
    want = t * t * (3 - 2 * t) * progress[-1]

    def along(rows):
        return np.stack([np.interp(want, progress, rows[:, k]) for k in range(3)], axis=1)

    return along(positions), _unit(along(forwards))


def _targets(positions: np.ndarray, forwards: np.ndarray) -> np.ndarray:
    # Orbiting starts around this point, so put it at roughly the depth people look at.
    reach = max(float(np.ptp(positions, axis=0).max()) * 0.5, 0.1)
    return positions + forwards * reach


def vertical_fov(camera: dict | None) -> float:
    return float((camera or {}).get("fov") or 60.0)


def viewer_settings(cameras: list[dict]) -> dict:
    """Settings for splat-transform's HTML export: start at the first captured view and tour
    the path until the visitor takes over."""
    positions, forwards = camera_path(cameras, fps=2)
    targets = _targets(positions, forwards) * _TO_VIEWER
    positions = positions * _TO_VIEWER
    fov = vertical_fov(cameras[0])
    return {
        "version": 2,
        "tonemapping": "none",
        "highPrecisionRendering": False,
        "background": {"color": [0.04, 0.043, 0.047]},
        "postEffectSettings": {
            "sharpness": {"enabled": False, "amount": 0},
            "bloom": {"enabled": False, "intensity": 1, "blurLevel": 2},
            "grading": {"enabled": False, "brightness": 1, "contrast": 1, "saturation": 1, "tint": [1, 1, 1]},
            "vignette": {"enabled": False, "intensity": 0.5, "inner": 0.3, "outer": 0.75, "curvature": 1},
            "fringing": {"enabled": False, "intensity": 0.5},
        },
        "animTracks": [{
            "name": "tour", "duration": len(positions) / 2, "frameRate": 30,
            "loopMode": "pingpong", "interpolation": "spline", "smoothness": 1,
            "keyframes": {
                "times": [i * 15 for i in range(len(positions))],
                "values": {
                    "position": positions.ravel().tolist(),
                    "target": targets.ravel().tolist(),
                    "fov": [fov] * len(positions),
                },
            },
        }],
        "cameras": [{"initial": {
            "position": positions[0].tolist(), "target": targets[0].tolist(), "fov": fov,
        }}],
        "annotations": [],
        "startMode": "animTrack",
    }


def render_size(camera: dict) -> tuple[int, int]:
    """The footage's own shape, with even sides as H.264 needs."""
    w, h = camera.get("width") or 16, camera.get("height") or 9
    scale = LONG_EDGE / max(w, h)
    return round(w * scale / 2) * 2, round(h * scale / 2) * 2


def render_video(job, npx: list[str], scene: Path, cameras: list[dict], out: Path) -> None:
    positions, forwards = camera_path(cameras)
    targets = _targets(positions, forwards) * _TO_VIEWER
    positions = positions * _TO_VIEWER
    fov = vertical_fov(cameras[0])
    width, height = render_size(cameras[0])
    with TemporaryDirectory(dir=out.parent, prefix=".flythrough-") as temp:
        track = Path(temp) / "track.json"
        track.write_text(json.dumps({"frameRate": FPS, "frames": [
            {"position": p, "target": t, "fov": fov, "up": [0, 1, 0]}
            for p, t in zip(positions.tolist(), targets.tolist())
        ]}))
        run_subprocess(job, npx + [
            "-w", "-q", str(scene), "--camera-track", str(track),
            "--resolution", f"{width}x{height}", "--webp-effort", "0", f"{temp}/f.webp",
        ], timeout=_RENDER_TIMEOUT)
        video = Path(temp) / out.name
        run_subprocess(job, [
            "ffmpeg", "-y", "-v", "error", "-framerate", str(FPS), "-i", f"{temp}/f.%04d.webp",
            "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(video),
        ], timeout=_RENDER_TIMEOUT)
        video.replace(out)
