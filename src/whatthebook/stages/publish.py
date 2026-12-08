"""Online publish of a confirmed report: one Drive folder per batch, in the root of the rclone remote (the
folder shared with the owner, `root_folder_id`).

    wtb publish BATCH

    <remote root>/
      <report name>/                 config [publish] folder: "{report}" (default) = <batch>_<YYYY-MM-DD>, or "{batch}"
        screenshots/B###_<file>.jpg  the report's screenshots, same layout as the report folder, shared by link
        exception_photos/B###_P###.jpg  the photos of the books with no screenshot (report folder's exception_photos/)
        table-online.xlsx            table.xlsx with each price link opening its screenshot in this folder, and
                                     column K of a book with no screenshot opening its photo in exception_photos/

Steps (the CLI asks before it uploads or shares anything, every run):
1. The newest report folder must have gate 'report' confirmed for the current content and pass `check_report`.
2. The batch folder is created (or found: exactly one of that name), and every screenshot of the report goes
   to `screenshots/<name>` in it, every exception photo to `exception_photos/<name>`. A file already there with the same sha256 is adopted; one with the
   same path but other bytes is never overwritten: the new one is uploaded as `<stem>-<sha8>.jpg`. After the
   copy, Drive's sha256 must equal the local file's. Then the batch folder is shared "anyone with the link
   can view" in one call and everything in it inherits that (config [publish] share = "folder", the default;
   owner 2026-11-27). `share = "files"` shares each screenshot instead (one slow call per file) and leaves the
   folder and the workbook as they are. The shared root folder is never touched.
3. `table-online.xlsx` is written into the report folder: `table.xlsx` with every price link replaced by the
   link of its screenshot in the batch folder, and the `meta` row `посилання` saying so. Nothing else
   differs (`diff_tables`).
4. Checks before the workbook leaves the machine: every price link is the batch-folder file of its manifest
   screenshot, shared, and in the Drive listing with that sha256.
5. The workbook goes into the batch folder (same never-overwrite rule) and its sha256 is read back.

What is on Drive is cached per batch (stage `publish-drive`), but the Drive listing is the truth: every run
lists the folder again, so a killed run resumes without duplicates. This layout is independent of stage 7
(`wtb upload`, the M5 screenshots folder that `output/catalogue.xlsx` links to)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..fsutil import atomic_path, write_text
from . import export as ex
from . import upload as up
from .report import EXC_DIR, ONLINE_NAME, photo_links, sha256

STAGE, VERSION = "publish", 1  # the publish record of a batch (what was published, when)
DRIVE_STAGE = "publish-drive"  # the batch folder and every file placed in it
SHOTS_DIR = "screenshots"


@dataclass
class Remote:
    """A file in the batch folder: `path` is relative to the batch folder."""
    path: str
    id: str
    sha256: str
    shared: bool = False

    @property
    def url(self) -> str:
        return f"https://drive.google.com/file/d/{self.id}/view"


def folder_name(batch: str, template: str = "{report}", report: str = "") -> str:
    """The batch's Drive folder: `{batch}` = the batch name, `{report}` = the report folder name
    (`<batch>_<YYYY-MM-DD>`), `{date}` = the report's date."""
    report = report or batch
    name = template.format(batch=batch, report=report, date=report[len(batch) + 1:] if report != batch else "")
    if not name or "/" in name or name.startswith("."):
        raise ValueError(f"bad Drive folder name {name!r} (config [publish] folder)")
    return name


def manifest(folder: Path) -> dict:
    return json.loads((folder / "manifest.json").read_text())


def screenshot_entries(man: dict) -> list[dict]:
    return [f for f in man["files"] if f["kind"] == "screenshot"]


UPLOADED_KINDS = {"screenshot": SHOTS_DIR, "exception_photo": EXC_DIR}  # manifest kind -> subfolder on Drive


def uploaded_entries(man: dict) -> list[dict]:
    """The report files that go to Drive: the screenshots and the exception photos."""
    return [f for f in man["files"] if f["kind"] in UPLOADED_KINDS]


# --- cache ----------------------------------------------------------------------------------------------

def drive_state(store, batch: str) -> dict:
    return store.get_json(batch, DRIVE_STAGE, VERSION) or {}


