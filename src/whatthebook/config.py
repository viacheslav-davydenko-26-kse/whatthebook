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
    def batches_dir(self) -> Path:
        """`[paths] batches_dir`: one folder per batch, `batches/<batch>/` (layout.py), or $WTB_BATCHES_DIR."""
        return self.root / (os.environ.get("WTB_BATCHES_DIR") or self.raw["paths"].get("batches_dir", "batches"))

    @property
    def legacy_inbox_dir(self) -> Path:
        """Before 2026-12-08 photos were in `inbox/<batch>/` (read only by `wtb batch migrate`)."""
        return self.root / "inbox"

    @property
    def legacy_reports_dir(self) -> Path:
        """Before 2026-12-08 reports were in `reports/` (read only by `wtb batch migrate`)."""
        return self.root / "reports"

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
