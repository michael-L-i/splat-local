import unittest

import numpy as np

from server.stages.sfm_common import upright_rotation


def _rot(axis, deg):
    a = np.radians(deg)
    c, s = np.cos(a), np.sin(a)
    return np.array({
        "x": [[1, 0, 0], [0, c, -s], [0, s, c]],
        "y": [[c, 0, s], [0, 1, 0], [-s, 0, c]],
        "z": [[c, -s, 0], [s, c, 0], [0, 0, 1]],
    }[axis])


class UprightTests(unittest.TestCase):
    """Cameras are built level in a y-down world, then the world is tipped over."""

    def _tilt_after(self, pans, pitch, roll_noise=0.0, tip=None):
        rng = np.random.default_rng(0)
        tip = _rot("x", 50) @ _rot("z", 25) if tip is None else tip
        cams = np.stack([
            tip @ _rot("y", p) @ _rot("x", pitch) @ _rot("z", rng.normal(0, roll_noise)) for p in pans
        ])
        down = upright_rotation(cams) @ tip @ np.array([0.0, 1.0, 0.0])
        return np.degrees(np.arccos(np.clip(down[1], -1, 1)))

    def test_levels_a_walkthrough_shot_looking_down(self):
        self.assertLess(self._tilt_after(np.linspace(0, 200, 60), pitch=-30), 1.0)

    def test_tolerates_handheld_roll(self):
        self.assertLess(self._tilt_after(np.linspace(0, 120, 60), pitch=-15, roll_noise=4), 3.0)

    def test_without_panning_falls_back_to_image_down(self):
        self.assertLess(self._tilt_after(np.zeros(20), pitch=0), 0.1)

    def test_upside_down_world_is_flipped(self):
        self.assertLess(self._tilt_after(np.linspace(0, 90, 30), 0, tip=np.diag([1.0, -1.0, -1.0])), 0.1)

    def test_result_is_a_rotation(self):
        r = upright_rotation(np.stack([_rot("y", a) @ _rot("x", 20) for a in range(0, 90, 5)]))
        np.testing.assert_allclose(r @ r.T, np.eye(3), atol=1e-9)
        self.assertAlmostEqual(np.linalg.det(r), 1.0)


if __name__ == "__main__":
    unittest.main()
