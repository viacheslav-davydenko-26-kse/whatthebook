"""Stage 7: upload the priced screenshots to Google Drive through rclone and share each file by link.

No Google Cloud project (the owner's organisation has it turned off), so the upload goes through an rclone
remote (`rclone config`, scope `drive`, `root_folder_id` = the folder shared with the owner); see
docs/stages/upload-export.md. The stage calls rclone as a subprocess:

- the screenshots go into one subfolder of the shared folder, created once; its name and ID are cached;
- every file is keyed by its sha256 (`DriveFile`, stage "drive"): a re-run never uploads the same bytes
  twice, and a recaptured screenshot is a new file, never an overwrite of a file a workbook links to;
- after the copy, the Drive listing's sha256 must equal the local file's, or the file is not recorded;
- sharing ("anyone with the link can view") is `rclone link` per file; the shared folder itself is never
  touched.

Asking the owner first (first upload, sharing) is the CLI's job; this module never prompts."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from ..models import DriveFile

STAGE, VERSION = "drive", 1
FOLDER_ITEM, FOLDER_STAGE = "_folder", "drive-folder"
CONSENT_STAGE = "consent"  # items "drive-upload", "drive-share": when and how the owner approved


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class RcloneError(RuntimeError):
    pass


class Rclone:
    """The few rclone calls the stage needs, on one remote (e.g. "wtb")."""

    def __init__(self, remote: str, binary: str = "rclone", timeout: int = 600):
        # `timeout` bounds the small calls; a copy has none (Drive throttles rclone's shared client to a
        # few files a minute at times, and rclone retries on its own). A killed copy is safe: the next
        # run adopts every file already in Drive with the same sha256.
        self.remote, self.binary, self.timeout = remote, binary, timeout

    def path(self, *parts: str) -> str:
        return f"{self.remote}:" + "/".join(p.strip("/") for p in parts if p)

    def _run(self, *args: str, timeout: int | None = -1) -> str:
        r = subprocess.run([self.binary, *args], capture_output=True, text=True,
                           timeout=self.timeout if timeout == -1 else timeout)
        if r.returncode != 0:
            err = "\n".join(l for l in r.stderr.splitlines() if "shared Google Drive client_id" not in l)
            raise RcloneError(f"rclone {args[0]} failed ({r.returncode}): {err.strip()[:800]}")
        return r.stdout

    def lsjson(self, *parts: str, dirs_only: bool = False, recursive: bool = False) -> list[dict]:
        """Entries with Name, Path (relative to the listed folder), ID and Hashes; `recursive` lists subfolders."""
        args = ["lsjson", self.path(*parts), "--hash"]
        args += ["--dirs-only"] if dirs_only else ["--files-only"]
        args += ["-R"] if recursive else []
        return json.loads(self._run(*args) or "[]")

    def mkdir(self, *parts: str) -> None:
        self._run("mkdir", self.path(*parts))

    def copy_files(self, src_dir: Path, names: list[str], *dst: str, log=None) -> None:
        """Copy `names` from `src_dir`. With `log`, the copy reports as it goes: one line per file copied
        (`uploaded k/N name`), rclone's transfer stats every `STATS` and its errors and retries."""
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            f.write("\n".join(names) + "\n")
        args = ["copy", str(src_dir), self.path(*dst), "--files-from-raw", f.name, "--no-traverse"]
        try:
            if log is None:
                self._run(*args, timeout=None)
            else:
                self._stream(args + ["-v", "--stats", STATS, "--stats-one-line"], len(names), log)
        finally:
            Path(f.name).unlink(missing_ok=True)

    def _stream(self, args: list[str], total: int, log) -> None:
        """Run rclone, turning its -v log (stderr) into progress lines as they come."""
        p = subprocess.Popen([self.binary, *args], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        tail, done = [], 0
        try:
            for line in p.stderr:
                line = line.rstrip()
                if not line or "shared Google Drive client_id" in line:
                    continue
                tail = (tail + [line])[-20:]
                kind, msg = progress_line(line)
                if kind == "copied":
                    done += 1
                    log(f"  uploaded {done}/{total}: {msg}")
                elif kind in ("stats", "problem"):
                    log(f"  rclone: {msg}")
            p.wait()
        finally:
            if p.poll() is None:  # interrupted (Ctrl+C): stop rclone too; the next run adopts what is on Drive
                p.kill()
                p.wait()
        if p.returncode != 0:
            raise RcloneError(f"rclone {args[0]} failed ({p.returncode}): " + "\n".join(tail)[-800:])

    def copyto(self, src: Path, *dst: str) -> None:
        self._run("copyto", str(src), self.path(*dst), timeout=None)

    def link(self, *parts: str) -> str:
        """Creates the "anyone with the link can view" permission and returns rclone's link."""
        return self._run("link", self.path(*parts)).strip()

    def dir_permissions(self, name: str) -> list[dict] | None:
        """The Drive permissions of the folder `name` in the remote root, or None when rclone cannot read them."""
        try:
            out = self._run("lsjson", self.path(), "--dirs-only", "-M", "--drive-metadata-permissions", "read")
        except RcloneError:
            return None
        rows = [r for r in json.loads(out or "[]") if r.get("Name") == name]
        if len(rows) != 1:
            return None
        perms = (rows[0].get("Metadata") or {}).get("permissions")
        return json.loads(perms) if isinstance(perms, str) else perms

    def permissions(self, *parts: str) -> list[dict] | None:
        """The file's Drive permissions (rclone metadata), or None when rclone cannot read them."""
        try:
            out = self._run("lsjson", self.path(*parts), "--files-only", "-M", "--drive-metadata-permissions", "read")
        except RcloneError:
            return None
        rows = json.loads(out or "[]")
        if not rows:
            return None
        perms = (rows[0].get("Metadata") or {}).get("permissions")
        return json.loads(perms) if isinstance(perms, str) else perms


STATS = "30s"  # how often a logged copy prints rclone's transfer stats
_LOG_LINE = re.compile(r"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d (\w+)\s*: (.*)$")


def progress_line(line: str) -> tuple[str, str]:
    """Classify one line of `rclone -v` output: ("copied", file), ("stats", "x MiB / y MiB, 40%, ... ETA 1m"),
    ("problem", text) for errors, retries and notices, or ("other", text)."""
    m = _LOG_LINE.match(line)
    level, msg = (m.group(1), m.group(2).strip()) if m else ("", line.strip())
    if msg.endswith(": Copied (new)") or msg.endswith(": Copied (replaced existing)"):
        return "copied", msg.rsplit(": Copied", 1)[0]
    if level in ("ERROR", "NOTICE", "CRITICAL"):
        return "problem", f"{level} {msg}".strip()
    if "ETA" in msg and "/" in msg:
        return "stats", msg
    return "other", msg


def _hash(entry: dict) -> str:
    return {k.lower().replace("-", ""): v for k, v in (entry.get("Hashes") or {}).items()}.get("sha256", "")


@dataclass
class UploadResult:
    folder: str = ""
    folder_id: str = ""
    uploaded: list[str] = field(default_factory=list)
    adopted: list[str] = field(default_factory=list)  # already in Drive with the same bytes
    cached: int = 0
    shared: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)


