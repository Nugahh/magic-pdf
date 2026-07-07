"""Donor-glyph stamping — the highest-fidelity raster digit replacement.

Instead of identifying and re-rendering the font, we reuse the *actual rendered
pixels* of the digits we need from elsewhere on the page (where the same font,
size, colour and anti-aliasing already exist). For each donor glyph we extract a
soft alpha matte + ink colour with a closed-form estimate (no ML; valid for
high-contrast print), then composite onto the reconstructed background with
subpixel placement so anti-aliasing is preserved. Because we reuse real glyph
pixels, how exotic/custom the font is becomes irrelevant.

Operates on plain numpy arrays so it is verifiable on synthetic images.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np


def _luminance(rgb: np.ndarray) -> np.ndarray:
    return rgb[..., :3].astype(np.float32) @ np.array([0.299, 0.587, 0.114], np.float32)


def extract_glyph_matte(crop: np.ndarray) -> Tuple[np.ndarray, np.ndarray, bool]:
    """Return (alpha HxW float 0..1, ink_color rgb uint8, ink_is_dark).

    The crop is a single glyph sitting on some local background. Background is
    estimated from the border ring; ink from the extreme-luminance cluster.
    """
    lum = _luminance(crop)
    h, w = lum.shape
    border = np.concatenate([lum[0, :], lum[-1, :], lum[:, 0], lum[:, -1]])
    bg_lum = float(np.median(border))
    center = lum[h // 4 : 3 * h // 4, w // 4 : 3 * w // 4]
    ink_is_dark = float(center.mean()) <= bg_lum

    if ink_is_dark:
        ink_lum = float(np.percentile(lum, 2))
        denom = max(bg_lum - ink_lum, 1.0)
        alpha = np.clip((bg_lum - lum) / denom, 0.0, 1.0)
    else:
        ink_lum = float(np.percentile(lum, 98))
        denom = max(ink_lum - bg_lum, 1.0)
        alpha = np.clip((lum - bg_lum) / denom, 0.0, 1.0)

    ink_mask = alpha > 0.7
    if ink_mask.sum() >= 4:
        ink_color = np.median(crop[ink_mask, :3], axis=0).astype(np.uint8)
    else:
        ink_color = np.array([0, 0, 0] if ink_is_dark else [255, 255, 255], np.uint8)
    return alpha.astype(np.float32), ink_color, ink_is_dark


def _shift_subpixel(alpha: np.ndarray, dx: float, dy: float) -> np.ndarray:
    """Translate an alpha matte by a fractional offset, preserving anti-aliasing."""
    h, w = alpha.shape
    M = np.array([[1, 0, dx], [0, 1, dy]], np.float32)
    return cv2.warpAffine(alpha, M, (w, h), flags=cv2.INTER_LANCZOS4,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=0.0)


def stamp(target: np.ndarray, alpha: np.ndarray, ink_color: np.ndarray, x: float, y: float) -> None:
    """Composite an alpha matte of ``ink_color`` onto ``target`` at (x, y).

    Fractional x/y are honoured with subpixel anti-aliasing. ``target`` is
    modified in place (premultiplied over-blend).
    """
    ix, iy = int(np.floor(x)), int(np.floor(y))
    dx, dy = x - ix, y - iy
    a = _shift_subpixel(alpha, dx, dy)
    gh, gw = a.shape
    H, W = target.shape[:2]
    x0, y0 = max(ix, 0), max(iy, 0)
    x1, y1 = min(ix + gw, W), min(iy + gh, H)
    if x1 <= x0 or y1 <= y0:
        return
    a_crop = a[y0 - iy : y1 - iy, x0 - ix : x1 - ix][..., None]
    region = target[y0:y1, x0:x1, :3].astype(np.float32)
    blended = region * (1 - a_crop) + ink_color.astype(np.float32)[None, None, :] * a_crop
    target[y0:y1, x0:x1, :3] = np.clip(blended, 0, 255).astype(np.uint8)


@dataclass
class DonorGlyph:
    alpha: np.ndarray
    ink_color: np.ndarray
    width: float  # advance proxy (donor box width)
    height: float


class DonorBank:
    """Indexes one rendered glyph per digit, harvested from the page image."""

    def __init__(self) -> None:
        self._glyphs: Dict[str, DonorGlyph] = {}

    def add_from_box(self, image: np.ndarray, digit: str, box: Tuple[int, int, int, int]) -> None:
        x0, y0, x1, y1 = box
        crop = image[y0:y1, x0:x1]
        if crop.size == 0:
            return
        alpha, ink, _ = extract_glyph_matte(crop)
        self._glyphs[digit] = DonorGlyph(alpha, ink, float(x1 - x0), float(y1 - y0))

    def has(self, digit: str) -> bool:
        return digit in self._glyphs

    def missing(self, value: str) -> List[str]:
        return sorted({d for d in value if d not in self._glyphs and d.isdigit()})

    def render(self, target: np.ndarray, value: str, x: float, y_top: float, pitch: Optional[float] = None) -> None:
        """Stamp ``value`` left-to-right starting at (x, y_top).

        ``pitch`` (px advance per glyph) defaults to each donor's own width;
        pass the original digit pitch to match the source layout exactly.
        """
        cx = x
        for ch in value:
            if not ch.isdigit() or ch not in self._glyphs:
                cx += pitch or 0
                continue
            g = self._glyphs[ch]
            stamp(target, g.alpha, g.ink_color, cx, y_top)
            cx += pitch if pitch is not None else g.width
