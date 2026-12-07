"""End-to-end check: db lifecycle + full pipeline run through the runner."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from transcription import config, db, main as cli, slurm, subject  # noqa: E402
from transcription.pipeline import runner  # noqa: E402


class SubjectTest(unittest.TestCase):
    def test_from_dir_collects_wavs(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "1011"
            d.mkdir()
            (d / "a.wav").touch()
            (d / "b.wav").touch()
            (d / "c.txt").touch()
            s = subject.Subject.from_dir(d)
            self.assertEqual(s.id, "1011")
            self.assertEqual([p.name for p in s.wavs], ["a.wav", "b.wav"])


class ConfigTest(unittest.TestCase):
    def test_file_value_and_env_precedence(self):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
        tmp.write("# comment\nTRANSCRIBE_INPUT_DIR=/from/file\n")
        tmp.close()
        os.environ["TRANSCRIBE_CONFIG"] = tmp.name
        os.environ.pop("TRANSCRIBE_INPUT_DIR", None)
        self.assertEqual(config.get("TRANSCRIBE_INPUT_DIR"), "/from/file")
        os.environ["TRANSCRIBE_INPUT_DIR"] = "/from/env"
        self.assertEqual(config.get("TRANSCRIBE_INPUT_DIR"), "/from/env")
        os.unlink(tmp.name)


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["TRANSCRIBE_DB"] = os.path.join(self.tmp.name, "test.db")
        os.environ["TRANSCRIBE_OUT"] = os.path.join(self.tmp.name, "outputs")
        db.init()

    def make_subject(self, name: str, n_wavs: int = 1) -> Path:
        d = Path(self.tmp.name) / "in" / name
        d.mkdir(parents=True)
        for i in range(n_wavs):
            (d / f"{name}_{i}.wav").touch()
        return d

    def patch_transcribe_dir(self, fake):
        orig = runner.transcription.transcribe_dir
        runner.transcription.transcribe_dir = fake
        self.addCleanup(setattr, runner.transcription, "transcribe_dir", orig)

    def patch_detect_cry(self, fake):
        orig = runner.cry_detection.detect_cry
        runner.cry_detection.detect_cry = fake
        self.addCleanup(setattr, runner.cry_detection, "detect_cry", orig)

    def test_job_lifecycle_success(self):
        subj = self.make_subject("1011", n_wavs=2)
        job_id = db.add_job("alice", str(subj))
        self.assertEqual(db.get_job(job_id)["status"], "pending")

        calls = []

        def fake_transcribe_dir(audio_dir, out_dir):
            calls.append((audio_dir, str(out_dir)))
            Path(out_dir).mkdir(parents=True, exist_ok=True)
            for w in subject.Subject.from_dir(Path(audio_dir)).wavs:
                (Path(out_dir) / f"{w.name}.json").write_text("{}")

        self.patch_transcribe_dir(fake_transcribe_dir)
        cry_calls = []
        self.patch_detect_cry(lambda wav, out_dir: cry_calls.append(str(wav)))
        runner.run(job_id, str(subj))

        self.assertEqual(calls, [(str(subj), str(Path(os.environ["TRANSCRIBE_OUT"]) / "1011" / "transcription"))])
        job = db.get_job(job_id)
        self.assertEqual(job["status"], "finished")
        self.assertTrue(job["finished_at"])
        out = Path(os.environ["TRANSCRIBE_OUT"]) / "1011" / "transcription"
        for stem in ("1011_0", "1011_1"):
            self.assertTrue((out / f"{stem}.wav.json").exists())
        self.assertEqual(cry_calls, sorted(str(subj / f"1011_{i}.wav") for i in range(2)))

    def test_job_lifecycle_failure(self):
        subj = self.make_subject("bad")
        job_id = db.add_job("bob", str(subj))

        def boom(audio_dir, out_dir):
            raise ValueError("no such audio")

        orig = runner.transcription.transcribe_dir
        runner.transcription.transcribe_dir = boom
        try:
            with self.assertRaises(ValueError):
                runner.run(job_id, str(subj))
        finally:
            runner.transcription.transcribe_dir = orig

        job = db.get_job(job_id)
        self.assertEqual(job["status"], "failed")
        self.assertIn("ValueError", job["error"])

    def test_self_register(self):
        subj = self.make_subject("c")
        job_id = db.add_job("carol", str(subj))
        self.assertEqual(len(db.list_jobs()), 1)
        self.patch_transcribe_dir(lambda audio_dir, out_dir: Path(out_dir).mkdir(parents=True, exist_ok=True))
        self.patch_detect_cry(lambda wav, out_dir: None)
        runner.run(job_id, str(subj))
        self.assertEqual(db.list_jobs("failed"), [])

    def test_unprocessed_subjects(self):
        d = Path(self.tmp.name) / "month"
        (d / "1001").mkdir(parents=True)
        (d / "1002").mkdir()
        (d / "1001" / "a.wav").touch()
        (d / "1002" / "b.wav").touch()
        db.add_job("alice", str(d / "1002"))
        os.environ["TRANSCRIBE_INPUT_DIR"] = str(d)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli.Main().unprocessed()
        out = buf.getvalue()
        self.assertIn("1001", out)
        self.assertNotIn("1002", out)

    def test_status_shows_clip_progress(self):
        subj = self.make_subject("1011", n_wavs=2)
        job_id = db.add_job("alice", str(subj))
        db.start_job(job_id)
        (Path(os.environ["TRANSCRIBE_OUT"]) / "1011" / "cry_detection" / "1011_0").mkdir(parents=True)
        (Path(os.environ["TRANSCRIBE_OUT"]) / "1011" / "cry_detection" / "1011_0" / "predictions.csv").touch()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli.Main().status()
        self.assertIn("clips: 1/2", buf.getvalue())

    def test_inbox_unsubmitted_only(self):
        d = Path(self.tmp.name) / "inbox"
        (d / "sub").mkdir(parents=True)
        (d / "a.wav").touch()
        (d / "b.mp3").touch()
        (d / "notes.txt").touch()
        (d / "sub" / "c.flac").touch()
        db.add_job("alice", str(d / "a.wav"))
        self.assertEqual(db.inbox_files(str(d)), [str(d / "b.mp3")])
        self.assertEqual(db.inbox_files(str(Path(self.tmp.name) / "missing")), [])

    def test_cancel_calls_scancel(self):
        class R:
            def __init__(self, rc, err=""):
                self.returncode, self.stderr = rc, err

        orig = slurm.subprocess.run
        try:
            slurm.subprocess.run = lambda cmd, **kw: (self.assertEqual(cmd, ["scancel", "42"]), R(0))[1]
            slurm.cancel("42")
            slurm.subprocess.run = lambda cmd, **kw: R(1, "no such job")
            with self.assertRaises(RuntimeError):
                slurm.cancel("43")
        finally:
            slurm.subprocess.run = orig

    def test_submit_sbatch_optional_flags(self):
        class R:
            returncode, stdout, stderr = 0, "77\n", ""

        job = db.add_job("alice", "/in/x.wav")
        captured = {}

        def fake_run(cmd, **kw):
            captured["script"] = Path(cmd[2]).read_text()
            return R()

        orig = slurm.subprocess.run, slurm.ACCOUNT, slurm.GRES
        try:
            slurm.subprocess.run = fake_run
            slurm.ACCOUNT, slurm.GRES = "", ""
            slurm.submit(job, "/in/x.wav")
            self.assertNotIn("--account", captured["script"])
            self.assertNotIn("--gres", captured["script"])
            slurm.ACCOUNT, slurm.GRES = "myproj", "gpu:a100:1"
            slurm.submit(job, "/in/x.wav")
            self.assertIn("#SBATCH --account=myproj", captured["script"])
            self.assertIn("#SBATCH --gres=gpu:a100:1", captured["script"])
        finally:
            slurm.subprocess.run, slurm.ACCOUNT, slurm.GRES = orig

    def test_reconcile_marks_stale_rows(self):
        ok = db.add_job("alice", "/in/a.wav")
        bad = db.add_job("alice", "/in/b.wav")
        queued = db.add_job("alice", "/in/c.wav")
        db.set_slurm_job_id(ok, "101")
        db.set_slurm_job_id(bad, "102")
        db.set_slurm_job_id(queued, "103")
        db.start_job(ok)
        db.start_job(bad)
        db.start_job(queued)
        states = {"101": "COMPLETED", "102": "TIMEOUT", "103": "RUNNING"}
        slurm.sacct_state = lambda sid: states[sid]
        changed = slurm.reconcile()
        self.assertEqual(len(changed), 2)
        self.assertEqual(db.get_job(ok)["status"], "finished")
        self.assertEqual(db.get_job(bad)["status"], "failed")
        self.assertIn("TIMEOUT", db.get_job(bad)["error"])
        self.assertEqual(db.get_job(queued)["status"], "processing")

    def test_status_filter(self):
        sa, sb = self.make_subject("a"), self.make_subject("b")
        a = db.add_job("u", str(sa))
        b = db.add_job("u", str(sb))
        self.patch_transcribe_dir(lambda audio_dir, out_dir: Path(out_dir).mkdir(parents=True, exist_ok=True))
        self.patch_detect_cry(lambda wav, out_dir: None)
        runner.run(a, str(sa))
        self.assertEqual([j["id"] for j in db.list_jobs("finished")], [a])
        self.assertEqual([j["id"] for j in db.list_jobs("pending")], [b])


if __name__ == "__main__":
    unittest.main()
