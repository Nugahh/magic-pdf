"""Render candidate crops and a self-contained HTML contact sheet.

The HTML sheet is the PRIMARY review surface: a terminal can't render the
near-invisible quality the user needs to judge. Crops are embedded as base64
PNG (capped); the same stable candidate ids used everywhere label each cell.
Detected strings are HTML-escaped (they can come from OCR).
"""

from __future__ import annotations

import base64
import html
from pathlib import Path
from typing import Dict, Optional

import fitz

from .loader import Document
from .models import Candidate, EditPlan

#: don't embed a single crop larger than this (browsers degrade on huge data URIs)
_MAX_EMBED_BYTES = 1_500_000


def render_crop(doc: "fitz.Document", cand: Candidate, dpi: int = 220, pad: float = 6.0) -> bytes:
    """Render a padded PNG crop around a candidate's bbox."""
    page = doc[cand.page]
    rect = fitz.Rect(cand.bbox) + (-pad, -pad, pad, pad)
    rect &= page.rect
    zoom = dpi / 72.0
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=rect)
    return pix.tobytes("png")


def render_all_crops(document: Document, plan: EditPlan, dpi: int = 220) -> Dict[int, bytes]:
    return {c.id: render_crop(document.doc, c, dpi=dpi) for c in plan.candidates}


def _img_tag(png: bytes) -> str:
    if len(png) > _MAX_EMBED_BYTES:
        return '<span class="toobig">[crop too large to embed]</span>'
    b64 = base64.b64encode(png).decode("ascii")
    return f'<img src="data:image/png;base64,{b64}" alt="crop">'


def build_contact_sheet(
    plan: EditPlan,
    crops: Dict[int, bytes],
    out_path: str,
    title: str = "magic-pdf — candidates",
    afters: Optional[Dict[int, bytes]] = None,
) -> str:
    """Write a numbered HTML grid. If ``afters`` is given, show before/after."""
    cells = []
    for c in plan.candidates:
        before = _img_tag(crops.get(c.id, b""))
        after_html = ""
        if afters is not None and c.id in afters:
            new_label = html.escape(c.new_value or "")
            after_html = (
                f'<div class="after"><div class="lbl">→ {new_label}</div>{_img_tag(afters[c.id])}</div>'
            )
        cells.append(
            f"""
        <div class="cell">
          <div class="hdr"><span class="id">#{c.id}</span>
            <span class="route {c.route.value}">{c.route.value}</span>
            <span class="conf">conf {c.confidence:.2f}</span>
            <span class="pg">p{c.page + 1}</span></div>
          <div class="val">{html.escape(c.text)}</div>
          <div class="before">{before}</div>
          {after_html}
        </div>"""
        )
    doc = f"""<!doctype html><html><head><meta charset="utf-8">
<title>{html.escape(title)}</title>
<style>
 body{{font:14px/1.4 -apple-system,Segoe UI,Roboto,sans-serif;margin:20px;background:#111;color:#eee}}
 h1{{font-size:18px}}
 .grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:14px}}
 .cell{{background:#1c1c1c;border:1px solid #333;border-radius:8px;padding:10px}}
 .hdr{{display:flex;gap:8px;align-items:center;font-size:12px;color:#aaa;flex-wrap:wrap}}
 .id{{font-weight:700;color:#fff}}
 .route{{padding:1px 6px;border-radius:4px;font-size:11px}}
 .route.vector{{background:#1e3a5f}} .route.raster{{background:#5f3a1e}}
 .val{{font-size:20px;font-weight:700;margin:6px 0}}
 img{{max-width:100%;background:#000;border-radius:4px;display:block}}
 .after{{margin-top:8px;border-top:1px dashed #444;padding-top:8px}}
 .after .lbl{{color:#7fd}}
 .toobig{{color:#f88;font-size:12px}}
</style></head><body>
<h1>{html.escape(title)} — {len(plan)} candidate(s)</h1>
<div class="grid">{''.join(cells)}</div>
</body></html>"""
    Path(out_path).write_text(doc, encoding="utf-8")
    return out_path
