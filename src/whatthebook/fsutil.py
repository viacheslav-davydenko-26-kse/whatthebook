"""Crash-safe file writes: a run killed mid-write never leaves a half-written file behind.

Every file another stage (or the owner) reads back is written to a temporary file next to the target
and moved into place with os.replace, which is atomic on one filesystem. A kill leaves either the old
file or the new one, plus at worst a stray `*.tmp-<pid>` file that the next write ignores."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def atomic_path(path: Path) -> Iterator[Path]:
    """Yield a temporary path with the same suffix; on success it replaces `path`, on error it is removed."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.stem}.tmp-{os.getpid()}{path.suffix}")
    try:
        yield tmp
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def write_text(path: Path, text: str) -> None:
    with atomic_path(path) as tmp:
        tmp.write_text(text)
