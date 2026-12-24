"""Helpers shared by the pose backends: viewer artifacts from a pycolmap Reconstruction."""
import random
from pathlib import Path

import numpy as np

MAX_VIEWER_POINTS = 200_000


def write_sparse_ply(path: Path, recon) -> None:
    points = list(recon.points3D.values())
    if len(points) > MAX_VIEWER_POINTS:
        points = random.sample(points, MAX_VIEWER_POINTS)
    with open(path, "w") as f:
        f.write("ply\nformat ascii 1.0\n")
        f.write(f"element vertex {len(points)}\n")
        f.write("property float x\nproperty float y\nproperty float z\n")
        f.write("property uchar red\nproperty uchar green\nproperty uchar blue\n")
        f.write("end_header\n")
        for p in points:
            x, y, z = p.xyz
            r, g, b = p.color
            f.write(f"{x} {y} {z} {int(r)} {int(g)} {int(b)}\n")


def cameras_json(recon) -> list[dict]:
    """Cam-to-world poses in capture order, so they can be followed as a path."""
    lenses = {
        camera_id: {
            "width": cam.width,
            "height": cam.height,
            # vertical, in degrees
            "fov": round(float(2 * np.degrees(np.arctan(cam.height / 2 / cam.mean_focal_length()))), 3),
        }
        for camera_id, cam in recon.cameras.items()
    }
    cameras = []
    for image in sorted(recon.images.values(), key=lambda im: im.name):
        if not image.has_pose:
            continue
        world_from_cam = image.cam_from_world().inverse()
        qx, qy, qz, qw = world_from_cam.rotation.quat
        cameras.append({
            "position": world_from_cam.translation.tolist(),
            "rotation": [qw, qx, qy, qz],
            **lenses[image.camera_id],
        })
    return cameras


def upright_rotation(rotations: np.ndarray) -> np.ndarray:
    """The world rotation that levels a scene, from its cam-to-world rotations (n, 3, 3).

    SfM picks its own world axes, usually the first camera's, so a video that opens looking at
    the floor gives a room lying on its side. People hold cameras level far more than they
    hold them horizontal: the image's x axis stays parallel to the ground through any amount
    of pan and tilt. So "down" is the direction most perpendicular to every camera's x axis.

    That is ambiguous when the camera never pans, because then all the x axes agree. The
    average image-down direction breaks the tie, weighted low enough that panning outvotes it.

    Returns R with R @ down = +Y, the y-down convention COLMAP and the viewers use.
    """
    right, down = rotations[:, :, 0], rotations[:, :, 1]
    mean_down = down.mean(axis=0)
    norm = np.linalg.norm(mean_down)
    if norm < 1e-6:
        return np.eye(3)
    mean_down /= norm

    spread = right.T @ right / len(right)
    tie_break = 0.01 * (np.eye(3) - np.outer(mean_down, mean_down))
    _, vectors = np.linalg.eigh(spread + tie_break)
    axis = vectors[:, 0]  # smallest eigenvalue
    if axis @ mean_down < 0:
        axis = -axis

    # Shortest rotation taking axis to +Y (Rodrigues), so the heading is left alone.
    target = np.array([0.0, 1.0, 0.0])
    v, c = np.cross(axis, target), float(axis @ target)
    if c < -1 + 1e-9:
        return np.diag([1.0, -1.0, -1.0])
    k = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + k + k @ k / (1 + c)


def make_upright(recon) -> None:
    """Level the reconstruction in place. Must run before training: splats inherit its axes."""
    import pycolmap  # not at module scope: the math above is tested without it

    poses = [im.cam_from_world().inverse().rotation.matrix()
             for im in recon.images.values() if im.has_pose]
    if poses:
        rotation = pycolmap.Rotation3d(upright_rotation(np.stack(poses)))
        recon.transform(pycolmap.Sim3d(1.0, rotation, np.zeros(3)))
