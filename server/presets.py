from dataclasses import dataclass


@dataclass(frozen=True)
class Preset:
    frames: int
    max_resolution: int
    total_steps: int
    growth_stop: int
    max_splats: int
    export_every: int
    lpips_weight: float = 0.0


PRESETS = {
    # For seeing whether a capture worked. Resolution is the lever: see docs/fast-preset.md.
    "fast": Preset(
        frames=90,
        max_resolution=1024,
        total_steps=4_000,
        growth_stop=3_000,
        max_splats=1_000_000,
        export_every=250,
    ),
    "preview": Preset(
        frames=100,
        max_resolution=1536,
        total_steps=10_000,
        growth_stop=6_000,
        max_splats=1_500_000,
        export_every=500,
    ),
    "high": Preset(
        frames=200,
        max_resolution=2048,
        # 18k, not 30k: held-out PSNR stops moving once densification stops. Growth ends at
        # 15k either way, and the 12k steps after it were buying nothing measurable — n=5 per
        # arm puts the difference at +0.39 dB in 18k's favour, 95% CI [-0.16, +0.93], against
        # 1.78x the training speed. Not a quality *gain*: the interval includes zero. The
        # claim is that it is no worse, and 2x faster. See docs/step-count.md.
        # growth_stop stays at 15k on purpose — it is the arm that was actually measured.
        total_steps=18_000,
        growth_stop=15_000,
        max_splats=4_000_000,
        export_every=1000,
    ),
    "max": Preset(
        frames=250,
        max_resolution=2560,
        total_steps=45_000,
        growth_stop=25_000,
        max_splats=6_000_000,
        export_every=1000,
        lpips_weight=0.25,
    ),
}

DEFAULT_PRESET = "high"
