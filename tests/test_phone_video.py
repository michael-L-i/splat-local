import importlib.util
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from server.pipeline import Job
from server.stages import frames, hdr


class HdrColourTests(unittest.TestCase):
    def test_grey_stays_grey_and_never_gets_darker_with_more_light(self):
        for transfer in hdr.HDR_TRANSFERS:
            grey = np.repeat(np.linspace(0, 1, 101)[:, None], 3, axis=1)
            out = hdr.to_sdr(grey, transfer)
            np.testing.assert_allclose(out, out[:, :1].repeat(3, axis=1), atol=0.01)
            self.assertTrue((np.diff(out[:, 0]) >= -1e-9).all(), transfer)

    def test_bright_areas_keep_their_detail(self):
        # Levels 0.8 and 0.95 are a sunlit wall and a window in iPhone footage.
        wall, window = hdr.to_sdr(np.array([[0.8] * 3, [0.95] * 3]), "arib-std-b67")[:, 0]
        self.assertLess(wall, 0.8)
        self.assertLess(window, 0.95)
        self.assertGreater(window - wall, 0.1)

    def test_colours_gain_the_saturation_the_wide_gamut_encoding_hides(self):
        out = hdr.to_sdr(np.array([0.6, 0.4, 0.4]), "arib-std-b67")
        self.assertGreater(out[0] - out[1], 0.2)

    def test_lookup_table_lists_red_fastest(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x.cube"
            hdr.write_lut(path, "arib-std-b67")
            lines = path.read_text().splitlines()
        self.assertEqual(len(lines), 1 + 33**3)
        r, _, b = map(float, lines[1 + 32].split())
        self.assertGreater(r, b)


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class FrameTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.work = Path(self.dir.name) / "it's a (job)"
        self.work.mkdir()

    def make(self, name, *args):
        path = self.work / name
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1:r=30",
                        *args, str(path)], check=True)
        return path

    def test_hdr_copy_is_sdr_and_keeps_shape(self):
        for size, wanted in (("320x180", (160, 90)), ("180x320", (90, 160))):
            video = self.make(f"{size}.mp4", "-vf", f"scale={size.replace('x', ':')},setparams="
                              "color_trc=arib-std-b67:color_primaries=bt2020:colorspace=bt2020nc",
                              "-c:v", "libx264")
            self.assertEqual(frames._transfer(video), "arib-std-b67")
            job = Job("t", "fast", "colmap")
            sdr = frames._hdr_to_sdr(job, video, "arib-std-b67", 10, 160)
            self.assertEqual(frames._transfer(sdr), "bt709")
            out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                  "stream=width,height", "-of", "csv=p=0", str(sdr)],
                                 capture_output=True, text=True).stdout
            self.assertEqual(tuple(map(int, out.strip().split(","))), wanted)
            self.assertFalse((self.work / "hdr.cube").exists())

    def test_duration_is_measured_when_the_file_does_not_state_it(self):
        video = self.make("clip.mp4", "-c:v", "libx264")
        self.assertAlmostEqual(frames._measured_duration(video), 1, delta=0.15)

    def test_not_a_video(self):
        path = self.work / "notes.mp4"
        path.write_text("hello")
        with self.assertRaisesRegex(RuntimeError, "could not read this video"):
            frames._measured_duration(path)


@unittest.skipUnless(importlib.util.find_spec("torch"), "needs the da3 dependency group")
class SlicedAttentionTests(unittest.TestCase):
    def test_same_result_as_computing_it_whole(self):
        import torch

        from server.stages import da3_cli

        q, k, v = (torch.randn(2, 4, 300, 16) for _ in range(3))
        mask = torch.rand(1, 1, 300, 300) > 0.3
        with patch.object(da3_cli, "_MAX_BYTES", 8 * 300 * 4 * 64):
            for m in (None, mask):
                out = da3_cli.sliced_attention(q, k, v, attn_mask=m)
                torch.testing.assert_close(out, da3_cli._whole(q, k, v, attn_mask=m))


if __name__ == "__main__":
    unittest.main()
