"""Online publish of a confirmed report (M9): the screenshots and `table-online.xlsx` on Google Drive.

    wtb publish BATCH

1. The newest report folder of the batch must have gate 'report' confirmed for the current content and pass
   `check_report`.
2. Its screenshots go to the Drive screenshots subfolder through stage 7 (`stages/upload.py`): keyed by
   sha256, so bytes already on Drive are not uploaded again; the owner's cached consent for uploading and
   for link sharing applies.
3. `table-online.xlsx` is written into the report folder: a copy of `table.xlsx` in which every price link
   opens the Drive file holding exactly that screenshot's bytes, and the `meta` row `посилання` says so.
   Nothing else changes, and `diff_tables` proves it.
4. Checks before anything leaves the machine: every online link equals the cached Drive file of its
   screenshot, that file is shared and is in the Drive listing with the same sha256.
5. The workbook goes next to the screenshots (the CLI asks every time it uploads); the Drive listing's
   sha256 must equal the local file's. The workbook's own sharing is not changed.

The report folder's manifest records `table-online.xlsx` (key `online`) and the zip is rebuilt so it holds
the same files as the folder."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..fsutil import atomic_path, write_text
from . import export as ex
from . import upload as up
from .report import ONLINE_NAME, sha256

STAGE, VERSION = "publish", 1


def drive_name(report_name: str) -> str:
    """The workbook's name on Drive: unique per report, since one screenshots folder serves every batch."""
    return f"{report_name}_{ONLINE_NAME}"


def manifest(folder: Path) -> dict:
    return json.loads((folder / "manifest.json").read_text())


def screenshot_files(folder: Path, man: dict) -> list[Path]:
    return [folder / f["file"] for f in man["files"] if f["kind"] == "screenshot"]


def drive_files(store, folder: Path, man: dict) -> tuple[dict[str, up.DriveFile], list[str]]:
    """Report screenshot path -> its shared Drive file (by the manifest's sha256), and the problems."""
    out, problems = {}, []
    for f in man["files"]:
        if f["kind"] != "screenshot":
            continue
        d = store.get(f["sha256"], up.STAGE, up.VERSION, up.DriveFile)
        if d is None:
            problems.append(f"{f['file']}: not on Drive")
        elif not d.shared:
            problems.append(f"{f['file']}: on Drive ({d.name}) but not shared by link")
        else:
            out[f["file"]] = d
    return out, problems


def write_online(folder: Path, links: dict[str, up.DriveFile], drive_folder: str) -> Path:
    """`table-online.xlsx` = `table.xlsx` with each price link replaced by its Drive link."""
    from openpyxl import load_workbook
    wb = load_workbook(folder / "table.xlsx")
    for ws in wb.worksheets:
        if ws.title == "meta":
            for row in ws.iter_rows():
                if row[0].value == "посилання":
                    row[1].value = ex.DRIVE_NOTE.format(folder=drive_folder)
            continue
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if c.hyperlink is None:
                    continue
                d = links.get(c.hyperlink.target)
                if d is None:
                    raise ValueError(f"{ws.title}!{c.coordinate}: {c.hyperlink.target!r} has no Drive file")
                c.hyperlink = d.web_view_link
    out = folder / ONLINE_NAME
    with atomic_path(out) as tmp:
        wb.save(tmp)
    return out


def _cells(ws):
    return {c.coordinate: c for row in ws.iter_rows() for c in row}


def diff_tables(local: Path, online: Path) -> list[str]:
    """Every difference between the two workbooks other than a hyperlink target and the `meta` row
    `посилання` (the sentence that says where the links go): sheets, cell values, number formats, fonts,
    which cells have links, column widths."""
    from openpyxl import load_workbook
    a, b = load_workbook(local), load_workbook(online)
    if a.sheetnames != b.sheetnames:
        return [f"sheets {a.sheetnames} != {b.sheetnames}"]
    out = []
    for name in a.sheetnames:
        wa, wb_ = a[name], b[name]
        ca, cb = _cells(wa), _cells(wb_)
        for k in sorted(set(ca) | set(cb)):
            x, y = ca.get(k), cb.get(k)
            if x is None or y is None:
                if (x or y).value is not None:
                    out.append(f"{name}!{k}: only in one workbook")
                continue
            if name == "meta" and k.startswith("B") and wa[f"A{x.row}"].value == "посилання":
                continue
            fx = (x.value, x.number_format, x.font.color.rgb if x.font.color else None, x.font.underline,
                  x.font.bold, x.hyperlink is not None)
            fy = (y.value, y.number_format, y.font.color.rgb if y.font.color else None, y.font.underline,
                  y.font.bold, y.hyperlink is not None)
            if fx != fy:
                out.append(f"{name}!{k}: {fx} != {fy}")
        wid = lambda ws: {k: round(v.width, 2) for k, v in ws.column_dimensions.items() if v.width}
        if wid(wa) != wid(wb_):
            out.append(f"{name}: column widths differ")
        if wa.freeze_panes != wb_.freeze_panes:
            out.append(f"{name}: frozen panes differ")
    return out


