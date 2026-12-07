"""CLI for the transcription pipeline.

Usage:
    python -m transcription.main status          # list all jobs
    python -m transcription.main subjects        # list all subject ids
    python -m transcription.main submit 1011,1012   # submit subjects (or: submit -f ids.txt)
    python -m transcription.pipeline.runner --path FILE   # run a job (called by Slurm)
"""

import argparse
import getpass
import os
from pathlib import Path

from . import config, db, slurm, subject



class Main:
    def __init__(self) -> None:
        db.init()

    def status(self) -> None:
        jobs = db.list_jobs()
        if not jobs:
            print("No jobs found.")
            return
        print(f'{"ID":>4}  {"Participant":<14}  {"Project":<28}  {"Status":<10}  {"Slurm":<8}')
        print("─" * 80)
        for j in jobs:
            p = Path(j["input_path"]) if j["input_path"] else Path("")
            pid = p.name
            project = p.parent.name if p.parent.name != p.name else ""
            print(f'{j["id"]:>4}  {pid:<14}  {project:<28}  {j["status"]:<10}  {j["slurm_job_id"] or "—":<8}')
            if j["status"] in ("processing", "failed"):
                done, total = self.clip_progress(j)
                if total:
                    print(f'      └─ clips: {done}/{total}')
            if j["error"]:
                print(f'      └─ error: {j["error"]}')

    def clip_progress(self, job: dict) -> tuple[int, int]:
        path = job["input_path"]
        if not path or not Path(path).is_dir():
            return 0, 0
        subj = subject.Subject.from_dir(Path(path))
        if not subj.wavs:
            return 0, 0
        out = Path(os.environ.get("TRANSCRIBE_OUT", "outputs")) / subj.id / "cry_detection"
        done = len(list(out.glob("*/predictions.csv")))
        return done, len(subj.wavs)

    def inbox(self) -> None:
        d = config.get("TRANSCRIBE_INPUT_DIR", "")
        if not d:
            print("Edit config.txt to set TRANSCRIBE_INPUT_DIR.")
            return
        subjects = db.pending_subjects(d)
        for p in subjects:
            print(p)
        print(f"{len(subjects)} unsubmitted subject(s) in {d}")

    def unprocessed(self) -> None:
        d = config.get("TRANSCRIBE_INPUT_DIR", "")
        if not d:
            print("Edit config.txt to set TRANSCRIBE_INPUT_DIR.")
            return
        pending = db.pending_subjects(d)
        for p in pending:
            s = subject.Subject.from_dir(p)
            print(f"{s.id}  ({len(s.wavs)} wav(s))")
        if not pending:
            print("All subjects processed.")


    def subjects(self) -> None:
        d = config.get("TRANSCRIBE_INPUT_DIR", "")
        if not d or not Path(d).is_dir():
            print("Edit config.txt to set TRANSCRIBE_INPUT_DIR.")
            return
        pending = set(db.pending_subjects(d))
        for p in sorted(Path(d).iterdir()):
            if p.is_dir():
                s = subject.Subject.from_dir(p)
                state = "unsubmitted" if str(p) in pending else ("submitted" if s.wavs else "no wavs")
                print(f"{s.id:<14}  {len(s.wavs):>4} wav(s)  {state}")

    def submit(self, ids: list[str], force: bool = False) -> None:
        d = config.get("TRANSCRIBE_INPUT_DIR", "")
        if not d or not Path(d).is_dir():
            print("Edit config.txt to set TRANSCRIBE_INPUT_DIR.")
            return
        pending = set(db.pending_subjects(d))
        user = getpass.getuser()
        for sid in ids:
            path = str(Path(d) / sid)
            if path not in pending:
                # force only bypasses "already submitted"; "/" in sid would escape the input dir
                exists = "/" not in sid and subject.Subject.from_dir(path).wavs
                if not exists or not force:
                    print(f"skip {sid}: {'already submitted (use --force)' if exists else 'not found or has no wavs'}")
                    continue
            job_id = db.add_job(user, path)
            try:
                slurm_job_id = slurm.submit(job_id, path)
            except Exception as e:
                db.delete_job(job_id)  # keep the subject unsubmitted so it can be retried
                print(f"FAIL {sid}: {e}")
                continue
            db.set_slurm_job_id(job_id, slurm_job_id)
            print(f"submitted {sid}: job {job_id}, slurm {slurm_job_id}")

    def reconcile(self) -> None:
        changed = slurm.reconcile()
        if changed:
            for line in changed:
                print(line)
        else:
            print("Nothing to reconcile — all rows match Slurm.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("status", help="list all jobs")
    sub.add_parser("inbox", help="list inbox subjects not yet submitted")
    sub.add_parser("unprocessed", help="list subjects with unprocessed wav files")
    sub.add_parser("reconcile", help="mark rows stale relative to sacct")
    sub.add_parser("subjects", help="list all subject ids in TRANSCRIBE_INPUT_DIR")
    sp = sub.add_parser("submit", help="submit subjects as SLURM jobs")
    sp.add_argument("ids", nargs="*", help="subject ids, comma and/or space separated")
    sp.add_argument("--force", action="store_true", help="resubmit subjects that were already submitted")
    sp.add_argument("-f", "--file", help="file of subject ids (one per line or comma separated)")
    args = ap.parse_args()
    m = Main()
    if args.command == "submit":
        lines = args.ids + (Path(args.file).read_text().splitlines() if args.file else [])
        raw = " ".join(line.split("#", 1)[0] for line in lines)
        ids = list(dict.fromkeys(raw.replace(",", " ").split()))
        if not ids:
            ap.error("submit: give subject ids or -f FILE")
        m.submit(ids, args.force)
    else:
        getattr(m, args.command)()


if __name__ == "__main__":
    main()
