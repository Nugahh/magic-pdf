"""Thin PyMuPDF wrapper + translation into pipeline abstractions.

This is the ONLY module (besides the editors/writer) that touches ``fitz``
internals for reading. It opens a document once, caches per-page structures,
and translates raw PyMuPDF spans into the normalized :class:`SpanInfo` that
``classify`` consumes.

Empirically determined on PyMuPDF 1.28 (see ``tools`` probes):
  - rawdict span ``char_flags`` bit 16 == glyph is FILLED, bit 32 == STROKED.
  - span ``alpha`` is opacity on a 0..255 scale.
  - text render mode 3 (invisible) -> ``char_flags == 0`` and ``alpha == 0``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Tuple

import fitz

from .classify import SpanInfo

#: rawdict ``char_flags`` bits (PyMuPDF >= 1.25.2), confirmed empirically.
CHAR_FLAG_FILLED = 16
CHAR_FLAG_STROKED = 32

#: read flags: include image blocks AND per-character detail.
_TEXT_FLAGS = fitz.TEXTFLAGS_RAWDICT | fitz.TEXT_PRESERVE_IMAGES


def build_span_info(span: dict, has_glyphs: bool = True) -> SpanInfo:
    """Translate a rawdict text span into a normalized :class:`SpanInfo`."""
    cf = int(span.get("char_flags", 0))
    alpha = span.get("alpha", 255)
    return SpanInfo(
        is_filled=bool(cf & CHAR_FLAG_FILLED),
        is_stroked=bool(cf & CHAR_FLAG_STROKED),
        fill_opacity=(alpha / 255.0) if alpha is not None else 1.0,
        render_mode=None,
        has_glyphs=has_glyphs,
        font_name=span.get("font", ""),
    )


def span_color_rgb(span: dict) -> Tuple[float, float, float]:
    """Decode a rawdict span's packed sRGB ``color`` int to 0..1 RGB floats."""
    c = int(span.get("color", 0))
    r = ((c >> 16) & 0xFF) / 255.0
    g = ((c >> 8) & 0xFF) / 255.0
    b = (c & 0xFF) / 255.0
    return (r, g, b)


@dataclass
class Page:
    """A single page with lazily-cached, read-once structures."""

    index: int
    fitz_page: "fitz.Page"
    _rawdict: Optional[dict] = None
    _image_info: Optional[List[dict]] = None
    _fonts: Optional[List[tuple]] = None

    @property
    def rect(self) -> "fitz.Rect":
        return self.fitz_page.rect

    def rawdict(self) -> dict:
        if self._rawdict is None:
            self._rawdict = self.fitz_page.get_text("rawdict", flags=_TEXT_FLAGS)
        return self._rawdict

    def image_info(self) -> List[dict]:
        if self._image_info is None:
            self._image_info = self.fitz_page.get_image_info(xrefs=True)
        return self._image_info

    def fonts(self) -> List[tuple]:
        if self._fonts is None:
            self._fonts = self.fitz_page.get_fonts(full=True)
        return self._fonts

    def text_spans(self) -> Iterator[dict]:
        """Yield every text span dict on the page (rawdict order)."""
        for block in self.rawdict().get("blocks", []):
            if block.get("type", 0) != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    yield span

    def font_record(self, font_name: str) -> Optional[dict]:
        """Find the page font resource matching a span font name.

        ``get_fonts(full=True)`` yields
        ``(xref, ext, type, basename, refname, encoding, referencer)``.
        Returns a dict with ``xref``/``refname``/``embedded`` or None.
        """
        for f in self.fonts():
            xref, ext, ftype, basename, refname = f[0], f[1], f[2], f[3], f[4]
            if basename == font_name or basename.endswith(font_name) or font_name.endswith(basename):
                return {
                    "xref": xref or None,
                    "ext": ext,
                    "type": ftype,
                    "basename": basename,
                    "refname": refname,
                    # base-14 standard fonts report ext "n/a" and aren't extractable
                    "embedded": bool(xref) and ext not in ("n/a", "", None),
                }
        return None

    def font_xref(self, font_name: str) -> Optional[int]:
        """Convenience: the matching font's xref, or None."""
        rec = self.font_record(font_name)
        return rec["xref"] if rec else None

    def background_is_image(self, coverage: float = 0.95) -> bool:
        """True if a single image covers >= ``coverage`` of the page.

        A hint for the edit stage ("inpaint a real background"), never a scan
        decision. Uses max single-image coverage, not a sum.
        """
        page_area = abs(self.rect)
        if page_area <= 0:
            return False
        for info in self.image_info():
            ibbox = fitz.Rect(info["bbox"]) & self.rect
            if abs(ibbox) / page_area >= coverage:
                return True
        return False


class Document:
    """Open a PDF once; iterate pages with cached structures."""

    def __init__(self, path: str):
        self.path = path
        self.doc = fitz.open(path)
        self._pages: Dict[int, Page] = {}

    @property
    def page_count(self) -> int:
        return self.doc.page_count

    def page(self, index: int) -> Page:
        if index not in self._pages:
            self._pages[index] = Page(index=index, fitz_page=self.doc[index])
        return self._pages[index]

    def pages(self) -> Iterator[Page]:
        for i in range(self.page_count):
            yield self.page(i)

    def close(self) -> None:
        self.doc.close()

    def __enter__(self) -> "Document":
        return self

    def __exit__(self, *exc) -> None:
        self.close()
