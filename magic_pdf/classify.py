"""Per-candidate vector-vs-raster routing.

The decision is made on whether the covering text span is *painted* or
*invisible*, which is font-engine-agnostic — NOT on the font name. An
invisible OCR layer (Tesseract/OCRmyPDF *and* Adobe Searchable Image / ABBYY,
which embed real fonts at render mode 3) must route to the RASTER pipeline
even though ``get_text`` returns characters for it.

``classify`` operates on a normalized :class:`SpanInfo` so the routing logic is
decoupled from PyMuPDF's raw ``char_flags``/``texttrace`` representation and
unit-testable without a real PDF. The loader is responsible for translating
PyMuPDF output into ``SpanInfo`` (filled/stroked booleans, opacity, render
mode, glyph availability).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .models import Route

#: PDF text render mode meaning "neither fill nor stroke" (invisible).
RENDER_MODE_INVISIBLE = 3


@dataclass
class SpanInfo:
    """Normalized view of the text span covering a candidate number."""

    is_filled: bool = False
    is_stroked: bool = False
    fill_opacity: float = 1.0
    render_mode: Optional[int] = None
    has_glyphs: bool = True
    font_name: str = ""


def is_invisible(span: SpanInfo) -> bool:
    """True when the span paints no visible ink (an OCR/hidden text layer)."""
    if span.render_mode == RENDER_MODE_INVISIBLE:
        return True
    if not span.is_filled and not span.is_stroked:
        return True
    if span.fill_opacity == 0:
        return True
    return False


def is_glyphless_font_name(name: str) -> bool:
    """Weak corroborating prior only — never the routing decision.

    Matches Tesseract/OCRmyPDF's ``GlyphLessFont`` case-insensitively as a
    substring, tolerating an ``ABCDEF+`` subset prefix.
    """
    return "glyphlessfont" in (name or "").lower()


def classify(span: Optional[SpanInfo]) -> Route:
    """Route a candidate to the VECTOR or RASTER edit pipeline.

    - No covering painted span (digits live inside an image) -> RASTER.
    - Invisible covering span (OCR layer over an image) -> RASTER.
    - Painted span with extractable glyphs -> VECTOR.
    - Painted span without usable glyph outlines (e.g. Type-3) -> RASTER
      (handled later as a rasterized glyph-image overlay).
    """
    if span is None:
        return Route.RASTER
    if is_invisible(span):
        return Route.RASTER
    if span.has_glyphs and (span.is_filled or span.is_stroked):
        return Route.VECTOR
    return Route.RASTER
