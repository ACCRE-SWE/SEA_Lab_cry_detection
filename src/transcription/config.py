"""App configuration from config.txt (one KEY=value per line, # comments).

Precedence: environment variable > config.txt > default.
Override the file location with TRANSCRIBE_CONFIG (used by tests).
"""

import os
from pathlib import Path

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config.txt"


def load() -> dict:
    path = Path(os.environ.get("TRANSCRIBE_CONFIG", DEFAULT_CONFIG_PATH))
    cfg = {}
    if path.is_file():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip()
    return cfg


def get(key: str, default: str = "") -> str:
    return os.environ.get(key) or load().get(key, default)
