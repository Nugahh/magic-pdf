"""Detect candidate numbers and route each to its edit pipeline.

Vector candidates come from real text spans (regex over the per-character
stream so we get a tight bbox and the exact baseline origins needed for
re-insertion). Raster candidates come from OCR of image regions and are only
produced when an OCR localizer is supplied (see :mod:`magic_pdf.ocr`).
"""

from __future__ import annotations

import re
from typing import List, Optional

from .classify import classify
from .loader import Document, Page, build_span_info, span_color_rgb
from .models import Candidate, EditPlan, Route

#: maximal digit run, allowing internal . , / - separators (e.g. 1234.56, 5550123)
NUMBER_RE = re.compile(r"\d+(?:[.,/\-]\d+)*")


def _span_text_and_chars(span: dict):
    chars = span.get("chars", [])
    text = "".join(ch.get("c", "") for ch in chars)
    return text, chars


def detect_vector_candidates(page: Page) -> List[Candidate]:
    """Find numbers in the page's real text spans."""
    out: List[Candidate] = []
    bg_is_image = page.background_is_image()
    for span in page.text_spans():
        text, chars = _span_text_and_chars(span)
        if not text or len(chars) != len(text):
            # synthetic/ligature chars break index alignment; skip for v1
            continue
        span_info = build_span_info(span)
        route = classify(span_info)
        for m in NUMBER_RE.finditer(text):
            sub = chars[m.start():m.end()]
            if not sub:
                continue
            x0 = min(c["bbox"][0] for c in sub)
            y0 = min(c["bbox"][1] for c in sub)
            x1 = max(c["bbox"][2] for c in sub)
            y1 = max(c["bbox"][3] for c in sub)
            font_record = page.font_record(span.get("font", ""))
            context = {
                "page": page.index,
                "font_name": span.get("font", ""),
                "font_record": font_record,
                "font_xref": font_record["xref"] if font_record else None,
                "font_size": span.get("size", 0.0),
                "color_rgb": span_color_rgb(span),
                "char_origins": [tuple(c["origin"]) for c in sub],
                "char_bboxes": [tuple(c["bbox"]) for c in sub],
                "span_bbox": tuple(span.get("bbox", (x0, y0, x1, y1))),
                "ascender": span.get("ascender", 0.0),
                "descender": span.get("descender", 0.0),
            }
            out.append(
                Candidate(
                    id=0,
                    page=page.index,
                    bbox=(x0, y0, x1, y1),
                    text=m.group(),
                    route=route,
                    confidence=1.0,
                    background_is_image=bg_is_image,
                    context=context,
                )
            )
    return out


def detect_raster_candidates(page: Page, localizer) -> List[Candidate]:
    """Find numbers baked into image regions via an OCR localizer.

    ``localizer`` must implement ``localize(page) -> List[Candidate]`` (route
    RASTER, context carrying image xref + per-digit pixel boxes). Returns an
    empty list when no localizer is available, so the vector pipeline still
    works without Tesseract installed.
    """
    if localizer is None:
        return []
    return list(localizer.localize(page))


def _center_in_any(bbox, regions) -> bool:
    cx = (bbox[0] + bbox[2]) / 2.0
    cy = (bbox[1] + bbox[3]) / 2.0
    for r in regions:
        if r[0] <= cx <= r[2] and r[1] <= cy <= r[3]:
            return True
    return False


def detect(document: Document, localizer=None) -> EditPlan:
    """Build the full :class:`EditPlan` for a document.

    Stable 1-based ids are assigned here, at detect time (in reading order),
    and reused by every downstream surface (HTML report, terminal table,
    selection prompt).

    OCR raster candidates that land on top of real vector text are dropped:
    that means the number is already available as high-fidelity vector text, so
    the OCR read is a redundant/noisy duplicate. OCR therefore only contributes
    where the page has no vector text (genuine scans/flattened images).
    """
    candidates: List[Candidate] = []
    for page in document.pages():
        vector = detect_vector_candidates(page)
        raster = detect_raster_candidates(page, localizer)
        if raster:
            text_regions = [
                tuple(s["bbox"])
                for s in page.text_spans()
                if s.get("bbox") and "".join(ch.get("c", "") for ch in s.get("chars", [])).strip()
            ]
            raster = [c for c in raster if not _center_in_any(c.bbox, text_regions)]
        candidates.extend(vector)
        candidates.extend(raster)

    # reading order: page, then line (y bucketed), then x
    candidates.sort(key=lambda c: (c.page, round(c.bbox[1] / 8.0), c.bbox[0]))
    return EditPlan.from_candidates(candidates)
