"""Subject: one participant identified by a directory (e.g. input/6-mo_BABIES_LENA_raw/1011)."""

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Subject:
    dir: Path
    wavs: list[Path] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.dir.name

    @classmethod
    def from_dir(cls, path) -> "Subject":
        p = Path(path)
        return cls(p, sorted(p.rglob("*.wav")))
