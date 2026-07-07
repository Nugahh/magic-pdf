"""Raster pipeline (route B): erase baked-in digits, rebuild, donor-stamp.

For each edited raster candidate we work in the image's NATIVE pixel space,
erase the old digits and reconstruct the background, then stamp the new digits
by reusing real glyph pixels harvested from elsewhere on the same image
(:class:`magic_pdf.donor.DonorBank`). The edited image is re-embedded on its own
xref via ``replace_image`` — patching only the touched image, never a full-page
re-raster.

Shared-xref guard: ``replace_image`` rewrites the stream everywhere it is
drawn, so if the image appears in more than one placement we refuse the edit
(v1 safety) rather than silently corrupting other pages.
"""

from __future__ import annotations

from collections import defaultdict
from typing import List

import cv2
import numpy as np

from ..donor import DonorBank
from ..inpaint import reconstruct_background
from ..models import Candidate
from .vector import EditResult


def _placement_count(doc, xref: int) -> int:
    return sum(len(page.get_image_rects(xref)) for page in doc)


def _encode(image_rgb: np.ndarray, ext: str) -> bytes:
    bgr = cv2.cvtColor(image_rgb, cv2.COLOR_RGB2BGR)
    if ext.lower() in ("jpg", "jpeg"):
        ok, buf = cv2.imencode(".jpg", bgr, [cv2.IMWRITE_JPEG_QUALITY, 95,
                                              cv2.IMWRITE_JPEG_SAMPLING_FACTOR, 0x111111])
    else:
        ok, buf = cv2.imencode(".png", bgr)
    if not ok:
        raise RuntimeError("failed to re-encode edited image")
    return buf.tobytes()


class RasterEditor:
    """Apply raster digit edits image-by-image on a page."""

    def apply_page_raster_edits(self, page, candidates: List[Candidate]) -> List[EditResult]:
        if not candidates:
            return []
        doc = page.parent
        results: List[EditResult] = []

        by_xref = defaultdict(list)
        for cand in candidates:
            by_xref[cand.context.get("image_xref")].append(cand)

        for xref, cands in by_xref.items():
            if not xref:
                for c in cands:
                    results.append(EditResult(c, False, "no image xref in context"))
                continue
            if _placement_count(doc, xref) != 1:
                for c in cands:
                    results.append(EditResult(c, False, "image shared across placements; skipped (v1 safety)"))
                continue

            info = doc.extract_image(xref)
            ext = info.get("ext", "png")
            arr = cv2.imdecode(np.frombuffer(info["image"], np.uint8), cv2.IMREAD_COLOR)
            if arr is None:
                for c in cands:
                    results.append(EditResult(c, False, "could not decode image"))
                continue
            img = cv2.cvtColor(arr, cv2.COLOR_BGR2RGB)

            bank = DonorBank()
            for digit, box in cands[0].context.get("all_digit_boxes", []):
                bank.add_from_box(img, digit, box)

            changed = False
            for cand in cands:
                new = cand.new_value or ""
                missing = bank.missing(new)
                if missing:
                    results.append(EditResult(cand, False, f"no donor glyph(s) for: {''.join(missing)}"))
                    continue
                boxes = cand.context.get("digit_boxes") or []
                if not boxes:
                    results.append(EditResult(cand, False, "no digit boxes"))
                    continue
                x0 = min(b[0] for b in boxes); y0 = min(b[1] for b in boxes)
                x1 = max(b[2] for b in boxes); y1 = max(b[3] for b in boxes)

                mask = np.zeros(img.shape[:2], bool)
                sub = img[y0:y1, x0:x1]
                gray = cv2.cvtColor(sub, cv2.COLOR_RGB2GRAY)
                mask[y0:y1, x0:x1] = gray < (int(gray.mean()) - 10)
                img = reconstruct_background(img, mask, dilate_px=3)

                pitch = (x1 - x0) / max(len(boxes), 1)
                bank.render(img, new, x=float(x0), y_top=float(y0), pitch=pitch)
                changed = True
                results.append(EditResult(cand, True))

            if changed:
                page.replace_image(xref, stream=_encode(img, ext))

        return results