def folder(store, drive: Rclone, name_template: str, create: bool) -> tuple[str, str] | None:
    """(name, id) of the screenshots subfolder: cached, or created once (`create`)."""
    cached = store.get_json(FOLDER_ITEM, FOLDER_STAGE, VERSION)
    if cached:
        return cached["name"], cached["id"]
    if not create:
        return None
    name = name_template.format(date=datetime.now().strftime("%Y-%m-%d"))
    drive.mkdir(name)
    ids = [d["ID"] for d in drive.lsjson(dirs_only=True) if d["Name"] == name]
    if len(ids) != 1:
        raise RcloneError(f"expected one Drive folder named {name!r}, found {len(ids)}")
    store.put_json(FOLDER_ITEM, FOLDER_STAGE, VERSION, {"name": name, "id": ids[0]})
    return name, ids[0]


def pending(store, files: list[Path]) -> tuple[list[tuple[Path, str]], int]:
    """(files whose bytes are not in Drive yet, with their sha256), number already uploaded."""
    todo, done = [], 0
    for p in files:
        h = sha256(p)
        if store.get(h, STAGE, VERSION, DriveFile):
            done += 1
        else:
            todo.append((p, h))
    return todo, done


def unshared(store, files: list[Path]) -> list[DriveFile]:
    out = []
    for p in files:
        d = store.get(sha256(p), STAGE, VERSION, DriveFile)
        if d and not d.shared:
            out.append(d)
    return out