def save_drive_state(store, batch: str, base: str, folder_id: str, placed: dict[str, Remote],
                     folder_shared: bool = False) -> None:
    store.put_json(batch, DRIVE_STAGE, VERSION, {"folder": base, "folder_id": folder_id,
                                                 "folder_shared": folder_shared,
                                                 "files": {k: asdict(v) for k, v in placed.items()}})


# --- the batch folder -----------------------------------------------------------------------------------

def find_folder(drive: up.Rclone, base: str) -> str | None:
    ids = [d["ID"] for d in drive.lsjson(dirs_only=True) if d["Name"] == base]
    if len(ids) > 1:
        raise up.RcloneError(f"{len(ids)} Drive folders named {base!r} in the root: rename or remove the extra ones")
    return ids[0] if ids else None


def ensure_folder(drive: up.Rclone, base: str) -> str:
    fid = find_folder(drive, base)
    if fid is None:
        drive.mkdir(base, SHOTS_DIR)
        fid = find_folder(drive, base)
        if fid is None:
            raise up.RcloneError(f"Drive folder {base!r} not found after creating it")
    return fid


def listing(drive: up.Rclone, base: str, subs=tuple(UPLOADED_KINDS.values())) -> dict[str, dict]:
    """Files under `<base>/<sub>/` for each subfolder, keyed by their path relative to `<base>`."""
    out = {}
    for sub in (subs,) if isinstance(subs, str) else subs:
        try:
            rows = drive.lsjson(base, sub, recursive=True)
        except up.RcloneError:  # the subfolder does not exist yet
            continue
        out.update({f"{sub}/{e['Path']}": e for e in rows})
    return out


def _variant(rel: str, h: str) -> str:
    p = Path(rel)
    return (p.parent / f"{p.stem}-{h[:8]}{p.suffix}").as_posix()


def plan_screens(man: dict, remote: dict[str, dict], known: dict[str, dict]) -> tuple[dict[str, Remote], list[str], list[tuple[str, str]]]:
    """(report file -> already placed Remote, report files to copy under their own path, (report file,
    remote path) to upload under a `-<sha8>` name because another file holds that path)."""
    placed, todo, renamed = {}, [], []
    shared_ids = {v["id"] for v in known.values() if v.get("shared")}
    for f in uploaded_entries(man):
        rel, h = f["file"], f["sha256"]
        for target in (rel, _variant(rel, h)):
            e = remote.get(target)
            if e is None:
                (todo.append(rel) if target == rel else renamed.append((rel, target)))
                break
            if up._hash(e) == h:
                placed[rel] = Remote(target, e["ID"], h, e["ID"] in shared_ids)
                break
        else:
            raise up.RcloneError(f"{rel} and its -{h[:8]} variant are both on Drive with other bytes")
    return placed, todo, renamed


def upload_screens(drive: up.Rclone, base: str, folder: Path, man: dict, todo: list[str],
                   renamed: list[tuple[str, str]], log=print) -> tuple[dict[str, Remote], list[str]]:
    """Copy the files, list again, keep only files whose Drive sha256 equals the manifest's."""
    for sub in dict.fromkeys(UPLOADED_KINDS.values()):
        names = [r.split("/", 1)[1] for r in todo if r.split("/", 1)[0] == sub]
        if names:
            log(f"uploading {len(names)} {'screenshots' if sub == SHOTS_DIR else 'exception photos'} -> "
                f"{drive.path(base, sub)}")
            drive.copy_files(folder / sub, names, base, sub, log=log)
    for rel, target in renamed:
        log(f"uploading {rel} as {target} (a different file holds that path on Drive)")
        drive.copyto(folder / rel, base, target)
    sha = {f["file"]: f["sha256"] for f in uploaded_entries(man)}
    remote = listing(drive, base)
    placed, problems = {}, []
    for rel, target in [(r, r) for r in todo] + renamed:
        e = remote.get(target)
        if e is None:
            problems.append(f"{target}: not on Drive after the upload")
        elif up._hash(e) != sha[rel]:
            problems.append(f"{target}: Drive sha256 {up._hash(e)[:12] or '-'} != local {sha[rel][:12]}")
        else:
            placed[rel] = Remote(target, e["ID"], sha[rel])
    return placed, problems


