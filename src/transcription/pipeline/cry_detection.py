"""Cry detection step: run the Infant-Crying-Detection scripts (preprocessing, then predict) in an Apptainer container.

CRY_DETECTION_IMAGE in config.txt (or env) is the path to the .sif image
with librosa/tensorflow/sklearn/pyAudioAnalysis installed. Writes
preprocessed.csv and predictions.csv into out_dir.
"""

import os
import subprocess
from pathlib import Path

from .. import config

SCRIPT_DIR = Path(__file__).parent / "Infant-Crying-Detection"


def detect_cry(audio_path: Path, out_dir: Path) -> dict:
    """Detect cry segments in audio_path and write predictions.csv inside out_dir."""
    out_dir = Path(out_dir).resolve()
    audio_path = Path(audio_path).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    image = config.get("CRY_DETECTION_IMAGE")
    if not image:
        raise RuntimeError("Set CRY_DETECTION_IMAGE in config.txt to the crying-detection .sif container image path.")
    model = config.get("CRY_DETECTION_MODEL")
    binds = [str(SCRIPT_DIR), str(Path(audio_path).parent), str(out_dir)] + ([str(Path(model).parent)] if model else [])
    pre_csv = out_dir / "preprocessed.csv"
    pred_csv = out_dir / "predictions.csv"
    for script, args in (
        ("preprocessing.py", [str(audio_path), str(pre_csv)]),
        ("predict.py", [str(audio_path), str(pre_csv), str(pred_csv)]),
    ):
        cmd = ["apptainer", "exec", "--nv", *sum((["--bind", p] for p in binds), []), image, "python", str(SCRIPT_DIR / script), *args]
        env = dict(os.environ, **({"DEEP_SPECTRUM_H5": model} if model else {}))
        result = subprocess.run(cmd, env=env)
        if result.returncode != 0:
            raise RuntimeError(f"{script} exited with code {result.returncode}")
    return {"audio": str(audio_path), "predictions": str(pred_csv)}