def check_online(folder: Path, man: dict, store) -> tuple[list[str], int]:
    """(problems, price links checked): every price cell of `table-online.xlsx` links to the shared Drive
    file with the sha256 of its manifest screenshot; every other link is a Drive link too; the workbook
    differs from `table.xlsx` only in link targets."""
    from openpyxl import load_workbook
    path = folder / ONLINE_NAME
    if not path.is_file():
        return [f"{ONLINE_NAME} missing"], 0
    shots = {(f["book_id"], f["col"]): f for f in man["files"] if f["kind"] == "screenshot"}
    problems, seen = [], 0
    wb = load_workbook(path)
    for ws in wb.worksheets:
        if ws.title == "meta":
            continue
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if c.hyperlink is not None and not ex.DRIVE_LINK.match(c.hyperlink.target or ""):
                    problems.append(f"{ws.title}!{c.coordinate}: not a Drive link ({(c.hyperlink.target or '')[:60]})")
            if ws.title not in ex.SHEETS[:4]:
                continue
            bid = row[9].value
            for k, c in enumerate(row[4:7], 1):
                if c.value is None:
                    continue
                seen += 1
                f = shots.get((bid, k))
                if f is None:
                    problems.append(f"{ws.title}!{c.coordinate} ({bid}): no screenshot in the manifest")
                    continue
                d = store.get(f["sha256"], up.STAGE, up.VERSION, up.DriveFile)
                target = c.hyperlink.target if c.hyperlink else ""
                if d is None or not d.shared:
                    problems.append(f"{ws.title}!{c.coordinate} ({bid}): {f['file']} is not on Drive and shared")
                elif target != d.web_view_link:
                    problems.append(f"{ws.title}!{c.coordinate} ({bid}): link {target!r} != {d.web_view_link!r} "
                                    f"(the Drive file of {f['file']})")
    if seen != len(shots):
        problems.append(f"{seen} price links, {len(shots)} screenshots in the manifest")
    problems += [f"{ONLINE_NAME} vs table.xlsx: {d}" for d in diff_tables(folder / "table.xlsx", path)]
    return problems, seen


def check_listing(drive: up.Rclone, drive_folder: str, files: list[up.DriveFile]) -> list[str]:
    """Each Drive file is in the folder listing under its ID with the cached sha256."""
    listing = {e["ID"]: e for e in drive.lsjson(drive_folder)}
    problems = []
    for d in files:
        e = listing.get(d.file_id)
        if e is None:
            problems.append(f"{d.name}: Drive file {d.file_id} not in {drive_folder!r}")
        elif up._hash(e) != d.screenshot_sha256:
            problems.append(f"{d.name}: Drive sha256 {up._hash(e)[:12] or '-'} != cached {d.screenshot_sha256[:12]}")
    return problems


def record_local(folder: Path, man: dict) -> dict:
    """List `table-online.xlsx` in the manifest (key `online`), so `check_report` accepts it."""
    man["online"] = {"file": ONLINE_NAME, "sha256": sha256(folder / ONLINE_NAME),
                     "written_at": datetime.now(timezone.utc).isoformat()}
    write_text(folder / "manifest.json", json.dumps(man, ensure_ascii=False, indent=1))
    return man


@dataclass
class Placed:
    name: str
    file_id: str
    sha256: str
    uploaded: bool  # False: the same bytes were already on Drive under that name


def remote_workbook(drive: up.Rclone, drive_folder: str, path: Path, name: str) -> tuple[str, dict | None]:
    """(the name to upload under, the Drive entry if exactly these bytes are already there). A different file
    with the same name is never overwritten: the new one gets `-<sha8>`."""
    h = sha256(path)
    listing = {e["Name"]: e for e in drive.lsjson(drive_folder)}
    stem, suffix = name.rsplit(".", 1)
    for candidate in (name, f"{stem}-{h[:8]}.{suffix}"):
        e = listing.get(candidate)
        if e is None:
            return candidate, None
        if up._hash(e) == h:
            return candidate, e
    raise up.RcloneError(f"{name} and its -{h[:8]} variant are both on Drive with other bytes")


def upload_workbook(drive: up.Rclone, drive_folder: str, path: Path, name: str) -> Placed:
    """Upload `path` as `name` and read the sha256 back from the Drive listing."""
    h = sha256(path)
    drive.copyto(path, drive_folder, name)
    e = {x["Name"]: x for x in drive.lsjson(drive_folder)}.get(name)
    if e is None:
        raise up.RcloneError(f"{name}: not in Drive after the upload")
    if up._hash(e) != h:
        raise up.RcloneError(f"{name}: Drive sha256 {up._hash(e)[:12] or '-'} != local {h[:12]}")
    return Placed(name, e["ID"], h, True)


def record(store, batch: str, data: dict) -> dict:
    data = {**data, "published_at": datetime.now(timezone.utc).isoformat()}
    store.put_json(batch, STAGE, VERSION, data)
    return data


def last(store, batch: str) -> dict | None:
    return store.get_json(batch, STAGE, VERSION)
