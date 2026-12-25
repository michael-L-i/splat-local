<h1 align="center">Splat Local</h1>

<p align="center"><b>Video → 3D Gaussian splat. In your browser, or fully local on Apple Silicon. No cloud, no upload.</b></p>

<p align="center">
  <img alt="100% local" src="https://img.shields.io/badge/runs-100%25_local-2ea44f">
  <img alt="Runs in the browser" src="https://img.shields.io/badge/browser-Chrome_%2F_Edge_WebGPU-4285F4?logo=googlechrome&logoColor=white">
  <img alt="Apple Silicon" src="https://img.shields.io/badge/Apple_Silicon-Metal_%2F_MPS-black?logo=apple&logoColor=white">
  <img alt="No cloud, no CUDA" src="https://img.shields.io/badge/cloud-none-blue">
  <img alt="Python 3.12" src="https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="MIT License" src="https://img.shields.io/badge/license-MIT-lightgrey">
</p>

**Your video never leaves your machine.** Hosted tools like Luma and Polycam upload your footage to their servers; Splat Local reconstructs it on the device in front of you. Walk through a space once, get a 3D scene you can fly through forever — no account, no API keys, no CUDA.

Two ways to run it:

| | [Browser creator](https://michael-l-i.github.io/splat-local/create/) | [Native pipeline](#quickstart) |
|---|---|---|
| Runs on | any desktop Chrome / Edge with WebGPU | Apple Silicon Mac |
| Install | none — open the page | `./setup.sh` |
| Quality | experimental, lower resolution | COLMAP poses + Metal-native Brush training |
| Output | `.ply` + `.spz` | full-resolution `.ply` + `.spz`, live training preview |

<table>
<tr>
<th align="center">🎥 record a walkthrough</th>
<th align="center">✨ get an explorable 3D scene</th>
</tr>
<tr>
<td><img src="docs/demo/input.gif" width="380" alt="input: an 11s home walkthrough video"></td>
<td><img src="docs/demo/splat-tour.gif" width="380" alt="output: interactive splat, toured in the built-in viewer"></td>
</tr>
</table>

<sub>An 11 s phone-style walkthrough → a splat you can fly through with WASD/arrow keys. 166 frames, COLMAP poses, 18k training steps — **13 m 22 s end to end** on an M5 Pro MacBook. (The GIFs themselves were rendered from an earlier 30k-step run of the same scene, before the step count was cut; the cut costs nothing measurable — see ² below.) Footage: [Pexels #7578547](https://www.pexels.com/video/video-of-a-house-interior-7578547/) (free license).</sub>

**[Fly through that scene in your browser →](https://michael-l-i.github.io/splat-local/)** — the same viewer this app ships, running on the reconstruction above. It also [opens your own splat files](https://michael-l-i.github.io/splat-local/viewer.html) (`.ply`, `.spz`, `.sog`, `.splat`, `.ksplat`), locally.

## Why

- **Private by construction.** Poses, training, and the viewer all run on your machine — in a browser tab or on your Mac. There is no server to upload to, no API keys, no CUDA required.
- **You watch it build.** Training checkpoints stream straight into the browser viewer, so the scene sharpens from fog into a real space in real time instead of a progress bar.
- **Quality that holds up.** COLMAP-grade poses + a Metal-native trainer that matches CUDA gsplat output, not a lightweight approximation.

## What you get

| File | For |
|---|---|
| `flythrough.mp4` | A video tour along the path you filmed, smoothed. Post it anywhere |
| `scene.html` | The scene and a viewer in one file. Send it to someone; it opens offline |
| `scene.ply` | Full quality, SH3. Opens in SuperSplat, Blender add-ons and other editors |
| `scene.spz` | The same scene, compressed |

Every scene stays in the app's list until you delete it.

## How it works

```
video ──▶ sharp frames ──▶ camera poses ──▶ splat training ──▶ export
          (ffmpeg +        (COLMAP, or       (Brush: Metal-      (splat-transform:
           sharp-frames)    Depth Anything 3  native 3DGS w/      .ply/.spz archive
                            on MPS)           MCMC + mip AA)      + .sog for the viewer)
```

- **Poses**: [COLMAP](https://colmap.github.io) (`pycolmap`) with sequential matching + loop detection — best quality. Mapping runs on [GLOMAP](https://lpanaf.github.io/eccv24_glomap/)'s global solver, which is 1.2–2.0x faster than incremental mapping, with an automatic quality-gated fallback to the incremental mapper (see [Pose mapper](#pose-mapper)). Optional experimental backend: [Depth Anything 3](https://github.com/ByteDance-Seed/Depth-Anything-3) running on Apple's MPS — much faster, slightly lower fidelity.
- **Training**: [Brush](https://github.com/ArthurBrussee/brush) — a Rust/Metal Gaussian-splat trainer that matches CUDA gsplat quality (MCMC densification, Mip-Splatting antialiasing, optional LPIPS loss). It exports `.ply` checkpoints throughout training, which the UI streams into a live [Spark](https://sparkjs.dev) viewer. The stream carries SH-truncated copies — dropping the SH bands above degree 1 sheds 36 of a checkpoint's 59 float properties, so previews are 2.6× smaller (a late checkpoint is ~45 MB instead of ~115 MB) and 2.6× cheaper to parse. The full-SH scene lands on screen the moment training ends.
- **Levelling**: SfM picks its own axes, so scenes used to come out tilted; two of our three test clips were 18–24° off. The world is rotated so that the floor is level before training.
- **Export**: two artifact families, split on purpose. The **archive** you download (`scene.ply`, `scene.spz`) is full resolution with SH3 and only NaN/degenerate gaussians dropped — no quality decisions applied. The **view** artifact (`scene-view.sog`) is the same scene compressed and Morton-reordered, which is what the browser loads.
- **Everything runs on your Mac.** No cloud, no CUDA. (The [browser creator](browser/README.md) is a separate, smaller pipeline with the same rule: everything runs in the tab.)

## Quickstart

```bash
./setup.sh        # installs ffmpeg/uv if missing, syncs Python env, fetches/builds Brush
./run.sh          # serves http://127.0.0.1:8000
```

Or skip the app and reconstruct one video from the terminal:

```bash
./run.sh walkthrough.mp4 --preset fast     # results land in ./walkthrough-splat/
```

Something not working? `./run.sh doctor` runs every tool the pipeline needs and prints the fix for any that fail.

No Mac, or nothing to install? The [browser creator](https://michael-l-i.github.io/splat-local/create/)
([source](browser/README.md)) runs video decoding, a small camera solver and Brush
training entirely in desktop Chrome/Edge. It is experimental and lower-resolution,
not a replacement for the native pipeline's reconstruction quality.

Upload a video, pick a preset, watch it build. Presets:

| Preset  | Frames | Res  | Steps | Poses    | Training   | Total             |
|---------|--------|------|-------|----------|------------|-------------------|
| Fast    | 90     | 1024 | 4k    | ~20 s    | ~50 s      | **~1.5 min** ³    |
| Preview | 100    | 1536 | 10k   | ~1 min   | ~7 min     | ~8 min ¹          |
| High    | 200    | 2048 | 18k   | 2–10 min | ~11 min    | **~14 min** ²     |
| Max     | 250    | 2560 | 45k   | 10–20 min| ~35–50 min | ~45 min – 1.2 h ¹ |

<sub>Measured on an M5 Pro MacBook Pro (18-core, 48 GB unified memory).</sub>

<sub>² **High is the measured row**, end to end: 166 frames at 2048 px, 18k steps → 11 s frame selection + 2 m 18 s COLMAP + 10 m 53 s training = **13 m 22 s**. The demo GIFs above are from the same scene at the old 30k setting, which took 24 m 42 s — 30k was cut to 18k because held-out PSNR stops moving once densification stops, at no measurable quality cost ([docs/step-count.md](docs/step-count.md)).</sub>

<sub>³ Two clips measured, video in to files out: 1 m 23 s and 1 m 40 s. Costs about 1.5 dB against High on the demo scene, more on busier ones ([docs/fast-preset.md](docs/fast-preset.md)). Use it to check a capture before leaving the room.</sub>

<sub>¹ **Preview and Max are estimates, not measurements**, and the step rate is not a constant you can extrapolate from. Per-step cost rises with splat count, and splats keep growing until `growth_stop` — so the same scene trained at 2048 px averaged 22.6 steps/s over a 30k run but 27.6 steps/s over an 18k one, because the longer run spent half its life at full splat count. Max is the softest number in the table: 45k steps at 2560 px with LPIPS loss enabled, none of which the measured run exercised. Its range brackets a flat extrapolation at the low end and the LPIPS/resolution penalty at the high end.</sub>

**Pose time varies a lot with the scene.** COLMAP scales superlinearly with frame count and how hard the footage is to match — two runs here took 2 m 18 s at 166 frames and 10 m 1 s at 201 frames. Training is far more predictable, but it is not linear in step count: a run that spends more of its life past `growth_stop` carries a bigger splat set for longer and averages a lower rate.

### Pose mapper

Mapping is the expensive part of the pose stage — 80% of it at 165 frames, 71% at 200. It runs
GLOMAP's global solver by default, then checks the result and automatically falls back to the
incremental mapper if it does not hold up:

| Frames | Incremental | GLOMAP + gate | Speedup | Mapping step alone |
|--------|-------------|---------------|---------|--------------------|
| 165    | 2 m 55 s    | **1 m 47 s**  | 1.64x   | 139.8 s → 70.6 s (1.98x) |
| 200    | 7 m 32 s    | **6 m 11 s**  | 1.22x   | 320.6 s → 238.9 s (1.34x) |

How much you save depends on the scene: the global solver's cost grows much more slowly than the
incremental one's, but so does the share of the stage it can address — feature extraction and
matching are untouched, and on the 200-frame scene they are already 28% of the total.

```bash
SPLAT_MAPPER=incremental ./run.sh   # off: incremental mapper only, exactly as before
SPLAT_MAPPER=glomap      ./run.sh   # forced: global mapper, fail instead of falling back
SPLAT_MAPPER=auto        ./run.sh   # default: global mapper, gated, auto-fallback
```

Why the gate exists, what it checks, and the held-out-view PSNR behind the default:
[docs/pose-mapper.md](docs/pose-mapper.md).

## Capture tips (quality lives and dies here)

- Move **slowly** in an orbit/arc with lots of overlap; end near where you started (loop closure).
- iPhone HDR video works as it is; the colours are converted for you.
- Lock exposure/white balance if you can; 4K 60 fps gives the frame picker more sharp frames.
- Avoid moving subjects, whip pans, and textureless walls/sky-only shots.

## Notes

- Optional DA3 pose backend, for footage COLMAP cannot solve: `uv sync --group da3` (installs PyTorch), then `./run.sh video.mp4 --poses da3`. Where COLMAP does work, use COLMAP: on the demo clip it scored 35.7 dB on held-out frames against 26.7 for DA3, and DA3 took about 4 minutes to place 90 cameras instead of 20 seconds. `DA3_MODEL=depth-anything/DA3-SMALL` is faster than the default `DA3-LARGE`; check each model's licence on its Hugging Face page before commercial use.
- Optional `.spz` archive + `.sog` viewer export uses `npx @playcanvas/splat-transform` (needs Node 22+). Without it you still get the raw `scene.ply`.
- Why not LingBot-World? It's an image→video *world generator* (28B params, CUDA-only, no 3D output) — the wrong tool for video→3D reconstruction, and it can't run on a Mac. This project uses the reconstruction stack that modern world-model papers themselves use for geometry.

## Privacy

Your video, frames and splats are processed on your device and never sent anywhere — in the browser creator, the viewer and the native app alike. There are no accounts and no runtime CDN dependencies.

The hosted [demo site](https://michael-l-i.github.io/splat-local/) counts page views with [GoatCounter](https://www.goatcounter.com): no cookies, no personal data, just the page, the referrer and any `?ref=` tag on the link. The script is added at deploy time by [`site/analytics.sh`](site/analytics.sh), so the native app, local builds and forks carry no analytics at all.

## Contributing

Bug reports, failed captures and pull requests are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md). New here? Start with a [`good first issue`](https://github.com/michael-L-i/splat-local/labels/good%20first%20issue). Made something? [Share your splat](https://github.com/michael-L-i/splat-local/discussions).

## Layout

| | |
|---|---|
| `server/` | FastAPI app and the four pipeline stages |
| `viewer/` | the Spark/three.js viewer engine, shared by the app and the demo site |
| `web/` | the app's vanilla-JS UI |
| `browser/` | the [browser creator](browser/README.md): video → splat entirely in desktop Chrome/Edge |
| `site/` | the [demo site](https://michael-l-i.github.io/splat-local/); `site/build.sh` assembles it into `_site/` |
| `vendor/` | Brush binary, three.js and Spark builds |
| `jobs/` | per-run work dirs (gitignored) |
| `scripts/` | dev tooling only: `eval.py`, a held-out PSNR/SSIM harness for training configs; `bench.py`, the pipeline over a fixed set of hard clips |
| `docs/` | [API contract](docs/api.md), [pose mapper A/B](docs/pose-mapper.md), [step count](docs/step-count.md), [fast preset](docs/fast-preset.md), [viewer cost](docs/viewer-cost.md), [viewer fidelity](docs/viewer-fidelity.md), [benchmark](docs/benchmark.md) |
