# magic-pdf

Semi-interactive CLI to **edit numbers in arbitrary PDFs** — vector (real text)
*and* flattened/scanned images — at **near-invisible** fidelity: the replacement
reuses the same font, colour and size, and the background (gradients, patterns,
photos) is preserved.

It detects every number, shows you a visual **HTML contact sheet**, lets you pick
which to change and type new values in the terminal, previews a **before/after**
dry-run, then writes a **new** PDF (the input is never overwritten).

> **Scope.** "Near-invisible" means *visually* indistinguishable, **not**
> forensically undetectable — we don't re-match sensor/JPEG-noise statistics, so
> a forgery detector can still flag an edit. Intended for legitimate document
> correction/redaction on your own files.

## How it works

Each detected number is routed **per candidate** (never per page) to one of two
pipelines, based on whether its text is *painted* or *invisible* (render mode /
`char_flags` / opacity) — not on the font name:

| | Vector (route A) | Raster (route B) |
|---|---|---|
| Locate | `rawdict` per-glyph boxes, font, size, colour | OCR char boxes + projection refinement |
| Erase | text-only redaction (`fill=False`, images/line-art preserved) | dilate mask → tiered inpaint (Tier 0 plane+grain / Tier 1 `cv2.inpaint`) |
| Re-draw | reinsert with a font cascade (embedded subset → matched full font → base-14), width-preserved | **donor stamping**: reuse the real pixels of the same digit found elsewhere |
| Re-embed | in place | patch native-resolution region → `replace_image` (shared-xref guarded) |

**Donor stamping** is the key trick: for raster digits we crop the actual
rendered pixels of the digits we need from elsewhere on the page, so font match
is automatic and background-agnostic.

## Install

Requires Python ≥ 3.11. Using [uv](https://docs.astral.sh/uv/):

```bash
uv venv --python 3.11 .venv
uv pip install --python .venv -e ".[dev]"
```

**Tesseract (optional, for raster/scanned PDFs).** The vector pipeline works
without it; editing numbers baked into images needs Tesseract 5.x on your PATH:

```bash
brew install tesseract        # macOS (needs Homebrew)
# or: sudo apt install tesseract-ocr   (Debian/Ubuntu)
```

If Tesseract is absent, magic-pdf prints a note and edits vector numbers only.

## Usage

```bash
magic-pdf invoice.pdf                       # interactive: pick & type, confirm
magic-pdf invoice.pdf -o invoice.edited.pdf
magic-pdf invoice.pdf --edits edits.json --yes   # non-interactive replay
magic-pdf invoice.pdf --dump-edits edits.json    # save your selections for replay
magic-pdf invoice.pdf --no-open                  # don't auto-open the browser
magic-pdf media-kit.pdf --no-ocr                 # vector text only (skip OCR noise on vector PDFs)
```

Candidate ids are assigned in reading order. When Tesseract is installed, OCR
also detects numbers baked into images; on a purely vector PDF that can add a
little OCR noise, so use `--no-ocr` there.

`edits.json` maps stable candidate id → new value: `{"1": "1212", "2": "4440999"}`.

### Try it on the bundled samples

```bash
.venv/bin/python tools/make_sample_pdfs.py        # writes tests/corpus/*.pdf
magic-pdf tests/corpus/textured_vector.pdf --no-open \
          --edits <(echo '{"1":"1212","2":"4440999"}') --yes -o out.pdf
```

## Layout

```
magic_pdf/
  models.py     Candidate / EditPlan / Route (stable ids)
  loader.py     PyMuPDF wrapper; rawdict span -> normalized SpanInfo
  classify.py   per-candidate VECTOR vs RASTER routing
  detect.py     find numbers (vector regex spans + OCR via localizer)
  ocr.py        Tesseract localizer (optional; graceful when absent)
  inpaint.py    tiered background reconstruction
  donor.py      donor-glyph matte + subpixel stamping
  edit/vector.py  redaction + reinsert
  edit/raster.py  erase -> inpaint -> donor-stamp -> replace_image
  apply.py      group edits by page/route and apply
  preview.py    PNG crops + HTML contact sheet
  review.py     Rich/questionary select & type loop
  writer.py     write new PDF + content-fingerprint helper
  cli.py        entrypoint wiring the whole flow
```

## v1 limitations / deferred

- Raster editing needs Tesseract; uses Tier 0/1 inpaint only (LaMa/Tier 2 for
  photographic/guilloché backgrounds is deferred — a GPU is available to enable
  it later).
- When an embedded subset font lacks a glyph for a new digit, magic-pdf falls
  back to a full version of the **same** typeface bundled in `magic_pdf/fonts/`
  (currently Montserrat + Archivo Black, OFL). For other families not bundled it
  falls back to base-14 (visibly different) — drop the matching `.ttf` into
  `magic_pdf/fonts/` to extend coverage.
- Images shared across multiple placements are skipped for safety.
- Forensic-grade undetectability is explicitly out of scope.

## Tests

```bash
.venv/bin/python -m pytest -q
```
