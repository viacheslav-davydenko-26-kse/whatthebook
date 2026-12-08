"""`wtb batch migrate`: move the files of every registered batch from the pre-2026-12-08 layout into
`batches/<batch>/` (layout.py) and point the cache at the new paths.

    inbox/<batch>/*.jpg                    -> batches/<batch>/photos/
    work/batches/<batch>/*                 -> batches/<batch>/1-identify/   (review.xlsx, review_thumbs/, ...)
    output/offers/proof-<batch>.xlsx       -> batches/<batch>/2-capture/proof.xlsx
    output/offers/proof/<shot>_*.jpg       -> batches/<batch>/2-capture/proof/
    output/offers/{screens,rejected,unused}/<shot of a book of the batch>
                                           -> batches/<batch>/2-capture/{screens,rejected,unused}/
    reports/<batch>_<date>/ and .zip       -> batches/<batch>/3-report/

Files are renamed (same filesystem, nothing copied twice), never overwritten: a target that exists is
left alone and reported. Photos outside inbox/ (an owner's own folder) are copied, not moved. Every cached
SiteAttempt path and Photo path that pointed at a moved file is rewritten; gates do not go stale (they
fingerprint file bytes, not paths). Running it again does nothing."""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from ..layout import BatchPaths, batch_paths
from ..models import Photo, SiteAttempt
from . import batch as bt
from . import ingest as ingest_stage
from .offers import STAGE_PREFIX, VERSION

SHOT_DIRS = ("screens", "rejected", "unused")


@dataclass
class Plan:
    moves: list[tuple[Path, Path]] = field(default_factory=list)    # (src, dst) renames
    copies: list[tuple[Path, Path]] = field(default_factory=list)   # photos outside inbox/
    skipped: list[str] = field(default_factory=list)               # target exists: left alone
    attempts: list[tuple[str, str, SiteAttempt]] = field(default_factory=list)  # rewritten (item, stage, a)
    photos: list[Photo] = field(default_factory=list)              # Photo.path rewritten
    folders: dict[str, Path] = field(default_factory=dict)         # batch -> new photos folder (registry)

    def add(self, src: Path, dst: Path, copy: bool = False) -> bool:
        if not src.exists() or src.resolve() == dst.resolve():
            return False
        if dst.exists():
            self.skipped.append(f"{dst} exists: {src} left where it is")
            return False
        (self.copies if copy else self.moves).append((src, dst))
        return True


def _abs(root: Path, p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else root / q


def plan(cfg, store, offers_out: Path) -> Plan:
    pl = Plan()
    root = Path.cwd()  # relative paths in the cache were written and read relative to the working directory
    offers_out = _abs(root, str(offers_out))
    attempts = list(store.iter_stage_prefix(STAGE_PREFIX, VERSION, SiteAttempt))
    for reg in bt.all_batches(store):
        name = reg["name"]
        bp = batch_paths(cfg, name)
        _photos(pl, cfg, store, reg, bp)
        legacy_gate = cfg.work_dir / "batches" / name
        if legacy_gate.is_dir():
            for f in sorted(legacy_gate.iterdir()):
                pl.add(f, bp.identify / f.name)
        pl.add(offers_out / f"proof-{name}.xlsx", bp.proof_sheet)
        books = {b.id for b in bt.load_books(store, name) or []}
        for item_id, stage, a in attempts:
            if item_id not in books:
                continue
            changed = False
            new_shot = _shot(pl, root, offers_out, bp, a.screenshot)
            if new_shot:
                a.screenshot, changed = new_shot, True
            failed = []
            for f in a.failed_screenshots:
                nf = _shot(pl, root, offers_out, bp, f)
                failed.append(nf or f)
                changed |= bool(nf)
            a.failed_screenshots = failed
            if changed:
                pl.attempts.append((item_id, stage, a))
        rep = cfg.legacy_reports_dir
        if rep.is_dir():
            for d in sorted(rep.glob(f"{name}_*")):
                if d.is_dir() or d.suffix == ".zip":
                    pl.add(d, bp.report / d.name)
    return pl


def _shot(pl: Plan, root: Path, offers_out: Path, bp: BatchPaths, path: str) -> str:
    """The new path of a screenshot under output/offers/{screens,rejected,unused}/, '' if it stays."""
    if not path:
        return ""
    p = _abs(root, path)
    if p.parent.name not in SHOT_DIRS or p.parent.parent.resolve() != offers_out.resolve():
        return ""
    dst = bp.capture / p.parent.name / p.name
    if any(d == dst for _, d in pl.moves):
        return str(dst)
    if not pl.add(p, dst):
        return str(dst) if dst.exists() and not p.exists() else ""
    for kind in ("page", "price"):  # the proof sheet's crops of this screenshot
        pl.add(offers_out / "proof" / f"{p.stem}_{kind}.jpg", bp.capture / "proof" / f"{p.stem}_{kind}.jpg")
    return str(dst)


def _photos(pl: Plan, cfg, store, reg: dict, bp: BatchPaths) -> None:
    old = Path(reg.get("folder", ""))
    if not reg.get("folder") or not old.is_dir() or old.resolve() == bp.photos.resolve():
        return
    inside_inbox = old.resolve().is_relative_to(cfg.legacy_inbox_dir.resolve())
    for f in bt.photo_files(old):
        dst = bp.photos / f.name
        pl.add(f, dst, copy=not inside_inbox)
        ph = store.get(bt.file_id(f), ingest_stage.STAGE, ingest_stage.VERSION, Photo)
        if ph is not None and Path(ph.path).resolve() == f.resolve():
            pl.photos.append(ph.model_copy(update={"path": str(dst)}))
    pl.folders[reg["name"]] = bp.photos


def apply(pl: Plan, cfg, store) -> None:
    """Moves first, then the cache: a kill between them leaves paths that point at moved files, and a
    second run finds the files at their target and rewrites the paths (see `_shot`)."""
    for src, dst in pl.copies:
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(f".{dst.name}.part")
        shutil.copy2(src, tmp)
        tmp.replace(dst)
    for src, dst in pl.moves:
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
    for item_id, stage, a in pl.attempts:
        store.put(item_id, stage, VERSION, a, status=a.status)
    for ph in pl.photos:
        store.put(ph.id, ingest_stage.STAGE, ingest_stage.VERSION, ph)
    for name, folder in pl.folders.items():
        reg = bt.registry(store, name)
        reg["folder"] = str(folder)
        store.put_json(name, bt.STAGE, bt.VERSION, reg)
    for reg in bt.all_batches(store):  # empty legacy folders go
        for d in (cfg.legacy_inbox_dir / reg["name"], cfg.work_dir / "batches" / reg["name"]):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
    for d in (cfg.legacy_inbox_dir, cfg.work_dir / "batches", cfg.legacy_reports_dir):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
