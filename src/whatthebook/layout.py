"""Where the files of a batch live: one folder per batch, `batches/<batch>/`, in the order of the flow.

    batches/<batch>/
      README.md            this map, with the batch's gates and the next command (rewritten by every batch command)
      index.html           one card per book: photo -> identification -> each site -> price, screenshot, raw pages
      photos/              the input: the batch's photos (put new photos here)
      1-identify/          review.xlsx (gate 2.1 sheet) + review_thumbs/, books.csv, books.json, exceptions.csv,
                           summary.json
      2-capture/           proof.xlsx (gate 2.2 sheet) + proof/ (its images), screens/ (the priced screenshots),
                           rejected/ (failed checks, rejected prices), unused/ (valid but not needed),
                           attempts.csv, books.csv, exceptions.csv, summary.json
      3-report/            <batch>_<YYYY-MM-DD>/ (the self-contained report) and its .zip
      logs/                one log per command (identify, lens, offers, ...), appended run after run

Every batch command reads and writes only through `BatchPaths`, so nothing of a batch lands anywhere else.
Shared across batches and never opened by a person: the cache `work/` (state.db, normalised photos, raw
pages). `output/` is left to the single-stage commands of the pre-batch flow (`wtb run`, `wtb offers` on books
in no batch, `wtb export`) and the spikes."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class BatchPaths:
    name: str
    root: Path

    @property
    def photos(self) -> Path:
        return self.root / "photos"

    @property
    def identify(self) -> Path:
        return self.root / "1-identify"

    @property
    def gate_sheet(self) -> Path:
        return self.identify / "review.xlsx"

    @property
    def capture(self) -> Path:
        return self.root / "2-capture"

    @property
    def proof_sheet(self) -> Path:
        return self.capture / "proof.xlsx"

    @property
    def screens(self) -> Path:
        return self.capture / "screens"

    @property
    def rejected(self) -> Path:
        return self.capture / "rejected"

    @property
    def unused(self) -> Path:
        return self.capture / "unused"

    @property
    def report(self) -> Path:
        return self.root / "3-report"

    @property
    def logs(self) -> Path:
        return self.root / "logs"

    @property
    def index(self) -> Path:
        return self.root / "index.html"

    @property
    def readme(self) -> Path:
        return self.root / "README.md"


def batch_paths(cfg, name: str) -> BatchPaths:
    return BatchPaths(name, cfg.batches_dir / name)


def readme(p: BatchPaths, status_lines: list[str]) -> str:
    """The batch folder's README.md: the map above plus where the batch stands."""
    st = "\n".join(f"    {s}" for s in status_lines)
    return f"""# Batch {p.name}: what is where

Status (from `uv run wtb status {p.name}`):

{st}

| Path | What | Who opens it |
|---|---|---|
| `index.html` | one card per book: photo, identification, each site's attempt, price, screenshot, raw pages | anyone, any time |
| `photos/` | the batch's photos (the input; add new photos here) | owner |
| `1-identify/review.xlsx` | **gate 2.1**: one row per book, fill `action`, then `wtb confirm identify {p.name}` | owner |
| `1-identify/books.csv`, `exceptions.csv`, `summary.json` | the identified books, the ones kept out of pricing, counts | anyone |
| `2-capture/proof.xlsx` | **gate 2.2**: one row per price, fill `Ваш висновок`, then `wtb confirm capture {p.name}` | owner |
| `2-capture/screens/` | the priced screenshots (each price is outlined) | anyone |
| `2-capture/rejected/`, `unused/` | captures that failed a check or a rejected price; valid captures not needed | for audits |
| `2-capture/attempts.csv`, `books.csv`, `exceptions.csv`, `summary.json` | every site attempt, prices per book, rejected prices, counts | anyone |
| `3-report/{p.name}_<date>/` + `.zip` | the deliverable: `index.html`, `table.xlsx`, photos, screenshots, exception_photos/ (photos of the books with no screenshot, linked from column K; relative links) | owner, recipients |
| `logs/` | one log per command, appended run after run | troubleshooting |

Rebuilt from the cache `work/state.db` by the batch commands; do not edit anything here except the two gate
sheets. A price is never changed by hand: see docs/run-guide.md.
"""
