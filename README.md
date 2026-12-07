# Transcription pipeline


## Configuration

Config lives in `config.txt` at the repo root (`KEY=value` per line, `#` comments). It is git-ignored; copy `config.template` to `config.txt` to start. Every key can also be set as an environment variable, which takes precedence. Override the file location with the `TRANSCRIBE_CONFIG` env var.

### Required

| Key | Meaning |
|---|---|
| `TRANSCRIBE_INPUT_DIR` | Root directory of subjects (each subdir = one subject). Used by `inbox` / `unprocessed` commands. |
| `WHISPERX_VENV` | Path to the virtualenv with whisperx + torch. The step runs with its `bin/python`. |
| `CRY_DETECTION_IMAGE` | Path to the `.sif` image with librosa/tensorflow/sklearn/pyAudioAnalysis. |
| `HF_TOKEN` | HuggingFace token for the pyannote diarization model. |

### Optional (defaults)

| Key | Default | Meaning |
|---|---|---|
| `CRY_DETECTION_MODEL` | `deep_spectrum.h5` inside `Infant-Crying-Detection/` | Path to the AlexNet weights; the file's directory is bound into the container. |
| `SLURM_PARTITION` | _(empty: flag omitted from sbatch)_ | SLURM partition. |
| `SLURM_ACCOUNT` | _(empty: flag omitted from sbatch)_ | SLURM account. |
| `SLURM_GRES` | _(empty: flag omitted from sbatch)_ | SLURM GRES resources, e.g. `gpu:a100:1`. |
| `SLURM_TIME` | `8:00:00` | SLURM time limit per job. |
| `SLURM_CPUS` | `4` | `--cpus-per-task` per job. |
| `SLURM_MEM` | _(empty: flag omitted from sbatch)_ | `--mem` per job, e.g. `50G`. |
| `SLURM_LOGS` | `slurm_logs` | Directory for `transcribe_<slurm_id>.out/.err`. |
| `TRANSCRIBE_DB` | `transcription.db` at repo root | SQLite job database path. |

## Output layout

```
$TRANSCRIBE_OUT/<subject_id>/   # e.g. outputs/1011/
├── transcription/          # WhisperX, per clip: .json .txt .srt .vtt .tsv
└── cry_detection/<clip>/   # preprocessed.csv + predictions.csv
```

## Progress

```
uv run python -m transcription.main subjects     # all subject ids + submitted state
uv run python -m transcription.main submit 1011,1012      # submit subjects to SLURM
uv run python -m transcription.main submit -f ids.txt     # ids file: one per line or comma separated, # comments
uv run python -m transcription.main submit --force 1011   # resubmit an already-submitted subject
uv run python -m transcription.main status       # jobs + per-clip progress
uv run python -m transcription.main unprocessed  # subjects not yet done
uv run python -m transcription.main reconcile    # sync DB with sacct
tail -f slurm_logs/transcribe_*.out              # live worker output
```

## Copying subjects from the Samba share

`sync/sync_subjects.py` copies subject folders (integer names) from a Samba share to `SSH_DIR/<collection>/<subject>/` on an SSH server. Run it on your own computer (macOS or Windows, Python 3.10+), not on the cluster.

1. Copy `sync/config.template` to `sync/config.txt` and set `SMB_ADDRESS` (the Samba folder that directly contains the subject folders), the SSH address and the destination directory.
2. Windows only: install [MSYS2](https://www.msys2.org), run `pacman -S rsync openssh` in its shell, and add `C:\msys64\usr\bin` to `PATH`. SSH keys are read from the MSYS2 home (`C:\msys64\home\<you>\.ssh`).
3. Run `python3 sync/sync_subjects.py` (Windows: `python sync\sync_subjects.py`). It asks for the Samba username and password, the collection name (blank uses the name of the source folder), and `all` or a range such as `1001-1050`.

Everything inside each chosen subject folder is copied. Nothing is deleted on either side, and running it again skips files already copied.
