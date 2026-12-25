import subprocess
import sys
from pathlib import Path

from PIL import Image

from ..pipeline import run_subprocess
from .hdr import HDR_TRANSFERS, write_lut

# Through the interpreter, not the `sharp-frames` launcher next to it: launchers hard-code the
# virtualenv's original path, so moving the checkout broke them, and the only symptom was
# evenly spaced frames instead of sharp ones.
_SHARP_FRAMES = [sys.executable, "-c", "from sharp_frames.sharp_frames import main; main()"]


def _ffprobe_duration(video: Path) -> float:
    try:
        out = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(video),
            ],
            capture_output=True, text=True,
        )
    except FileNotFoundError:
        raise RuntimeError("ffmpeg is not installed. Run: brew install ffmpeg") from None
    if "Library not loaded" in out.stderr:
        raise RuntimeError("ffmpeg is installed but broken. Run: brew upgrade ffmpeg")
    try:
        return float(out.stdout.strip())
    except ValueError:
        return _measured_duration(video)


def _measured_duration(video: Path) -> float:
    """For files that do not state a duration, such as WebM straight from a browser recording:
    the time of the last video packet."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=pts_time",
         "-of", "csv=p=0", str(video)],
        capture_output=True, text=True,
    )
    times = [float(t) for t in out.stdout.replace(",", " ").split() if t.replace(".", "", 1).isdigit()]
    if not times:
        raise RuntimeError("could not read this video. Is it a complete MP4, MOV or WebM file?")
    return max(times)


def _transfer(video: Path) -> str:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_transfer",
         "-of", "default=noprint_wrappers=1:nokey=1", str(video)],
        capture_output=True, text=True,
    )
    lines = out.stdout.split()
    return lines[0] if lines else ""


def _hdr_to_sdr(job, video: Path, transfer: str, fps: int, max_resolution: int) -> Path:
    """An SDR copy to pick frames from. Already at the size and rate the rest of the stage
    wants, because converting every pixel of every 4K frame would take longer than training."""
    lut, sdr = video.with_name("hdr.cube"), video.with_name("sdr.mp4")
    write_lut(lut, transfer)
    limit = f"min({max_resolution}\\,max(iw\\,ih))"
    try:
        # Runs inside the job folder: lut3d's option parser trips over some paths.
        run_subprocess(job, [
            "ffmpeg", "-y", "-v", "error", "-i", video.name, "-an", "-vf",
            f"fps={fps},scale=w='if(gte(iw\\,ih)\\,{limit}\\,-2)':h='if(gte(iw\\,ih)\\,-2\\,{limit})'"
            ":in_color_matrix=bt2020,format=gbrp16le,"
            f"lut3d=file={lut.name}:interp=tetrahedral,"
            "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,"
            # The label has to change on the frames: newer ffmpeg ignores the encoder's flags.
            "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "10",
            sdr.name,
        ], cwd=video.parent)
    finally:
        lut.unlink(missing_ok=True)
    return sdr


def _ffmpeg_fallback(job, video: Path, out_dir: Path, n_frames: int):
    duration = _ffprobe_duration(video)
    fps = max(n_frames / max(duration, 0.1), 0.1)
    run_subprocess(job, [
        "ffmpeg", "-y", "-i", str(video),
        "-vf", f"fps={fps}", "-q:v", "2",
        str(out_dir / "%05d.jpg"),
    ])


def run(job, work: Path, preset):
    video = next(work.glob("input.*"))
    out_dir = work / "frames"
    out_dir.mkdir(parents=True, exist_ok=True)

    job.update(message="selecting sharpest frames", progress=0.05)
    # extract ~3x the target so best-n has real candidates (default 10 fps +
    # min-buffer 3 caps selection at duration*10/3 frames on short videos)
    duration = _ffprobe_duration(video)
    fps = min(30, max(10, -(-3 * preset.frames // max(int(duration), 1))))
    source = video
    transfer = _transfer(video)
    if transfer in HDR_TRANSFERS:
        job.update(message="converting HDR colours")
        try:
            source = _hdr_to_sdr(job, video, transfer, fps, preset.max_resolution)
        except subprocess.CalledProcessError:
            job.update(message="HDR conversion failed, colours will look pale")
    try:
        run_subprocess(job, [
            *_SHARP_FRAMES, str(source), str(out_dir),
            "--fps", str(fps),
            "--min-buffer", "2",
            "--num-frames", str(preset.frames),
            "--format", "jpg",
            "--selection-method", "best-n",
            "--force-overwrite",
        ])
    except (subprocess.CalledProcessError, FileNotFoundError):
        job.update(message="sharp-frames failed, falling back to uniform ffmpeg extraction")
        _ffmpeg_fallback(job, source, out_dir, preset.frames)

    if source != video:
        source.unlink(missing_ok=True)
    job.check_cancelled()

    image_files = sorted(out_dir.glob("*.jpg"))
    if not image_files:
        raise RuntimeError("no frames could be read from this video. The file may be incomplete, or have sound but no picture")

    job.update(message="downscaling frames", progress=0.5)
    for path in image_files:
        with Image.open(path) as im:
            if max(im.size) > preset.max_resolution:
                im.thumbnail((preset.max_resolution, preset.max_resolution), Image.LANCZOS)
                im.save(path)

    with Image.open(image_files[len(image_files) // 2]) as im:
        im.thumbnail((480, 480), Image.LANCZOS)
        im.save(work / "thumb.jpg")

    stride = max(1, len(image_files) // 8)
    sample = [job.file_url(f"frames/{p.name}") for p in image_files[::stride][:8]]

    job.update(
        thumb_url=job.file_url("thumb.jpg"),
        frames={"count": len(image_files), "sample": sample},
        progress=1.0,
        message=f"extracted {len(image_files)} frames",
    )
