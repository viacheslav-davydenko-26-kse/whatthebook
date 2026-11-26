"""Identification accuracy against tests/groundtruth.yaml (M1 pass bars in docs/roadmap.md)."""

from __future__ import annotations

import csv
from pathlib import Path

import yaml

from .models import Book
from .stages.resolve import _publisher_match
from .textutil import author_match, fold, title_sim


def evaluate(books: list[Book], gt_file: Path, out_dir: Path, extra: dict | None = None) -> dict:
    gt = yaml.safe_load(gt_file.read_text())
    # primary book per photo; "extra" works found in the same photo have ids like "<pid>#1"
    by_photo = {n: b for b in books if any("#" not in i for i in b.photo_ids) for n in b.photo_names}
    rows, n_work, n_pub, n_pub_scored, n_year, n_year_scored, hc_wrong = [], 0, 0, 0, 0, 0, 0
    for item in gt["items"]:
        bks = {by_photo[p].id: by_photo[p] for p in item["photos"] if p in by_photo}
        book = by_photo.get(item["photos"][0])
        grouped = len(bks) == 1 and len(item["photos"]) == sum(p in by_photo for p in item["photos"])
        # token_set_ratio scores a fragment ("The") as 100, so also require a title of comparable length
        work_ok = bool(book) and author_match(book.author, item["author"]) and \
            title_sim(book.title, item["title"]) >= 85 and \
            len(fold(book.title)) >= len(fold(item["title"])) / 2 and book.language == item["language"]
        pub_ok = None
        if item.get("publisher"):
            n_pub_scored += 1
            pub_ok = bool(book) and _publisher_match(book.publisher, item["publisher"])
            n_pub += pub_ok
        year_ok = None
        if item.get("year"):
            n_year_scored += 1
            year_ok = bool(book) and book.year == item["year"]
            n_year += year_ok
        n_work += work_ok
        if book and book.status == "auto" and (not work_ok or pub_ok is False or year_ok is False):
            hc_wrong += 1  # confident (auto, year certain) but wrong work or wrong edition
        rows.append({
            "id": item["id"], "photos": " ".join(item["photos"]),
            "expected": f'{item["author"]} · {item["title"]} · {item["language"]} · {item.get("publisher")} · {item.get("year")}',
            "got": (f"{book.author} · {book.title} · {book.language} · {book.publisher} · "
                    f"{book.year}{'' if book.year_certain else '?'}") if book else "-",
            "status": book.status if book else "-", "confidence": book.confidence if book else 0,
            "work_ok": work_ok, "publisher_ok": pub_ok, "year_ok": year_ok,
            "grouped_ok": grouped if len(item["photos"]) > 1 else "",
            "reasons": "; ".join(book.reasons + book.edition_evidence) if book else "",
        })
    must_apart = []
    for a, b in gt.get("must_not_merge", []):
        ba, bb = by_photo.get(a), by_photo.get(b)
        must_apart.append(bool(ba and bb and ba.id != bb.id))
    stray = []
    for item in gt["items"]:
        for s in item.get("also_in_photo", []):
            separate = any(author_match(b.author, s["author"]) and s["photo"] in b.photo_names for b in books)
            host = by_photo.get(s["photo"])
            flagged = bool(host and host.status == "pending_review")
            stray.append({"author": s["author"], "split_off": separate, "host_flagged_for_review": flagged})
    summary = {
        "items": len(gt["items"]), "work_correct": n_work,
        "publisher_correct": n_pub, "publisher_scored": n_pub_scored,
        "year_correct": n_year, "year_scored": n_year_scored,
        "high_confidence_wrong": hc_wrong,
        "groups_ok": sum(1 for r in rows if r["grouped_ok"] is True),
        "groups_total": sum(1 for r in rows if r["grouped_ok"] != ""),
        "must_not_merge_ok": sum(must_apart), "must_not_merge_total": len(must_apart),
        "stray": stray,
        "review_items": sum(1 for b in books if b.status == "pending_review"),
        "status_counts": {st: sum(1 for b in books if b.status == st) for st in ("auto", "auto_flagged", "pending_review")},
        "books": len(books), "groundtruth_status": gt.get("status"),
        **(extra or {}),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "results.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return {"summary": summary, "rows": rows}
