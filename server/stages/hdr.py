"""HDR video to the SDR colours people expect from it.

iPhones record HLG by default. Its pixel values mean something else than an SDR photo's, so
writing them straight to JPEG gives pale, flat frames, and the scene is trained on those.

The usual ffmpeg answer is the `zscale` filter, which Homebrew's build leaves out. `lut3d` is in
every build, so the conversion is worked out here and handed over as a lookup table.
"""
from pathlib import Path

import numpy as np

# Transfer names as ffprobe reports them.
HDR_TRANSFERS = ("arib-std-b67", "smpte2084")  # HLG, PQ

_SIZE = 33
_PEAK_NITS = 1000.0

# How bright a pixel should end up, by the HLG level of its brightest channel. Measured from
# macOS's own HDR to SDR conversion of 12 iPhone clips, which agreed closely with each other.
# The textbook mapping (paper white at level 0.75) blew out 9-44% of the pixels in such clips:
# phones put bright walls and windows well above that.
_LEVELS = [0, .09, .16, .22, .28, .34, .41, .47, .53, .59, .66, .72, .78, .84, .91, .97, 1]
_BRIGHTNESS = [0, .10, .15, .20, .26, .31, .36, .40, .45, .50, .55, .61, .68, .76, .84, .91, .94]
_GAMMA = 2.2

_LUMA_2020 = np.array([0.2627, 0.6780, 0.0593])
_BT2020_TO_709 = np.array([
    [1.660491, -0.587641, -0.072850],
    [-0.124550, 1.132900, -0.008349],
    [-0.018151, -0.100579, 1.118730],
])


def _hlg_to_nits(signal: np.ndarray) -> np.ndarray:
    a, b, c = 0.17883277, 0.28466892, 0.55991073
    scene = np.where(signal <= 0.5, signal**2 / 3, (np.exp((signal - c) / a) + b) / 12)
    luma = np.maximum(scene @ _LUMA_2020, 1e-9)[..., None]
    return _PEAK_NITS * luma**0.2 * scene  # the 1.2 system gamma of a 1000-nit display


def _pq_to_nits(signal: np.ndarray) -> np.ndarray:
    m1, m2, c1, c2, c3 = 0.1593017578125, 78.84375, 0.8359375, 18.8515625, 18.6875
    p = signal ** (1 / m2)
    return 10000 * (np.maximum(p - c1, 0) / (c2 - c3 * p)) ** (1 / m1)


def to_sdr(signal: np.ndarray, transfer: str) -> np.ndarray:
    """(..., 3) BT.2020 HDR signal in 0..1 to BT.709 SDR signal in 0..1."""
    nits = _pq_to_nits(signal) if transfer == "smpte2084" else _hlg_to_nits(signal)

    # One factor for all three channels, taken from the brightest, keeps the hue.
    brightest = np.maximum(nits.max(axis=-1, keepdims=True), 1e-6)
    grey = np.linspace(0, 1, 1001)
    grey_nits = _hlg_to_nits(np.repeat(grey[:, None], 3, axis=1))[:, 0]
    level = np.interp(brightest, grey_nits, grey)
    light = nits / brightest * np.interp(level, _LEVELS, _BRIGHTNESS) ** _GAMMA

    return np.clip(light @ _BT2020_TO_709.T, 0, 1) ** (1 / _GAMMA)


def write_lut(path: Path, transfer: str) -> None:
    """The conversion as a .cube file: red varies fastest."""
    steps = np.linspace(0, 1, _SIZE)
    b, g, r = np.meshgrid(steps, steps, steps, indexing="ij")
    table = to_sdr(np.stack([r, g, b], axis=-1).reshape(-1, 3), transfer)
    with path.open("w") as f:
        f.write(f"LUT_3D_SIZE {_SIZE}\n")
        np.savetxt(f, table, fmt="%.6f")
