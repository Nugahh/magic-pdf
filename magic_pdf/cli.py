"""magic-pdf command-line entrypoint.

Flow:  detect → HTML contact sheet → select & type (or --edits replay)
       → before/after dry-run sheet → confirm → write a NEW pdf.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import webbrowser
from pathlib import Path
from typing import Dict, Optional

from rich.console import Console

from .apply import apply_edits
from .detect import detect
from .loader import Document
from .models import Candidate, EditPlan
from .preview import build_contact_sheet, render_all_crops, render_crop
from .review import interactive_review
from .writer import save

console = Console()


def _should_open(no_open: bool) -> bool:
    if no_open or os.environ.get("CI"):
        return False
    if sys.platform.startswith("linux") and not os.environ.get("DISPLAY"):
        return False
    return True


def _make_localizer():
    """Build an OCR localizer for raster pages, or None if Tesseract is absent."""
    try:
        from .ocr import TesseractLocalizer, tesseract_available

        if tesseract_available():
            return TesseractLocalizer()
    except Exception:
        pass
    return None


def _edit_document(input_path: str, id_to_new: Dict[int, str], localizer=None):
    """Open fresh, detect (deterministic ids), apply the mapping, return state."""
    from .edit.raster import RasterEditor

    doc = Document(input_path)
    plan = detect(doc, localizer=localizer)
    for sid, val in id_to_new.items():
        try:
            plan.get(int(sid)).set_new_value(str(val))
        except KeyError:
            console.print(f"[yellow]warning: no candidate #{sid}, skipped[/]")
    results = apply_edits(doc, plan, raster_editor=RasterEditor())
    return doc, plan, results


def _subplan(plan: EditPlan, ids) -> EditPlan:
    return EditPlan(candidates=[c for c in plan.candidates if c.id in ids])


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(prog="magic-pdf", description="Edit numbers in PDFs.")
    parser.add_argument("input", help="input PDF")
    parser.add_argument("-o", "--output", help="output PDF (default: <input>.edited.pdf)")
    parser.add_argument("--edits", help="JSON file mapping candidate id -> new value (replay)")
    parser.add_argument("--dump-edits", help="write the chosen id->value mapping to this JSON file")
    parser.add_argument("--no-open", action="store_true", help="never open a browser")
    parser.add_argument("--yes", action="store_true", help="skip the final confirmation prompt")
    parser.add_argument("--no-ocr", action="store_true",
                        help="vector text only; skip OCR of scanned/image numbers (avoids OCR noise on vector PDFs)")
    parser.add_argument("--dpi", type=int, default=220, help="preview crop DPI (default 220)")
    args = parser.parse_args(argv)

    input_path = args.input
    if not Path(input_path).is_file():
        console.print(f"[red]no such file: {input_path}[/]")
        return 2
    out_path = args.output or str(Path(input_path).with_suffix(".edited.pdf"))
    localizer = None if args.no_ocr else _make_localizer()
    if not args.no_ocr and localizer is None:
        console.print("[dim]note: Tesseract not available — raster/scanned numbers will be skipped.[/]")

    tmp = Path(tempfile.mkdtemp(prefix="magicpdf_"))

    # 1) detect + contact sheet
    doc = Document(input_path)
    plan = detect(doc, localizer=localizer)
    console.print(f"Detected [bold]{len(plan)}[/] number(s) in {input_path}")
    crops = render_all_crops(doc, plan, dpi=args.dpi)
    sheet = build_contact_sheet(plan, crops, str(tmp / "candidates.html"))
    console.print(f"Contact sheet: [cyan]{sheet}[/]")
    if _should_open(args.no_open):
        webbrowser.open(Path(sheet).as_uri())
    doc.close()

    # 2) gather edits
    if args.edits:
        raw = json.loads(Path(args.edits).read_text(encoding="utf-8"))
        id_to_new = {int(k): str(v) for k, v in raw.items()}
        for cid, val in id_to_new.items():
            console.print(f"  replay #{cid} → {val}")
    else:
        edited = interactive_review(plan, console)
        id_to_new = {c.id: c.new_value for c in edited}

    if not id_to_new:
        console.print("[yellow]No edits selected — nothing to do.[/]")
        return 0

    if args.dump_edits:
        Path(args.dump_edits).write_text(json.dumps({str(k): v for k, v in id_to_new.items()}, indent=2))
        console.print(f"Saved edit mapping: [cyan]{args.dump_edits}[/]")

    # 3) apply (on a fresh doc) + before/after dry-run sheet
    edoc, eplan, results = _edit_document(input_path, id_to_new, localizer)
    edited_ids = set(id_to_new)
    sub = _subplan(eplan, edited_ids)
    with Document(input_path) as orig:
        before = {c.id: render_crop(orig.doc, c, dpi=args.dpi) for c in sub.candidates}
    afters = {c.id: render_crop(edoc.doc, c, dpi=args.dpi) for c in sub.candidates}
    dry = build_contact_sheet(sub, before, str(tmp / "dry_run.html"),
                              title="magic-pdf — dry run (before → after)", afters=afters)
    console.print(f"Dry-run preview: [cyan]{dry}[/]")
    if _should_open(args.no_open):
        webbrowser.open(Path(dry).as_uri())

    # report per-candidate outcome
    ok = sum(r.ok for r in results)
    for r in results:
        if r.ok:
            console.print(f"  [green]✓[/] #{r.candidate.id} {r.candidate.text} → {r.candidate.new_value}")
        else:
            console.print(f"  [red]✗[/] #{r.candidate.id} {r.candidate.text}: {r.reason}")

    # 4) confirm + write
    if not args.yes:
        import questionary

        if not questionary.confirm(f"Write {ok} edit(s) to {out_path}?").ask():
            console.print("[yellow]Aborted; no file written.[/]")
            edoc.close()
            return 0
    save(edoc, out_path)
    edoc.close()
    console.print(f"[bold green]Wrote {out_path}[/] ({ok} edit(s) applied)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
