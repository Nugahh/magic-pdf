"""OCR localization of digits baked into raster images (route B).

Tesseract is the only common engine that emits native character boxes, which we
need for tight per-digit erase/replace. This module is optional at runtime: if
Tesseract is not installed, ``tesseract_available()`` returns False and the CLI
falls back to vector-only editing instead of crashing.

The localizer targets the common scanned case — a large image covering (most
of) the page. For each such image it works in the image's NATIVE pixel space
(so the editor can patch and re-embed without a full-page re-raster), returning
RASTER candidates whose ``context`` carries everything the raster editor needs:
the image xref, this number's per-digit boxes, and the page-wide digit boxes
that seed the donor bank.
"""

from __future__ import annotations

import re
from typing import List, Optional, Tuple

import numpy as np

from .models import Candidate, Route

NUMBER_RE = re.compile(r"\d+(?:[.,/\-]\d+)*")
_MIN_IMAGE_COVERAGE = 0.30


def tesseract_available() -> bool:
    try:
        import pytesseract

        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def _decode_image(doc, xref) -> Optional[np.ndarray]:
    import cv2

    info = doc.extract_image(xref)
    if not info or not info.get("image"):
        return None
    arr = cv2.imdecode(np.frombuffer(info["image"], np.uint8), cv2.IMREAD_COLOR)
    if arr is None:
        return None
    return cv2.cvtColor(arr, cv2.COLOR_BGR2RGB)


class TesseractLocalizer:
    """Locate digit runs inside large page images and emit RASTER candidates."""

    def __init__(self, whitelist: str = "0123456789.,/-", min_conf: float = 55.0):
        self.whitelist = whitelist
        self.min_conf = min_conf

    # -- public API consumed by detect.detect_raster_candidates --------------

    def localize(self, page) -> List[Candidate]:
        import fitz

        doc = page.fitz_page.parent
        out: List[Candidate] = []
        page_area = abs(page.rect)
        for info in page.image_info():
            xref = info.get("xref", 0)
            if not xref:
                continue
            placement = fitz.Rect(info["bbox"]) & page.rect
            if page_area <= 0 or abs(placement) / page_area < _MIN_IMAGE_COVERAGE:
                continue
            image = _decode_image(doc, xref)
            if image is None:
                continue
            out.extend(self._localize_image(image, xref, placement, page.index))
        return out

    # -- internals -----------------------------------------------------------

    def _word_boxes(self, image: np.ndarray):
        import pytesseract
        from pytesseract import Output

        config = (
            f"--psm 11 -c tessedit_char_whitelist={self.whitelist} "
            f"-c load_system_dawg=0 -c load_freq_dawg=0"
        )
        data = pytesseract.image_to_data(image, config=config, output_type=Output.DICT)
        words = []
        for i, txt in enumerate(data["text"]):
            txt = (txt or "").strip()
            if not txt or float(data["conf"][i]) < self.min_conf:
                continue
            words.append((txt, int(data["left"][i]), int(data["top"][i]),
                          int(data["width"][i]), int(data["height"][i]), float(data["conf"][i])))
        return words

    def _char_boxes(self, image: np.ndarray, word_box) -> List[Tuple[int, int, int, int]]:
        """Per-digit boxes via projection profile over the word crop (robust,
        and independent of Tesseract's approximate char boxes)."""
        import cv2

        _txt, x, y, w, h, _conf = word_box
        crop = image[y : y + h, x : x + w]
        if crop.size == 0:
            return []
        gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
        ink = gray < (int(gray.mean()) - 10)
        cols = ink.sum(axis=0)
        boxes: List[Tuple[int, int, int, int]] = []
        in_run = False
        start = 0
        for cx, v in enumerate(cols):
            if v > 0 and not in_run:
                in_run, start = True, cx
            elif v == 0 and in_run:
                in_run = False
                boxes.append((x + start, y, x + cx, y + h))
        if in_run:
            boxes.append((x + start, y, x + w, y + h))
        return boxes

    def _localize_image(self, image, xref, placement, page_index) -> List[Candidate]:
        ih, iw = image.shape[:2]
        words = self._word_boxes(image)

        # page-wide donor source: every single digit box on this image
        all_digit_boxes: List[Tuple[str, Tuple[int, int, int, int]]] = []
        number_hits = []
        for wb in words:
            txt = wb[0]
            char_boxes = self._char_boxes(image, wb)
            digits = [c for c in txt if c.isdigit()]
            if char_boxes and len(char_boxes) == len(txt):
                for ch, box in zip(txt, char_boxes):
                    if ch.isdigit():
                        all_digit_boxes.append((ch, box))
            for m in NUMBER_RE.finditer(txt):
                if char_boxes and len(char_boxes) == len(txt):
                    sub = char_boxes[m.start():m.end()]
                    number_hits.append((m.group(), sub, wb[5]))

        candidates: List[Candidate] = []
        for value, dboxes, conf in number_hits:
            if not dboxes:
                continue
            x0 = min(b[0] for b in dboxes); y0 = min(b[1] for b in dboxes)
            x1 = max(b[2] for b in dboxes); y1 = max(b[3] for b in dboxes)
            page_bbox = (
                placement.x0 + x0 / iw * placement.width,
                placement.y0 + y0 / ih * placement.height,
                placement.x0 + x1 / iw * placement.width,
                placement.y0 + y1 / ih * placement.height,
            )
            candidates.append(
                Candidate(
                    id=0,
                    page=page_index,
                    bbox=page_bbox,
                    text=value,
                    route=Route.RASTER,
                    confidence=max(0.0, min(conf / 100.0, 1.0)),
                    background_is_image=True,
                    context={
                        "image_xref": xref,
                        "image_shape": (ih, iw),
                        "digit_boxes": dboxes,
                        "all_digit_boxes": all_digit_boxes,
                    },
                )
            )
        return candidates
