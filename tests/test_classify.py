import pytest

from magic_pdf.classify import (
    SpanInfo,
    classify,
    is_glyphless_font_name,
    is_invisible,
)
from magic_pdf.models import Route


def painted_span(**overrides) -> SpanInfo:
    base = dict(is_filled=True, is_stroked=False, fill_opacity=1.0, has_glyphs=True, font_name="Helvetica")
    base.update(overrides)
    return SpanInfo(**base)


# --- is_invisible ---------------------------------------------------------

def test_invisible_when_render_mode_3():
    assert is_invisible(painted_span(render_mode=3)) is True


def test_invisible_when_neither_filled_nor_stroked():
    assert is_invisible(painted_span(is_filled=False, is_stroked=False)) is True


def test_invisible_when_fill_opacity_zero():
    assert is_invisible(painted_span(fill_opacity=0.0)) is True


def test_visible_when_filled_and_opaque():
    assert is_invisible(painted_span(is_filled=True, fill_opacity=1.0)) is False


def test_visible_when_only_stroked():
    assert is_invisible(painted_span(is_filled=False, is_stroked=True)) is False


# --- classify -------------------------------------------------------------

def test_no_covering_span_routes_raster():
    # digits inside an image block, no painted text span over them
    assert classify(None) is Route.RASTER


def test_painted_span_with_glyphs_routes_vector():
    assert classify(painted_span()) is Route.VECTOR


def test_invisible_span_routes_raster_even_with_real_embedded_font():
    # the corrected rule: Adobe/ABBYY write invisible OCR layers with REAL fonts
    # (render mode 3). Font name must NOT win — invisibility routes it to RASTER.
    span = painted_span(render_mode=3, has_glyphs=True, font_name="Arial")
    assert classify(span) is Route.RASTER


def test_painted_span_without_extractable_glyphs_routes_raster():
    # painted but no usable glyph outlines (e.g. Type-3) -> handle as image overlay
    assert classify(painted_span(has_glyphs=False)) is Route.RASTER


# --- glyphless font-name helper (weak corroborating prior only) -----------

@pytest.mark.parametrize(
    "name,expected",
    [
        ("GlyphLessFont", True),
        ("glyphlessfont", True),
        ("ABCDEF+GlyphLessFont", True),  # tolerate the subset prefix
        ("Arial", False),
        ("ABCDEF+Helvetica", False),
        ("", False),
    ],
)
def test_is_glyphless_font_name(name, expected):
    assert is_glyphless_font_name(name) is expected
