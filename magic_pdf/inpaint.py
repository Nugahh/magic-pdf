"""Tiered background reconstruction for the raster pipeline.

Erase baked-in digits and rebuild whatever was behind them, routed per region
by how structured the surrounding background is:

  Tier 0  flat / smooth-gradient  -> fit a low-order plane from the annulus
          around the mask + add grain (cheap, exact for the mean/gradient).
  Tier 1  mild texture            -> cv2.inpaint (Telea / Navier-Stokes).
  (Tier 2 LaMa is deferred — easy to slot in here behind the same interface.)

All functions operate on plain ``uint8`` HxWx3 (or HxW) numpy arrays plus a
boolean glyph mask, so they are testable on synthetic images without a PDF.
"""

from __future__ import annotations

import cv2
import numpy as np

#: anti-alias halos of the old ink are the #1 ghosting cause — always grow the
#: mask before erasing.
DEFAULT_DILATE_PX = 4


def dilate_mask(mask: np.ndarray, px: int = DEFAULT_DILATE_PX) -> np.ndarray:
    if px <= 0:
        return mask.astype(bool)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * px + 1, 2 * px + 1))
    return cv2.dilate(mask.astype(np.uint8), k).astype(bool)


def annulus(mask: np.ndarray, ring_px: int = 6) -> np.ndarray:
    """Boolean ring of valid background just outside the (dilated) mask."""
    grown = dilate_mask(mask, ring_px)
    ring = grown & ~mask
    return ring


def structure_score(image: np.ndarray, ring: np.ndarray) -> float:
    """How textured the background around the mask is (0 = flat)."""
    if ring.sum() < 8:
        return 0.0
    gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    vals = gray[ring].astype(np.float32)
    return float(vals.std())


def _fit_plane_fill(image: np.ndarray, mask: np.ndarray, ring: np.ndarray) -> np.ndarray:
    """Fill the mask with a per-channel least-squares plane fit from the ring."""
    out = image.copy()
    ys, xs = np.nonzero(ring)
    A = np.stack([xs, ys, np.ones_like(xs)], axis=1).astype(np.float32)
    my, mx = np.nonzero(mask)
    B = np.stack([mx, my, np.ones_like(mx)], axis=1).astype(np.float32)
    channels = 1 if image.ndim == 2 else image.shape[2]
    img3 = image[..., None] if image.ndim == 2 else image
    out3 = out[..., None] if out.ndim == 2 else out
    for c in range(channels):
        rhs = img3[ys, xs, c].astype(np.float32)
        coef, *_ = np.linalg.lstsq(A, rhs, rcond=None)
        filled = B @ coef
        out3[my, mx, c] = np.clip(filled, 0, 255).astype(np.uint8)
    return out3.reshape(image.shape)


def _match_grain(image: np.ndarray, out: np.ndarray, mask: np.ndarray, ring: np.ndarray) -> np.ndarray:
    """Add JPEG-block-structured noise matched to the ring's residual energy.

    Approximates the 8x8 DCT-grid grain of JPEG-coded backgrounds rather than
    i.i.d. Gaussian, which would leave a visible noise deficit.
    """
    gray = out if out.ndim == 2 else cv2.cvtColor(out, cv2.COLOR_RGB2GRAY)
    if ring.sum() < 8:
        return out
    sigma = float(gray[ring].astype(np.float32).std())
    if sigma < 1.0:
        return out
    h, w = mask.shape
    # build noise on an 8x8 block grid, then resize to image -> blocky structure
    bh, bw = (h + 7) // 8, (w + 7) // 8
    base = np.random.default_rng(0).normal(0, sigma * 0.6, size=(bh, bw)).astype(np.float32)
    blocky = cv2.resize(base, (w, h), interpolation=cv2.INTER_NEAREST)
    out3 = out[..., None] if out.ndim == 2 else out
    res = out3.astype(np.float32)
    res[mask] += blocky[mask][:, None]
    return np.clip(res, 0, 255).astype(np.uint8).reshape(out.shape)


def tier0_fill(image: np.ndarray, mask: np.ndarray, ring_px: int = 6, grain: bool = True) -> np.ndarray:
    ring = annulus(mask, ring_px)
    out = _fit_plane_fill(image, mask, ring)
    if grain:
        out = _match_grain(image, out, mask, ring)
    return out


def tier1_inpaint(image: np.ndarray, mask: np.ndarray, radius: int = 4) -> np.ndarray:
    m = (mask.astype(np.uint8)) * 255
    return cv2.inpaint(image, m, radius, cv2.INPAINT_NS)


def reconstruct_background(
    image: np.ndarray,
    mask: np.ndarray,
    dilate_px: int = DEFAULT_DILATE_PX,
    flat_threshold: float = 8.0,
) -> np.ndarray:
    """Erase the masked digits and rebuild the background, routed by structure.

    Returns a new image; ``image`` is not modified.
    """
    mask = dilate_mask(mask, dilate_px)
    ring = annulus(mask, ring_px=6)
    score = structure_score(image, ring)
    if score <= flat_threshold:
        return tier0_fill(image, mask)
    return tier1_inpaint(image, mask)
