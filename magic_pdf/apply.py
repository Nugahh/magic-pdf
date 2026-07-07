"""Apply the selected edits, grouped by page and routed by pipeline."""

from __future__ import annotations

from collections import defaultdict
from typing import List, Optional

from .edit import vector as vector_edit
from .edit.vector import EditResult
from .loader import Document
from .models import EditPlan, Route


def apply_edits(
    document: Document,
    plan: EditPlan,
    raster_editor=None,
) -> List[EditResult]:
    """Apply every edited candidate. Returns a per-candidate result list.

    Vector edits run as a per-page batch (redaction is page-level). Raster
    edits are delegated to ``raster_editor`` when provided; otherwise each
    raster candidate is reported as unavailable rather than silently skipped.
    """
    results: List[EditResult] = []
    by_page = defaultdict(lambda: {"vector": [], "raster": []})
    for cand in plan.edited():
        key = "vector" if cand.route is Route.VECTOR else "raster"
        by_page[cand.page][key].append(cand)

    for page_index in sorted(by_page):
        groups = by_page[page_index]
        page = document.doc[page_index]
        results.extend(vector_edit.apply_page_vector_edits(page, groups["vector"]))
        if groups["raster"]:
            if raster_editor is None:
                for cand in groups["raster"]:
                    results.append(
                        EditResult(cand, ok=False, reason="raster editing unavailable (no OCR/raster editor)")
                    )
            else:
                results.extend(raster_editor.apply_page_raster_edits(page, groups["raster"]))
    return results
