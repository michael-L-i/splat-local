import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from fastapi.testclient import TestClient

from server import cli, main, pipeline
from server.stages import flythrough


def yaw(degrees):
    a = np.radians(degrees) / 2
    return [float(np.cos(a)), 0.0, float(np.sin(a)), 0.0]


class LibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.jobs = Path(temp.name)
        for target, name, value in ((pipeline, "JOBS_DIR", self.jobs), (main, "JOBS", {})):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.client = TestClient(main.app, base_url="http://127.0.0.1:8000")

    def _saved(self, job_id, **state):
        job = pipeline.Job(job_id, "high", "colmap", name=state.pop("name", ""))
        job.work.mkdir()
        job.update(**state)
        job.save()
        return job

    def test_finished_scene_survives_a_restart_and_can_be_deleted(self):
        self._saved("abc", name="kitchen", stage="done", artifacts=[{"name": "scene.ply"}])
        (self.jobs / "abc" / "thumb.jpg").write_bytes(b"jpg")
        listed = self.client.get("/api/jobs").json()
        self.assertEqual([(s["job_id"], s["name"], s["stage"]) for s in listed], [("abc", "kitchen", "done")])
        self.assertEqual(self.client.get("/api/jobs/abc").json()["artifacts"], [{"name": "scene.ply"}])
        self.assertEqual(self.client.get("/api/jobs/abc/files/thumb.jpg").content, b"jpg")
        self.assertEqual(self.client.delete("/api/jobs/abc").status_code, 200)
        self.assertFalse((self.jobs / "abc").exists())
        self.assertEqual(self.client.get("/api/jobs").json(), [])

    def test_interrupted_job_is_listed_as_failed_but_a_live_one_is_left_alone(self):
        self._saved("dead", stage="train")
        saved = json.loads((self.jobs / "dead" / "job.json").read_text())
        (self.jobs / "dead" / "job.json").write_text(json.dumps({**saved, "pid": 2**22 + 12345}))
        self._saved("live", stage="train")  # this process's pid: alive
        listed = self.client.get("/api/jobs").json()
        self.assertEqual([(s["job_id"], s["stage"]) for s in listed], [("dead", "error")])

    def test_scenes_from_before_jobs_were_saved_are_listed(self):
        (self.jobs / "old" / "exports").mkdir(parents=True)
        (self.jobs / "old" / "exports" / "scene.ply").write_bytes(b"ply")
        (self.jobs / "_eval").mkdir()
        (self.jobs / "broken").mkdir()
        (self.jobs / "broken" / "job.json").write_text("{")
        self.assertEqual([s["job_id"] for s in self.client.get("/api/jobs").json()], ["old"])

    def test_running_job_cannot_be_deleted(self):
        main.JOBS["run"] = self._saved("run", stage="train")
        self.assertEqual(self.client.delete("/api/jobs/run").status_code, 409)
        self.assertTrue((self.jobs / "run").exists())

    def test_job_ids_cannot_reach_outside_the_jobs_folder(self):
        for path in ("..", "%2e%2e", "..%2f..%2fetc"):
            self.assertIn(self.client.delete(f"/api/jobs/{path}").status_code, (404, 405))

    def test_every_finished_run_is_saved_even_when_it_fails(self):
        job = pipeline.Job("bad", "high", "colmap")
        # CI has no COLMAP; the pose stages only need the import to succeed here.
        with patch.dict(sys.modules, {"pycolmap": Mock()}), \
             patch("server.stages.frames.run", side_effect=RuntimeError("no video")):
            pipeline._run_sync(job)
        state = json.loads((self.jobs / "bad" / "job.json").read_text())["state"]
        self.assertEqual(state["stage"], "error")
        self.assertIn("no video", state["error"])


class FlythroughTests(unittest.TestCase):
    def walk(self, n=80):
        return [{"position": [i * 0.1, 0.05 * (-1) ** i, 0.0], "rotation": yaw(90 * i / (n - 1)),
                 "width": 1080, "height": 1920, "fov": 70.0} for i in range(n)]

    def test_path_follows_the_footage_without_the_shake(self):
        positions, forwards = flythrough.camera_path(self.walk())
        self.assertLess(positions[0][0], 0.5)
        self.assertGreater(positions[-1][0], 7.4)
        self.assertLess(np.abs(positions[len(positions) // 4:-len(positions) // 4, 1]).max(), 0.02)
        self.assertGreater(forwards[0][2], 0.95)
        self.assertGreater(forwards[-1][0], 0.95)

    def test_degenerate_paths_stay_finite(self):
        same = [self.walk()[0]] * 5
        for cameras in (same, self.walk(2)):
            for rows in flythrough.camera_path(cameras):
                self.assertTrue(np.isfinite(rows).all())
            json.dumps(flythrough.viewer_settings(cameras), allow_nan=False)

    def test_video_keeps_the_footage_shape_with_even_sides(self):
        width, height = flythrough.render_size({"width": 1081, "height": 1920})
        self.assertEqual(height, 1280)
        self.assertEqual((width % 2, height % 2), (0, 0))
        self.assertLess(width, height)


class CliTests(unittest.TestCase):
    def test_results_never_overwrite_an_earlier_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            wanted = Path(temp) / "kitchen-splat"
            self.assertEqual(cli._free_folder(wanted), wanted)
            wanted.mkdir()
            self.assertEqual(cli._free_folder(wanted).name, "kitchen-splat-2")

    def test_missing_video_is_reported_relative_to_the_caller(self):
        with patch.dict(os.environ, {"SPLAT_CWD": "/nowhere"}):
            self.assertEqual(cli.main(["clip.mp4"]), 2)


if __name__ == "__main__":
    unittest.main()