SHARE_MODES = ("folder", "files")


def share_folder(drive: up.Rclone, base: str, placed: dict[str, Remote]) -> list[str]:
    """One call: "anyone with the link can view" on the batch folder; every file in it inherits it
    (owner, 2026-11-27: `table-online.xlsx` included). The shared root folder is untouched."""
    try:
        drive.link(base)
    except up.RcloneError as e:
        return [f"{base}: sharing the folder failed: {e} (a Drive policy may forbid it; config [publish] "
                f"share = \"files\" shares each screenshot instead)"]
    for r in placed.values():
        r.shared = True
    return []


def share(drive: up.Rclone, base: str, placed: dict[str, Remote], on_shared=None) -> list[str]:
    """"Anyone with the link can view" on every placed screenshot not shared yet; the folders are untouched."""
    problems = []
    for r in placed.values():
        if r.shared:
            continue
        try:
            drive.link(base, r.path)
        except up.RcloneError as e:
            problems.append(f"{r.path}: sharing failed: {e}")
            continue
        r.shared = True
        if on_shared:
            on_shared(r)
    return problems


# --- table-online.xlsx ----------------------------------------------------------------------------------

def online_note(drive_folder: str) -> str:
    return ex.DRIVE_NOTE.format(folder=f"{drive_folder}/{SHOTS_DIR}")


def write_online(folder: Path, urls: dict[str, str], note: str) -> Path:
    """`table-online.xlsx` = `table.xlsx` with each link (a report path: a price's screenshot, column K's
    exception photo) replaced by `urls[path]`."""
    from openpyxl import load_workbook
    wb = load_workbook(folder / "table.xlsx")
    for ws in wb.worksheets:
        if ws.title == "meta":
            for row in ws.iter_rows():
                if row[0].value == "посилання":
                    row[1].value = note
            continue
        for row in ws.iter_rows(min_row=2):
            for c in row:
                if c.hyperlink is None:
                    continue
                url = urls.get(c.hyperlink.target)
                if url is None:
                    raise ValueError(f"{ws.title}!{c.coordinate}: {c.hyperlink.target!r} has no Drive file")
                c.hyperlink = url
    out = folder / ONLINE_NAME
    with atomic_path(out) as tmp:
        wb.save(tmp)
    return out


def _cells(ws):
    return {c.coordinate: c for row in ws.iter_rows() for c in row}


def diff_tables(local: Path, online: Path) -> list[str]:
    """Every difference between the two workbooks other than a hyperlink target and the `meta` row
    `посилання` (the sentence that says where the links go): sheets, cell values, number formats, fonts,
    which cells have links, column widths, frozen panes."""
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
            fx, fy = [(c.value, c.number_format, c.font.color.rgb if c.font.color else None, c.font.underline,
                       c.font.bold, c.hyperlink is not None) for c in (x, y)]
            if fx != fy:
                out.append(f"{name}!{k}: {fx} != {fy}")
        wid = lambda ws: {k: round(v.width, 2) for k, v in ws.column_dimensions.items() if v.width}
        if wid(wa) != wid(wb_):
            out.append(f"{name}: column widths differ")
        if wa.freeze_panes != wb_.freeze_panes:
            out.append(f"{name}: frozen panes differ")
    return out


