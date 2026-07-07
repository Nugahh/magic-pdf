"""Match a PDF span font name to a bundled full font file.

When an embedded *subset* font lacks a glyph for a new digit, we fall back to a
full version of the same typeface shipped in ``magic_pdf/fonts/`` (open-licensed
Google Fonts). Because it is the same family/weight, the result stays
near-invisible — unlike substituting a generic font.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional

import fitz

FONTS_DIR = Path(__file__).parent / "fonts"


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _strip_subset_prefix(name: str) -> str:
    # "ABCDEF+Montserrat-Thin" -> "Montserrat-Thin"
    if re.match(r"^[A-Z]{6}\+", name or ""):
        return name.split("+", 1)[1]
    return name or ""


@lru_cache(maxsize=1)
def _index() -> Dict[str, Path]:
    return {_norm(p.stem): p for p in FONTS_DIR.glob("*.ttf")}


def match_full_font_file(font_name: str) -> Optional[Path]:
    """Best bundled file for a span font name, or None."""
    name = _strip_subset_prefix(font_name)
    idx = _index()
    norm = _norm(name)
    if norm in idx:
        return idx[norm]
    # family fallback: e.g. "Montserrat-SemiBold" -> Montserrat-Regular -> any Montserrat
    family = _norm(re.split(r"[-_ ]", name)[0]) if name else ""
    if not family:
        return None
    if family + "regular" in idx:
        return idx[family + "regular"]
    for key, path in idx.items():
        if key.startswith(family):
            return path
    return None


@lru_cache(maxsize=16)
def match_full_font(font_name: str) -> Optional["fitz.Font"]:
    path = match_full_font_file(font_name)
    if not path:
        return None
    try:
        return fitz.Font(fontfile=str(path))
    except Exception:
        return None
