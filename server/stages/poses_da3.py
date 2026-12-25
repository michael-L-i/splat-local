"""Depth Anything 3 pose backend (experimental): feed-forward poses + point cloud on MPS.

Runs the `da3` CLI in a subprocess — DA3's torch and pycolmap's bundled OpenMP
cannot coexist in one process (libomp clash).
"""
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pycolmap

from ..pipeline import run_subprocess
from .sfm_common import cameras_json, make_upright, write_sparse_ply

# DA3 returns a point per pixel, 7.6 million for 90 frames. Every one becomes a splat, and training
# only slows down.
_MAX_POINTS = 100_000

DA3_MODEL = os.environ.get("DA3_MODEL", "depth-anything/DA3-LARGE")


def _thin_points(recon) -> None:
    ids = np.fromiter(recon.points3D.keys(), dtype=np.int64)
    for point_id in np.random.default_rng(0).permutation(ids)[_MAX_POINTS:]:
        recon.delete_point3D(int(point_id))


def run(job, work: Path, preset):
    da3_bin = Path(sys.executable).parent / "da3"
    if not da3_bin.exists():
        raise RuntimeError("DA3 backend not installed — run: uv sync --group da3")

    frames_dir = work / "frames"
    export_dir = work / "colmap_da3"
    if export_dir.exists():
        shutil.rmtree(export_dir)  # da3 prompts interactively if the dir exists

    job.update(message="estimating poses with Depth Anything 3 (MPS)", progress=0.1)
    run_subprocess(job, [
        "env", "KMP_DUPLICATE_LIB_OK=TRUE",
        sys.executable, str(Path(__file__).with_name("da3_cli.py")), "images", str(frames_dir),
        "--model-dir", DA3_MODEL,
        "--export-format", "colmap",
        "--export-dir", str(export_dir),
        "--device", "mps",
    ])

    job.update(message="arranging dataset", progress=0.8)
    recon = pycolmap.Reconstruction(export_dir)
    _thin_points(recon)
    make_upright(recon)

    dataset_dir = work / "dataset"
    model_dir = dataset_dir / "sparse" / "0"
    images_dir = dataset_dir / "images"
    model_dir.mkdir(parents=True, exist_ok=True)
    images_dir.mkdir(parents=True, exist_ok=True)
    recon.write(model_dir)
    for src in sorted(frames_dir.glob("*.jpg")):
        shutil.copyfile(src, images_dir / src.name)

    write_sparse_ply(work / "sparse.ply", recon)

    job.update(
        progress=1.0,
        message=f"DA3 estimated {recon.num_reg_images()} camera poses",
        sparse_url=job.file_url("sparse.ply"),
        cameras=cameras_json(recon),
    )
