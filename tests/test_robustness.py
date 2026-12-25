import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from server import doctor, pipeline
from server.main import app
from server.stages import export, frames


class LocalOnlyTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app, base_url="http://127.0.0.1:8000")

    def test_local_names_are_served(self):
        for host in ("127.0.0.1:8000", "localhost:8000", "[::1]:8000"):
            r = self.client.get("/api/jobs/active", headers={"host": host})
            self.assertEqual(r.status_code, 200, host)

    def test_rebound_host_is_refused(self):
        r = self.client.get("/api/jobs/active", headers={"host": "evil.example"})
        self.assertEqual(r.status_code, 403)

    def test_post_from_another_site_is_refused(self):
        r = self.client.post("/api/jobs/x/cancel", headers={"origin": "https://evil.example"})
        self.assertEqual(r.status_code, 403)
        r = self.client.post("/api/jobs/x/cancel", headers={"origin": "http://127.0.0.1:8000"})
        self.assertEqual(r.status_code, 404)  # reached the handler


class DoctorTests(unittest.TestCase):
    def test_ffmpeg_that_dies_in_the_loader_is_not_ok(self):
        dead = SimpleNamespace(returncode=-6, stdout="", stderr="dyld[1]: Library not loaded: libx265")
        with patch.object(doctor.subprocess, "run", return_value=dead), \
             patch.object(doctor.shutil, "which", return_value="/opt/homebrew/bin/ffmpeg"):
            check = doctor._check_media_tool("ffmpeg")
        self.assertFalse(check.ok)
        self.assertIn("does not start", check.detail)
        self.assertEqual(check.fix, "brew upgrade ffmpeg")

    def test_missing_optional_tool_does_not_block(self):
        checks = [doctor.Check("a", True, ""), doctor.Check("node", False, "", required=False)]
        with patch.object(doctor, "run_checks", return_value=checks):
            self.assertTrue(doctor.report()["ok"])


class ErrorTests(unittest.TestCase):
    def test_tool_failure_reports_what_the_tool_said_and_keeps_a_log(self):
        exc = subprocess.CalledProcessError(1, ["/usr/bin/ffmpeg", "-i", "x"], "", "a\nbad header\n")
        self.assertEqual(pipeline._describe(exc), "ffmpeg failed: bad header")
        with tempfile.TemporaryDirectory() as temp:
            job = pipeline.Job("test", "high", "colmap")
            job.work = Path(temp)
            log = pipeline._write_error_log(job, exc)
            self.assertIn("bad header", log.read_text())

    def test_unreadable_video_gets_a_plain_message(self):
        for stderr, expected in (("Library not loaded: x", "brew upgrade"), ("moov atom", "could not read")):
            result = SimpleNamespace(stdout="", stderr=stderr, returncode=1)
            with patch.object(frames.subprocess, "run", return_value=result), \
                 self.assertRaisesRegex(RuntimeError, expected):
                frames._ffprobe_duration(Path("x.mp4"))


class ExportFormatTests(unittest.TestCase):
    def test_exporter_and_formats_are_pinned(self):
        self.assertRegex(export.SPLAT_TRANSFORM, r"@\d+\.\d+\.\d+$")
        with tempfile.TemporaryDirectory() as temp:
            job = pipeline.Job("test", "high", "colmap")
            with patch.object(export, "run_subprocess") as run:
                export._transform(job, "scene.spz", ["in.ply", f"{temp}/scene.spz"])
            command = run.call_args.args[1]
            self.assertEqual(command[command.index("--sog-version") + 1], "2")
            self.assertEqual(command[command.index("--spz-version") + 1], "3")


if __name__ == "__main__":
    unittest.main()
