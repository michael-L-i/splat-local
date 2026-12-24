# Viewer fidelity: matching what was trained

The app's viewer drew finished scenes several dB worse than the trainer had fitted them. Three
defaults were responsible.

## Measurement

Render a trained scene at five captured camera poses and compare each with the undistorted
photo from that pose (PSNR, higher is better). These are training views, so the numbers say how
faithfully the splats are *drawn*, not how good the reconstruction is.

A 232k-splat interior, 1142x591, `fast`-size training. "Reference" is splat-transform's
own rasteriser:

| file | reference | viewer before | viewer after |
|---|---|---|---|
| `scene.ply` | 30.46 | 25.00 | 29.12 |
| `.sog`, nothing filtered | 29.64 | | 28.47 |
| `.sog`, `opacity > 0.05` (previously shipped) | 26.17 | **23.70** | |

What the app shows went from 23.70 to **28.47 dB**. On a second scene (135k splats, 2048 px
training) it went from 29.66 to **31.55 dB**.

## Causes

- **Sort order.** Spark sorts by distance from the eye. Brush, like the original 3DGS, blends by
  depth along the view axis. The two disagree away from the centre of a wide view. `sortRadial:
  false` alone: 25.00 to 27.66 dB on the first scene.
- **Precision.** Spark's default packs a splat into 16 bytes. `extSplats` and `accumExtSplats`
  use 32. Together with the sort order: 29.12 dB.
- **The opacity filter.** Dropping splats below 0.05 opacity was thought to be invisible. It
  costs 4 dB in the reference renderer (30.46 to 26.50, both `.ply`). Each splat is
  faint, but there are a great many of them.

Level of detail, `blurAmount`, `maxStdDev`, `minAlpha` and `maxPixelRadius` made no measurable
difference, so they keep their existing values.

## Cost

At 2880x1700, the old and new settings drew a frame in similar time (37 and 33 ms, with a
training run sharing the GPU, so only the comparison means anything). Base splat memory doubles, to
32 bytes each: about 5 MB for 150k splats.
