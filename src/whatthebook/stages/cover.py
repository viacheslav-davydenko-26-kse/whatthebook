"""Cover check: does the cover image on a shop page show the same cover as the owner's photo?

ORB features + RANSAC homography between the cover cropped from our own screenshot and the book's
normalised photo(s). Calibrated on M3 data (Open Library covers vs photos): unrelated pairs gave at most
8 inliers. The count is recorded as evidence, not used as a gate (photos of title pages or worn covers
match poorly)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

MATCH_INLIERS = 15

COVER_RECT_JS = r"""(() => { const vw = innerWidth, vh = innerHeight; let best = null, area = 0;
  for (const e of document.querySelectorAll('img')) {
    const r = e.getBoundingClientRect();
    if (r.width < 80 || r.height < 100 || r.top < 0 || r.left < 0 || r.bottom > vh || r.right > vw) continue;
    const ratio = r.height / r.width; if (ratio < 0.65 || ratio > 2.0) continue;
    if (/logo|sprite|icon|avatar|badge/i.test((e.src || '') + ' ' + (e.alt || '') + ' ' + e.className)) continue;
    const s = getComputedStyle(e); if (s.visibility === 'hidden' || s.display === 'none') continue;
    if (r.width * r.height > area) { area = r.width * r.height; best = r; } }
  return JSON.stringify(best ? {x: best.left, y: best.top, w: best.width, h: best.height, dpr: devicePixelRatio} : null); })()"""


@lru_cache(maxsize=256)
def _features(path: str):
    import cv2
    img = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    if img is None:
        return None
    return cv2.ORB_create(4000).detectAndCompute(img, None)


def inliers(photo: str, cover_img) -> int:
    import cv2
    import numpy as np
    fa = _features(photo)
    if fa is None or fa[1] is None:
        return 0
    g = cv2.cvtColor(np.asarray(cover_img.convert("RGB")), cv2.COLOR_RGB2GRAY)
    if max(g.shape) < 600:  # small page thumbnails: upscale so ORB finds enough keypoints
        f = 600 / max(g.shape)
        g = cv2.resize(g, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
    kb, db = cv2.ORB_create(4000).detectAndCompute(g, None)
    if db is None:
        return 0
    pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(db, fa[1], k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.75 * p[1].distance]
    if len(good) < 8:
        return len(good)
    src = np.float32([kb[m.queryIdx].pt for m in good])
    dst = np.float32([fa[0][m.trainIdx].pt for m in good])
    _, mask = cv2.findHomography(src, dst, cv2.RANSAC, 8.0)
    return int(mask.sum()) if mask is not None else 0


def cover_inliers(screenshot: Path, rect: dict | None, photos: list[str]) -> int | None:
    """Best inlier count over the book's photos; None when the page shows no cover-like image."""
    if not rect or not photos:
        return None
    from PIL import Image
    im = Image.open(screenshot)
    d = rect.get("dpr", 1) or 1
    box = (int(rect["x"] * d), int(rect["y"] * d), int((rect["x"] + rect["w"]) * d), int((rect["y"] + rect["h"]) * d))
    crop = im.crop(box)
    return max(inliers(p, crop) for p in photos if Path(p).exists()) if any(Path(p).exists() for p in photos) else None
