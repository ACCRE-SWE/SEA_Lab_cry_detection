"""Transcription step: run the WhisperX batch script in its own virtual environment.

WHISPERX_VENV in config.txt (or env) is the path to the virtualenv that has
whisperx + torch installed; the venv's bin/python executes the script.
"""

import os
import subprocess
from pathlib import Path

from .. import config

SCRIPT = Path(__file__).parent / "batch_transcribe_Newest.py"


def transcribe_dir(audio_dir: str | Path, out_dir: str | Path) -> None:
    """Transcribe every audio file in audio_dir and write outputs to out_dir."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    venv = config.get("WHISPERX_VENV")
    if not venv:
        raise RuntimeError("Set WHISPERX_VENV in config.txt to the whisperx virtual environment path.")
    env = {**os.environ, "INPUT_DIR": str(audio_dir), "OUTPUT_DIR": str(out_dir)}
    token = config.get("HF_TOKEN")
    if token:
        env["HF_TOKEN"] = token
    result = subprocess.run([str(Path(venv) / "bin" / "python"), str(SCRIPT)], env=env)
    if result.returncode != 0:
        raise RuntimeError(f"batch_transcribe_Newest.py exited with code {result.returncode}")
