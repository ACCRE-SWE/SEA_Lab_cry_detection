"""Pipeline runner: executed on the Slurm worker, one subject (all its wavs) per job.

Usage:
    python -m transcription.pipeline.runner --job-id 42 --path /shared/in/6-mo/1011   (UI-submitted)
    python -m transcription.pipeline.runner --path /shared/in/6-mo/1011               (self-registers)
"""

import argparse
import getpass
import os
import time
from pathlib import Path

from .. import db, subject
from . import cry_detection, transcription


def run(job_id: int, path: str) -> None:
    started = time.monotonic()
    db.start_job(job_id)
    subj = subject.Subject.from_dir(path)
    out_root = Path(os.environ.get("TRANSCRIBE_OUT", "outputs")) / subj.id
    wavs = subj.wavs
    try:
        trans_done = out_root / "transcription" / ".done"
        if trans_done.exists():
            print(f"[runner] transcription already done, skipping step 1 (job {job_id})")
        else:
            transcription.transcribe_dir(path, out_root / "transcription")
            trans_done.write_text("")
        for wav in wavs:
            cry_detection.detect_cry(wav, out_root / "cry_detection" / wav.stem)
    except Exception as e:
        db.finish_job(job_id, False, f"{type(e).__name__}: {e}")
        raise
    finally:
        elapsed = int(time.monotonic() - started)
        print(f"[runner] job {job_id} finished in {elapsed // 60}m {elapsed % 60}s")
    db.finish_job(job_id, True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--job-id", type=int, default=None)
    ap.add_argument("--path", required=True)
    args = ap.parse_args()

    db.init()
    if args.job_id is not None:
        job_id = args.job_id
    else:
        job_id = db.add_job(getpass.getuser(), args.path)
    run(job_id, args.path)


if __name__ == "__main__":
    main()
