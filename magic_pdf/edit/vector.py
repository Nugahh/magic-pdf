"""Vector pipeline (route A): redact the old digits, reinsert the new ones.

Strategy (v1):
  1. Text-only redaction with ``fill=False`` (NEVER ``fill=None``, which paints
     a white box) and ``images``/``graphics`` set to NONE, so only the glyphs
     are removed and any textured/gradient/vector background survives.
  2. Reinsert the new digits with the SAME font (embedded buffer when present,
     else the matching base-14 standard font), at the original baseline origin.
  3. Gate on glyph availability: if the font lacks a glyph for any new digit we
     refuse the edit and flag it (no silent substitution in v1).
  4. Preserve the run width by horizontally scaling the new text so trailing
     text never reflows.

Redaction is a page-level operation, so edits are applied per page in a batch:
add every redaction annot, ``apply_redactions`` once, then reinsert each run.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

import fitz

from .. import fonts as font_match
from ..models import Candidate


class GlyphUnavailable(Exception):
    """Raised when the original font has no glyph for a requested new digit."""


@dataclass
class EditResult:
    candidate: Candidate
    ok: bool
    reason: str = ""


_BASE14 = [
    ("helvetica", "helv"),
    ("arial", "helv"),
    ("times", "tiro"),
    ("serif", "tiro"),
    ("courier", "cour"),
    ("mono", "cour"),
]


def _std_fontname(font_name: str) -> str:
    low = (font_name or "").lower()
    for needle, std in _BASE14:
        if needle in low:
            return std
    return "helv"


def _covers(font: "fitz.Font", value: str) -> bool:
    return all(font.has_glyph(ord(ch)) for ch in set(value))


def _embedded_font(doc: "fitz.Document", ctx: dict) -> Optional["fitz.Font"]:
    fr = ctx.get("font_record") or {}
    if fr.get("embedded") and fr.get("xref"):
        try:
            extracted = doc.extract_font(fr["xref"])
            buf = extracted[-1] if extracted else None
            if buf:
                return fitz.Font(fontbuffer=buf)
        except Exception:
            return None
    return None


def _select_font(doc: "fitz.Document", ctx: dict, new_value: str) -> Tuple[Optional["fitz.Font"], str]:
    """Pick the highest-fidelity font that can render ``new_value``.

    Cascade: embedded subset (best — identical to original) -> matched full
    font of the same family/weight from the bundle (near-invisible, e.g. the
    full Montserrat) -> base-14 standard (functional, visibly different).
    Returns (font, tier); font is None only if no font has the glyphs.
    """
    embedded = _embedded_font(doc, ctx)
    if embedded is not None and _covers(embedded, new_value):
        return embedded, "embedded"
    full = font_match.match_full_font(ctx.get("font_name", ""))
    if full is not None and _covers(full, new_value):
        return full, "matched-full"
    std = fitz.Font(_std_fontname(ctx.get("font_name", "")))
    if _covers(std, new_value):
        return std, "base14"
    return None, "none"


def _missing_glyphs(doc: "fitz.Document", ctx: dict, new_value: str) -> str:
    ref = _embedded_font(doc, ctx) or fitz.Font(_std_fontname(ctx.get("font_name", "")))
    return "".join(sorted({ch for ch in set(new_value) if not ref.has_glyph(ord(ch))}))


def apply_page_vector_edits(page: "fitz.Page", candidates: List[Candidate]) -> List[EditResult]:
    """Apply all vector edits on one page. Returns a per-candidate result list."""
    if not candidates:
        return []

    doc = page.parent
    fitz.TOOLS.set_small_glyph_heights(True)

    # Pick fonts and gate glyphs BEFORE mutating the page, so a refusal
    # doesn't leave a half-applied edit.
    prepared: List[Tuple[Candidate, "fitz.Font", str]] = []
    results: List[EditResult] = []
    for cand in candidates:
        font, tier = _select_font(doc, cand.context, cand.new_value or "")
        if font is None:
            miss = _missing_glyphs(doc, cand.context, cand.new_value or "")
            results.append(EditResult(cand, ok=False, reason=f"no font has glyph(s): {miss}"))
            continue
        prepared.append((cand, font, tier))

    if not prepared:
        return results

    # 1) redact every old run (text only; keep background intact)
    for cand, _font, _tier in prepared:
        page.add_redact_annot(fitz.Rect(cand.bbox), fill=False)
    page.apply_redactions(
        images=fitz.PDF_REDACT_IMAGE_NONE,
        graphics=fitz.PDF_REDACT_LINE_ART_NONE,
    )

    # 2) reinsert each new run at NATURAL width (no horizontal scaling, so
    #    glyphs are never stretched/squished). Numbers in real documents are
    #    overwhelmingly right-aligned (tables, stats, prices, "%"), so anchor
    #    the new run's RIGHT edge at the original right edge and keep the
    #    baseline. A length change then grows/shrinks leftward, staying snug.
    for cand, font, tier in prepared:
        ctx = cand.context
        size = float(ctx.get("font_size", 0.0)) or 12.0
        color = tuple(ctx.get("color_rgb", (0.0, 0.0, 0.0)))
        origins = ctx.get("char_origins") or [(cand.bbox[0], cand.bbox[3])]
        _ox, oy = origins[0]
        new = cand.new_value or ""

        _x0, _y0, x1, _y1 = cand.bbox
        new_w = font.text_length(new, fontsize=size)
        nx = (x1 - new_w) if new_w > 0 else _ox

        tw = fitz.TextWriter(page.rect, color=color)
        tw.append(fitz.Point(nx, oy), new, font=font, fontsize=size)
        tw.write_text(page, color=color)
        note = "" if tier == "embedded" else f"rendered via {tier} font"
        results.append(EditResult(cand, ok=True, reason=note))

    return results