def upload(store, drive: Rclone, files: list[Path], name_template: str, share: bool, log=print) -> UploadResult:
    """Upload `files` (not yet in Drive by sha256) into the screenshots subfolder; with `share`, give every
    recorded file of `files` the "anyone with the link can view" permission."""
    res = UploadResult()
    todo, res.cached = pending(store, files)
    got = folder(store, drive, name_template, create=bool(todo))
    if got is None:
        if share or todo:
            res.problems.append("no Drive folder yet: nothing uploaded")
        return res
    res.folder, res.folder_id = got
    now = datetime.now(timezone.utc)
    if todo:
        remote = {e["Name"]: e for e in drive.lsjson(res.folder)}
        batch: dict[str, list[tuple[Path, str]]] = {}  # local dir -> files copied under their own name
        renamed: list[tuple[Path, str, str]] = []
        for p, h in todo:
            e = remote.get(p.name)
            if e is not None and _hash(e) == h:
                store.put(h, STAGE, VERSION, DriveFile(screenshot_sha256=h, file_id=e["ID"], name=p.name,
                                                       remote_path=drive.path(res.folder, p.name),
                                                       local_path=str(p), uploaded_at=now))
                res.adopted.append(p.name)
            elif e is not None:  # same name, other bytes (a recapture): never overwrite a linked file
                renamed.append((p, h, f"{p.stem}-{h[:8]}{p.suffix}"))
            else:
                batch.setdefault(str(p.parent), []).append((p, h))
        for d, items in batch.items():
            log(f"uploading {len(items)} files from {d} -> {drive.path(res.folder)}")
            drive.copy_files(Path(d), [p.name for p, _ in items], res.folder)
        for p, h, name in renamed:
            log(f"uploading {p.name} as {name} (a different file with that name is already in Drive)")
            drive.copyto(p, res.folder, name)
        remote = {e["Name"]: e for e in drive.lsjson(res.folder)}
        for p, h, name in [(p, h, p.name) for items in batch.values() for p, h in items] + renamed:
            e = remote.get(name)
            if e is None:
                res.problems.append(f"{name}: not in Drive after the upload")
            elif _hash(e) != h:
                res.problems.append(f"{name}: Drive sha256 {_hash(e)[:12] or '-'} != local {h[:12]}")
            else:
                store.put(h, STAGE, VERSION, DriveFile(screenshot_sha256=h, file_id=e["ID"], name=name,
                                                       remote_path=drive.path(res.folder, name),
                                                       local_path=str(p), uploaded_at=now))
                res.uploaded.append(name)
    if share:
        for d in unshared(store, files):
            try:
                drive.link(res.folder, d.name)
            except RcloneError as e:
                res.problems.append(f"{d.name}: sharing failed: {e}")
                continue
            d.shared, d.shared_at = True, datetime.now(timezone.utc)
            store.put(d.screenshot_sha256, STAGE, VERSION, d)
            res.shared.append(d.name)
            log(f"shared {d.name} -> {d.web_view_link}")
    return res


def drive_file(store, path: Path) -> DriveFile | None:
    """The Drive file holding exactly these bytes, if uploaded."""
    return store.get(sha256(path), STAGE, VERSION, DriveFile) if path.exists() else None


def is_anyone_reader(perms: list[dict] | None) -> bool | None:
    if perms is None:
        return None
    return any(p.get("type") == "anyone" and p.get("role") in ("reader", "commenter", "writer") for p in perms)


def check_public(url: str, timeout: float = 30) -> tuple[bool, str]:
    """Open a Drive link with no Google session, as a workbook reader would: (opens, why)."""
    import httpx
    try:
        r = httpx.get(url, follow_redirects=True, timeout=timeout,
                      headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) WhatTheBook link check"})
    except httpx.HTTPError as e:
        return False, f"request failed: {e}"
    if "accounts.google.com" in r.url.host:
        return False, "asks to sign in (not shared)"
    if r.status_code != 200:
        return False, f"HTTP {r.status_code}"
    return True, f"HTTP 200 {r.url.host}"