def check_online(folder: Path, man: dict, placed: dict[str, Remote]) -> tuple[list[str], int]:
    """(problems, price links checked): every price cell of `table-online.xlsx` links to the shared
    batch-folder file holding its manifest screenshot's sha256; column K of a book with no screenshot links to
    the shared file of its first exception photo; every other link is a Drive link too; the workbook differs
    from `table.xlsx` only in link targets."""
    from openpyxl import load_workbook
    path = folder / ONLINE_NAME
    if not path.is_file():
        return [f"{ONLINE_NAME} missing"], 0
    shots = {(f["book_id"], f["col"]): f for f in screenshot_entries(man)}
    exc = photo_links(man["files"])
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
            if bid in exc:
                r = placed.get(exc[bid])
                kc = row[10] if len(row) > 10 else None
                target = kc.hyperlink.target if kc is not None and kc.hyperlink else ""
                if r is None or not r.shared:
                    problems.append(f"{ws.title}!K{row[0].row} ({bid}): {exc[bid]} is not on Drive and shared")
                elif target != r.url:
                    problems.append(f"{ws.title}!K{row[0].row} ({bid}): photo link {target!r} != {r.url!r} "
                                    f"(the Drive file of {exc[bid]})")
            for k, c in enumerate(row[4:7], 1):
                if c.value is None:
                    continue
                seen += 1
                f = shots.get((bid, k))
                if f is None:
                    problems.append(f"{ws.title}!{c.coordinate} ({bid}): no screenshot in the manifest")
                    continue
                r = placed.get(f["file"])
                target = c.hyperlink.target if c.hyperlink else ""
                if r is None or not r.shared or r.sha256 != f["sha256"]:
                    problems.append(f"{ws.title}!{c.coordinate} ({bid}): {f['file']} is not on Drive and shared")
                elif target != r.url:
                    problems.append(f"{ws.title}!{c.coordinate} ({bid}): link {target!r} != {r.url!r} "
                                    f"(the Drive file of {f['file']})")
    if seen != len(shots):
        problems.append(f"{seen} price links, {len(shots)} screenshots in the manifest")
    problems += [f"{ONLINE_NAME} vs table.xlsx: {d}" for d in diff_tables(folder / "table.xlsx", path)]
    return problems, seen


def check_listing(drive: up.Rclone, base: str, placed: dict[str, Remote]) -> list[str]:
    """Each placed file is in the batch folder's listing at its path, with its ID and sha256."""
    remote = listing(drive, base)
    problems = []
    for r in placed.values():
        e = remote.get(r.path)
        if e is None or e["ID"] != r.id:
            problems.append(f"{r.path}: Drive file {r.id} not in {base!r}")
        elif up._hash(e) != r.sha256:
            problems.append(f"{r.path}: Drive sha256 {up._hash(e)[:12] or '-'} != {r.sha256[:12]}")
    return problems


def record_local(folder: Path, man: dict) -> dict:
    """List `table-online.xlsx` in the manifest (key `online`), so `check_report` accepts it."""
    man["online"] = {"file": ONLINE_NAME, "sha256": sha256(folder / ONLINE_NAME),
                     "written_at": datetime.now(timezone.utc).isoformat()}
    write_text(folder / "manifest.json", json.dumps(man, ensure_ascii=False, indent=1))
    return man


# --- the workbook on Drive ------------------------------------------------------------------------------

def remote_workbook(drive: up.Rclone, base: str, path: Path, name: str = ONLINE_NAME) -> tuple[str, dict | None]:
    """(the name to upload under, the Drive entry if exactly these bytes are already there). A different file
    with the same name is never overwritten: the new one gets `-<sha8>`."""
    h = sha256(path)
    files = {e["Name"]: e for e in drive.lsjson(base)}
    for candidate in (name, _variant(name, h)):
        e = files.get(candidate)
        if e is None:
            return candidate, None
        if up._hash(e) == h:
            return candidate, e
    raise up.RcloneError(f"{name} and its -{h[:8]} variant are both on Drive with other bytes")


def upload_workbook(drive: up.Rclone, base: str, path: Path, name: str) -> Remote:
    """Upload `path` as `<base>/<name>` and read the sha256 back from the Drive listing."""
    h = sha256(path)
    drive.copyto(path, base, name)
    e = {x["Name"]: x for x in drive.lsjson(base)}.get(name)
    if e is None:
        raise up.RcloneError(f"{name}: not in Drive after the upload")
    if up._hash(e) != h:
        raise up.RcloneError(f"{name}: Drive sha256 {up._hash(e)[:12] or '-'} != local {h[:12]}")
    return Remote(name, e["ID"], h)


# --- the publish record ---------------------------------------------------------------------------------

def record(store, batch: str, data: dict) -> dict:
    data = {**data, "published_at": datetime.now(timezone.utc).isoformat()}
    store.put_json(batch, STAGE, VERSION, data)
    return data


def last(store, batch: str) -> dict | None:
    return store.get_json(batch, STAGE, VERSION)
