"""Configuration: config.toml (committed) + .env (secrets, git-ignored)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass
class Config:
    raw: dict = field(default_factory=dict)
    root: Path = ROOT

    @property
    def work_dir(self) -> Path:
        """`[paths] work_dir`, or $WTB_WORK_DIR (a scratch cache for tests and the resume-after-kill check)."""
        return self.root / (os.environ.get("WTB_WORK_DIR") or self.raw["paths"]["work_dir"])

    @property
    def output_dir(self) -> Path:
        return self.root / self.raw["paths"]["output_dir"]

    @property
    def inbox_dir(self) -> Path:
        """`[paths] inbox_dir`: one folder of photos per batch, `inbox/<batch>/` (or $WTB_INBOX_DIR)."""
        return self.root / (os.environ.get("WTB_INBOX_DIR") or self.raw["paths"].get("inbox_dir", "inbox"))

    @property
    def reports_dir(self) -> Path:
        """`[paths] reports_dir`: the self-contained report folders (or $WTB_REPORTS_DIR)."""
        return self.root / (os.environ.get("WTB_REPORTS_DIR") or self.raw["paths"].get("reports_dir", "reports"))

    @property
    def browser_profile(self) -> Path:
        return self.root / self.raw["paths"]["browser_profile"]

    def section(self, name: str) -> dict:
        return self.raw.get(name, {})

    def pacing(self, domain: str) -> tuple[float, float]:
        p = self.raw.get("pacing", {})
        rule = p.get(domain) or p.get("default", {"min": 8, "jitter": 7})
        return float(rule["min"]), float(rule["jitter"])


def load(path: Path | None = None) -> Config:
    path = path or ROOT / "config.toml"
    _load_dotenv(ROOT / ".env")
    with path.open("rb") as f:
        return Config(raw=tomllib.load(f), root=path.parent)
