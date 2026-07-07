"""Write the edited document to a NEW file and verify untouched content.

We never overwrite the input. ``garbage=0`` keeps the object structure close to
the original (no aggressive restructuring). The fingerprint helper lets callers
prove that images they did not touch were not transcoded — verified by content
hash (SHA of ``extract_image`` bytes), not by xref number.
"""

from __future__ import annotations

import hashlib
from typing import Dict

import fitz

from .loader import Document


def image_fingerprints(doc: "fitz.Document") -> Dict[int, str]:
    """SHA-256 of every image stream, keyed by xref (content identity)."""
    out: Dict[int, str] = {}
    for xref in range(1, doc.xref_length()):
        try:
            if doc.xref_get_key(xref, "Subtype")[1] != "/Image":
                continue
            img = doc.extract_image(xref)
        except Exception:
            continue
        if img and img.get("image"):
            out[xref] = hashlib.sha256(img["image"]).hexdigest()
    return out


def save(document: Document, out_path: str, garbage: int = 0, deflate: bool = True) -> str:
    """Save the (mutated) document to ``out_path``; returns the path."""
    document.doc.save(out_path, garbage=garbage, deflate=deflate)
    return out_path
