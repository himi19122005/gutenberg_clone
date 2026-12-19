"""Page image preprocessing and quality measurement (OpenCV).

The original image is never modified: preprocessing writes a separate copy that OCR
reads, and word boxes are mapped back to original-image coordinates.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import cv2
import numpy as np


@dataclass
class PageQuality:
    width: int
    height: int
    skew_degrees: float
    contrast: float  # std-dev of grey levels (0-128)
    ink_ratio: float  # fraction of dark pixels after binarisation
    noise: float  # fraction of tiny connected components (speckle)
    columns: int  # estimated text columns
    bitonal: bool
    damage_score: float  # 0 (clean) .. 1 (badly damaged), heuristic combination

    def as_dict(self) -> dict:
        return asdict(self)


def load_gray(path: str | Path) -> np.ndarray:
    img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError(f"cannot read image {path}")
    if img.ndim == 3:
        if img.shape[2] == 4:
            img = cv2.cvtColor(img, cv2.COLOR_BGRA2BGR)
        img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if img.dtype != np.uint8:
        img = cv2.normalize(img, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
    return img


def binarize(gray: np.ndarray) -> np.ndarray:
    """Otsu after light denoising; returns white background / black text."""
    blur = cv2.GaussianBlur(gray, (3, 3), 0)
    _, bw = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return bw


def estimate_skew(bw: np.ndarray, max_angle: float = 5.0, step: float = 0.2) -> float:
    """Skew angle in degrees by projection-profile search.

    Rotating a page so text lines are horizontal maximises the variance of its row
    sums (sharp peaks for lines, troughs between them). Searched on a downscaled copy.
    """
    ink = (255 - bw).astype(np.float32) / 255.0
    h, w = ink.shape
    scale = 900.0 / max(w, 1) if w > 900 else 1.0
    small = cv2.resize(ink, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale != 1.0 else ink
    if small.mean() < 0.002:
        return 0.0
    sh, sw = small.shape
    centre = (sw / 2, sh / 2)

    def score(angle: float) -> float:
        m = cv2.getRotationMatrix2D(centre, angle, 1.0)
        rot = cv2.warpAffine(small, m, (sw, sh), flags=cv2.INTER_NEAREST, borderValue=0)
        return float(np.var(rot.sum(axis=1)))

    angles = np.arange(-max_angle, max_angle + 1e-6, step)
    scores = [score(a) for a in angles]
    best = int(np.argmax(scores))
    base = score(0.0)
    # Require a clear improvement over no rotation, else keep the page as is.
    if base > 0 and scores[best] < base * 1.02:
        return 0.0
    # refine around the best coarse angle
    fine = np.arange(angles[best] - step, angles[best] + step + 1e-6, step / 4)
    fs = [score(a) for a in fine]
    return float(round(fine[int(np.argmax(fs))], 2))


def estimate_columns(bw: np.ndarray) -> int:
    ink = (255 - bw) > 0
    h, w = ink.shape
    body = ink[int(h * 0.12) : int(h * 0.9), int(w * 0.05) : int(w * 0.95)]
    if body.size == 0:
        return 1
    prof = body.mean(axis=0)
    smooth = np.convolve(prof, np.ones(max(5, w // 100)) / max(5, w // 100), mode="same")
    mid = smooth[len(smooth) // 4 : 3 * len(smooth) // 4]
    # A clear white gutter in the middle half of the page suggests two columns.
    if len(mid) and mid.min() < 0.08 * smooth.mean() and smooth.mean() > 0.01:
        return 2
    return 1


def measure(gray: np.ndarray) -> PageQuality:
    bw = binarize(gray)
    ink = 255 - bw
    n, _labels, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    areas = stats[1:, cv2.CC_STAT_AREA] if n > 1 else np.array([])
    tiny = float((areas <= 3).sum() / max(1, len(areas))) if len(areas) else 0.0
    contrast = float(gray.std())
    ink_ratio = float((ink > 0).mean())
    skew = estimate_skew(bw)
    uniq = np.unique(gray)
    bitonal = len(uniq) <= 2
    damage = min(1.0, 0.5 * tiny + max(0.0, (40 - contrast) / 80) + max(0.0, ink_ratio - 0.25) * 2 + min(abs(skew), 5) / 20)
    return PageQuality(
        width=int(gray.shape[1]),
        height=int(gray.shape[0]),
        skew_degrees=round(skew, 2),
        contrast=round(contrast, 1),
        ink_ratio=round(ink_ratio, 4),
        noise=round(tiny, 4),
        columns=estimate_columns(bw),
        bitonal=bool(bitonal),
        damage_score=round(float(damage), 3),
    )


def deskew(gray: np.ndarray, angle: float) -> tuple[np.ndarray, np.ndarray]:
    """Rotate by -angle; returns (image, 2x3 affine matrix mapping processed -> original)."""
    h, w = gray.shape
    if abs(angle) < 0.3:
        return gray, np.array([[1, 0, 0], [0, 1, 0]], dtype=np.float64)
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    rotated = cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    inv = cv2.invertAffineTransform(m)
    return rotated, inv


def prepare_for_ocr(src: str | Path, dst: str | Path) -> tuple[PageQuality, list[list[float]]]:
    """Write a deskewed, contrast-normalised copy for OCR. Returns quality and inverse transform."""
    gray = load_gray(src)
    q = measure(gray)
    out, inv = deskew(gray, q.skew_degrees)
    if not q.bitonal and q.contrast < 45:
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        out = clahe.apply(out)
    # Tesseract works best around 300 dpi; very small scans are upscaled.
    if out.shape[1] < 1200:
        f = 1600 / out.shape[1]
        out = cv2.resize(out, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
        scale = np.array([[1 / f, 0, 0], [0, 1 / f, 0], [0, 0, 1]])
        inv = (np.vstack([inv, [0, 0, 1]]) @ scale)[:2]
    cv2.imwrite(str(dst), out)
    return q, inv.tolist()


def map_box(box: list[float], inv: list[list[float]]) -> list[int]:
    """Map an [x, y, w, h] box from processed-image to original-image coordinates."""
    x, y, w, h = box
    m = np.array(inv)
    pts = np.array([[x, y, 1], [x + w, y, 1], [x, y + h, 1], [x + w, y + h, 1]]).T
    o = m @ pts
    x0, y0 = o[0].min(), o[1].min()
    x1, y1 = o[0].max(), o[1].max()
    return [int(round(x0)), int(round(y0)), int(round(x1 - x0)), int(round(y1 - y0))]
