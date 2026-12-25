# The `fast` preset: a finished scene in under two minutes

`fast` exists to answer "did that capture work?" while you can still walk back and film it
again. It is a real reconstruction, not a preview: same stages, fewer frames, lower resolution.

## End to end

M5 Pro MacBook Pro (18-core, 48 GB), nothing else running, video in to files out. One run each:

| clip | frames | poses | training | export | total |
|---|---|---|---|---|---|
| house interior, 11 s | 5 s | 19 s | 48 s | 11 s | **1 m 23 s** |
| living room, wide angle | 5 s | 23 s | 57 s | 15 s | **1 m 40 s** |

Export includes the shareable page and the fly-through video.

## Why 1024 px and 4,000 steps

Held-out PSNR with `scripts/eval.py`, every 8th frame withheld, all renders and photos resampled
to 2048 px so that low resolutions pay for the detail they miss. One run per cell, on each
scene's full frame set (165 and 159 frames), poses fixed:

| resolution | steps | house interior | living room |
|---|---|---|---|
| 768 | 3,000 | 33.58 | 29.06 |
| **1024** | **4,000** | **34.00** | **30.35** |
| 1024 | 7,000 | 34.23 | 31.43 |
| 1536 | 10,000 | 34.78 | 32.28 |
| 2048 (`high`) | 18,000 | 35.46 | not run |

The first scene gives up 1.5 dB against `high`. The second, with more detail to resolve, is still
gaining at every row, so expect a bigger gap on busy scenes. Differences under about 0.5 dB are
noise ([step-count.md](step-count.md)).

The table isolates resolution and steps. `fast` also uses 90 frames instead of 200, which these
numbers do not cover.
