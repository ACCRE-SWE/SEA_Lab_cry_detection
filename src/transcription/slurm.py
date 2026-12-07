"""Submit one file as one SLURM job via sbatch.

Tunables via env or config.txt: SLURM_PARTITION, SLURM_TIME, SLURM_CPUS,
SLURM_MEM, SLURM_LOGS, SLURM_ACCOUNT, SLURM_GRES.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from . import config, db, subject

PARTITION = config.get("SLURM_PARTITION", "")
TIME_LIMIT = config.get("SLURM_TIME", "8:00:00")
CPUS = config.get("SLURM_CPUS", "4")
MEM = config.get("SLURM_MEM", "")
LOG_DIR = config.get("SLURM_LOGS", "slurm_logs")
ACCOUNT = config.get("SLURM_ACCOUNT", "")
GRES = config.get("SLURM_GRES", "")


def cancel(slurm_job_id: str) -> None:
    result = subprocess.run(["scancel", slurm_job_id], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"scancel failed: {result.stderr.strip()}")


def _time_limit(n_wavs: int) -> str:
    secs = 0
    for part in TIME_LIMIT.split(":"):
        secs = secs * 60 + int(part)
    secs *= max(n_wavs, 1)
    return f"{secs // 3600}:{secs % 3600 // 60:02d}:{secs % 60:02d}"


def submit(job_id: int, path: str) -> str:
    n_wavs = len(subject.Subject.from_dir(path).wavs) if Path(path).is_dir() else 1
    os.makedirs(LOG_DIR, exist_ok=True)
    lines = [
        "#!/bin/bash",
        f"#SBATCH --job-name=transcribe_{job_id}",
        f"#SBATCH --time={_time_limit(n_wavs)}",
        f"#SBATCH --cpus-per-task={CPUS}",
        f"#SBATCH --output={LOG_DIR}/transcribe_%j.out",
        f"#SBATCH --error={LOG_DIR}/transcribe_%j.err",
    ]
    if PARTITION:
        lines.append(f"#SBATCH --partition={PARTITION}")
    if ACCOUNT:
        lines.append(f"#SBATCH --account={ACCOUNT}")
    if GRES:
        lines.append(f"#SBATCH --gres={GRES}")
    if MEM:
        lines.append(f"#SBATCH --mem={MEM}")
    lines.append("module load ffmpeg")
    # same interpreter as the submitter (the project venv), not whatever `python` is on the node
    lines.append(f'"{sys.executable}" -m transcription.pipeline.runner --job-id {job_id} --path "{path}"')

    with tempfile.NamedTemporaryFile("w", suffix=".sh", delete=False) as f:
        f.write("\n".join(lines) + "\n")
        script_path = f.name
    try:
        result = subprocess.run(["sbatch", "--parsable", script_path], capture_output=True, text=True)
    finally:
        os.unlink(script_path)
    if result.returncode != 0:
        raise RuntimeError(f"sbatch failed: {result.stderr.strip()}")
    return result.stdout.split()[0]


TERMINAL_STATES = {
    "COMPLETED", "FAILED", "CANCELLED", "TIMEOUT", "NODE_FAIL",
    "OUT_OF_MEMORY", "PREEMPTED", "BOOT_FAIL", "DEADLINE", "INVALID_DEPEND",
}


def sacct_state(slurm_job_id: str) -> str | None:
    r = subprocess.run(
        ["sacct", "-j", slurm_job_id, "--format=JobID,State", "--noheader"],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return None
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == slurm_job_id:
            return parts[1]
    return None


def reconcile() -> list[str]:
    """Mark DB rows stale: Slurm says the job ended but the runner never updated the DB."""
    changed = []
    for j in db.list_jobs("pending") + db.list_jobs("processing"):
        sid = j["slurm_job_id"]
        if not sid:
            continue
        state = sacct_state(sid)
        if state is None or state not in TERMINAL_STATES:
            continue
        ok = state == "COMPLETED"
        db.finish_job(j["id"], ok, None if ok else f"slurm job ended: {state}")
        changed.append(f"job {j['id']} ({j['user']}, {j['input_path']}): {j['status']} -> {'finished' if ok else 'failed'} [slurm: {state}]")
    return changed
