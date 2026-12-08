"""Mechanical checks for /verify (see SKILL.md). Usage:

    uv run python .claude/skills/verify/check.py M3
    uv run python .claude/skills/verify/check.py M2 --contact-sheets output/spikes/m2/run5

Exit code 0 when every mechanical check passes. Acceptance criteria and the visual audit are
judged by the agent following SKILL.md, not here.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

# Never tracked or staged (CLAUDE.md hard rules)
FORBIDDEN = [
    (r"^\.local/", ".local/ source material"),
    (r"(^|/)\.env$|(^|/)\.env\.(?!example$)", ".env secrets"),
    (r"token[^/]*\.json$|client_secret|credentials[^/]*\.json$|\.pem$|\.key$", "credentials/tokens"),
    (r"^\.browser-profile/|browser-profile", "browser profile"),
    (r"^work/", "work/ cache"),
    (r"^output/", "output/ (generated)"),
    (r"^inbox/", "inbox/ (photos)"),
    (r"^reports/", "reports/ (generated)"),
    (r"^batches/", "batches/ (a batch's photos, sheets, screenshots, report)"),
    (r"(?i)\.(jpe?g|png|heic)$", "image file (photos/screenshots stay out of git)"),
]
ALLOWED_IMAGES: set[str] = set()  # add repo-relative paths here if an image must ever be committed

# Artifacts that must exist once a milestone is done (globs, relative to the repo root; "a | b" = either).
# Since 2026-12-08 every file of a batch is in batches/<batch>/ (src/whatthebook/layout.py).
ARTIFACTS = {
    "M0": ["docs/overview.md", "docs/status.md", "CLAUDE.md", ".gitignore"],
    "M1": ["docs/spikes/m1-identification.md", "tests/groundtruth.yaml", "tests/groundtruth_holdout.yaml"],
    "M2": ["docs/spikes/m2-screenshots.md", "tests/m2_books.yaml"],
    "M3": ["docs/milestones/m3-identify-all.md", "src/whatthebook/stages/review.py", "output/identify/books.csv", "work/review.xlsx"],
    "M4": ["docs/milestones/m4-offers-capture.md", "src/whatthebook/stages/offers.py", "output/offers/attempts.csv",
           "output/offers/books.csv", "output/offers/summary.json",
           "output/offers/screens/*.jpg | batches/*/2-capture/screens/*.jpg", "output/index.html | batches/*/index.html"],
    "M5": ["docs/milestones/m5-drive-export.md", "src/whatthebook/stages/upload.py", "src/whatthebook/stages/export.py",
           "tests/fixtures/export_golden.json", "output/catalogue.xlsx"],
    "M6": ["docs/milestones/m6-hardening.md", "docs/run-guide.md", "tests/test_resume_offline.py",
           "src/whatthebook/fsutil.py"],
    "M7": ["docs/milestones/m7-batches-gates.md", "src/whatthebook/stages/batch.py", "src/whatthebook/cli_batch.py",
           "tests/test_batch_offline.py", "batches/*/photos/*.jpg", "batches/*/1-identify/review.xlsx",
           "batches/*/2-capture/proof.xlsx", "batches/*/README.md"],
    "M8": ["docs/milestones/m8-report.md", "src/whatthebook/stages/report.py", "tests/test_report_offline.py",
           "batches/*/3-report/*/index.html", "batches/*/3-report/*/table.xlsx", "batches/*/3-report/*.zip"],
    "M9": ["docs/milestones/m9-publish.md", "tests/test_publish_offline.py", "batches/*/3-report/*/table-online.xlsx"],
}

ok_all = True


def mark(ok: bool, msg: str) -> None:
    global ok_all
    ok_all &= ok
    print(("  ✓ " if ok else "  ✗ ") + msg)


def git(*args: str) -> list[str]:
    out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    return [l for l in out.stdout.splitlines() if l.strip()]


def check_tests() -> None:
    print("Offline tests")
    r = subprocess.run(["uv", "run", "pytest", "-q"], cwd=ROOT, capture_output=True, text=True)
    last = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()][-1:] or ["(no output)"]
    mark(r.returncode == 0, f"uv run pytest -q → {last[0]}")


def check_repo() -> None:
    print("Repository hygiene")
    tracked = git("ls-files")
    staged = git("diff", "--cached", "--name-only")
    bad = []
    for path in sorted(set(tracked) | set(staged)):
        for pat, why in FORBIDDEN:
            if re.search(pat, path) and path not in ALLOWED_IMAGES and not path.startswith("tests/fixtures/"):
                bad.append(f"{path} ({why})")
                break
    mark(not bad, "nothing private or generated is tracked/staged" + ("" if not bad else ": " + "; ".join(bad[:8])))
    ignored = (ROOT / ".gitignore").read_text() if (ROOT / ".gitignore").exists() else ""
    for needle in (".local/", ".env", ".browser-profile/", "work/", "output/", "batches/", "inbox/", "reports/"):
        mark(needle in ignored, f".gitignore covers {needle}")
    dirty = git("status", "--porcelain")
    print(f"  · working tree: {len(dirty)} changed/untracked path(s)" + (f" — e.g. {dirty[0]}" if dirty else ""))


def check_docs(m: str) -> None:
    print("Docs")
    status = (ROOT / "docs/status.md").read_text()
    roadmap = (ROOT / "docs/roadmap.md").read_text()
    row = next((l for l in status.splitlines() if l.startswith(f"| {m} ")), "")
    mark(bool(row), f"docs/status.md has a row for {m}")
    if row:
        state = row.split("|")[2].strip()
        print(f"  · status: {state}")
        mark("not started" not in state.lower(), f"{m} is not 'not started' in status.md")
    road = next((l for l in roadmap.splitlines() if re.match(rf"\|\s*{m}\b", l)), "")
    mark(bool(road), f"docs/roadmap.md has a row for {m}")
    if road:
        cells = [c.strip() for c in road.split("|")[1:-1]]
        print(f"  · roadmap: {cells[1][:200]}")
        print(f"  · ACCEPTANCE: {cells[2] if len(cells) > 2 else '?'}")
    claude = (ROOT / "CLAUDE.md").read_text().splitlines()
    mark(len(claude) <= 65, f"CLAUDE.md is {len(claude)} lines (≤ ~60)")
    for doc in sorted((ROOT / "docs").rglob("*.md")):
        rel = doc.relative_to(ROOT).as_posix()
        if rel.startswith("docs/spikes/") or rel == "docs/status.md":
            continue
        name = rel.split("/")[-1]
        if name not in "\n".join(claude) and rel.split("/")[1] not in ("stages",):
            print(f"  · note: {rel} is not listed in CLAUDE.md's docs index")


def check_artifacts(m: str) -> None:
    print("Artifacts")
    for pattern in ARTIFACTS.get(m, []):
        hits = [h for alt in pattern.split(" | ") for h in ROOT.glob(alt.strip())]
        mark(bool(hits), f"{pattern} exists")
    if not ARTIFACTS.get(m):
        print("  · no fixed artifacts registered for this milestone yet (add them to ARTIFACTS when it is built)")


def contact_sheets(folder: Path, out_dir: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont
    files = sorted(p for p in folder.rglob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    if not files:
        mark(False, f"no images under {folder}")
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    W, H = 960, 455
    font = ImageFont.load_default(size=20)
    for k in range(0, len(files), 6):
        sheet = Image.new("RGB", (2 * W, 3 * (H + 28)), "white")
        draw = ImageDraw.Draw(sheet)
        for j, f in enumerate(files[k:k + 6]):
            im = Image.open(f)
            im.thumbnail((W, H))
            x, y = (j % 2) * W, (j // 2) * (H + 28)
            sheet.paste(im, (x, y + 26))
            draw.text((x + 4, y + 2), f.name, fill="red", font=font)
        path = out_dir / f"verify_sheet_{k // 6 + 1:02d}.jpg"
        sheet.save(path, quality=85)
        print(f"  · contact sheet: {path}")
    print(f"  · {len(files)} image(s) — open every sheet and audit each image (SKILL.md Step 3)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("milestone", help="M0..M9")
    ap.add_argument("--contact-sheets", type=Path, help="folder of screenshots to put on contact sheets")
    ap.add_argument("--sheets-out", type=Path, default=ROOT / "output" / "verify")
    ap.add_argument("--skip-tests", action="store_true")
    a = ap.parse_args()
    m = a.milestone.upper()
    if not re.fullmatch(r"M[0-9]", m):
        print("milestone must be M0..M9")
        return 2
    print(f"/verify {m} — mechanical checks\n")
    if not a.skip_tests:
        check_tests()
    check_repo()
    check_docs(m)
    check_artifacts(m)
    if a.contact_sheets:
        print("Visual audit material")
        contact_sheets(a.contact_sheets if a.contact_sheets.is_absolute() else ROOT / a.contact_sheets,
                       a.sheets_out / m.lower())
    print("\nMECHANICAL: " + ("PASS" if ok_all else "FAIL") +
          " — acceptance criteria and visual audit still to be judged (SKILL.md Steps 2–3)")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
