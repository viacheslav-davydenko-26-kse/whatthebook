"""Stage 0: hash, read EXIF, normalise photos."""

from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

import imagehash
from PIL import Image, ImageOps

from ..config import Config
from ..fsutil import atomic_path
from ..models import Photo
from ..store import Store

STAGE, VERSION = "ingest", 1
NORM_LONG_EDGE = 2000


def _taken_at(img: Image.Image) -> datetime | None:
    exif = img.getexif()
    raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)  # DateTimeOriginal / DateTime
    try:
        return datetime.strptime(raw, "%Y:%m:%d %H:%M:%S") if raw else None
    except ValueError:
        return None


def ingest_photo(path: Path, cfg: Config, store: Store) -> Photo:
    data = path.read_bytes()
    pid = hashlib.sha256(data).hexdigest()[:12]
    cached = store.get(pid, STAGE, VERSION, Photo)
    if cached and Path(cached.norm_path).exists():
        if cached.path != str(path) and not Path(cached.path).is_file():  # the photo was moved: follow it
            cached = cached.model_copy(update={"path": str(path)})
            store.put(pid, STAGE, VERSION, cached)
        return cached
    img = Image.open(path)
    taken = _taken_at(img)
    upright = ImageOps.exif_transpose(img).convert("RGB")
    norm_dir = cfg.work_dir / "norm"
    norm_dir.mkdir(parents=True, exist_ok=True)
    norm = upright.copy()
    norm.thumbnail((NORM_LONG_EDGE, NORM_LONG_EDGE))
    norm_path = norm_dir / f"{pid}.jpg"
    with atomic_path(norm_path) as tmp:
        norm.save(tmp, quality=90)
    photo = Photo(id=pid, path=str(path), name=path.name, taken_at=taken,
                  width=upright.width, height=upright.height,
                  phash=str(imagehash.phash(norm)), norm_path=str(norm_path))
    store.put(pid, STAGE, VERSION, photo)
    return photo


def ingest(paths: list[Path], cfg: Config, store: Store) -> list[Photo]:
    return [ingest_photo(p, cfg, store) for p in sorted(paths)]


def near_duplicates(photos: list[Photo], max_distance: int = 6) -> list[tuple[str, str, int]]:
    hashes = [(p.id, imagehash.hex_to_hash(p.phash)) for p in photos]
    out = []
    for i, (a, ha) in enumerate(hashes):
        for b, hb in hashes[i + 1:]:
            d = ha - hb
            if d <= max_distance:
                out.append((a, b, d))
    return out
