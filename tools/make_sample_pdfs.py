"""Generate sample PDFs for development and end-to-end verification.

Run: ``.venv/bin/python tools/make_sample_pdfs.py [out_dir]``
Default out_dir is ``tests/corpus``.

Samples:
  - simple_vector.pdf    plain background, base-14 font, several numbers
  - textured_vector.pdf  numbers drawn over a colored gradient background
                         (exercises "redaction must preserve the background")
"""

from __future__ import annotations

import sys
from pathlib import Path

import fitz


def make_simple_vector(path: Path) -> None:
    doc = fitz.open()
    page = doc.new_page(width=400, height=300)
    page.insert_text((50, 80), "Invoice total: 1234.56", fontsize=18, fontname="helv")
    page.insert_text((50, 130), "Order #00042", fontsize=18, fontname="helv")
    page.insert_text((50, 180), "Year 2026", fontsize=18, fontname="helv")
    doc.save(path)
    doc.close()


def make_textured_vector(path: Path) -> None:
    doc = fitz.open()
    page = doc.new_page(width=400, height=300)
    # Paint a vertical gradient background as many thin colored rectangles.
    steps = 60
    for i in range(steps):
        y0 = 300 * i / steps
        y1 = 300 * (i + 1) / steps
        t = i / steps
        color = (0.2 + 0.6 * t, 0.3, 0.9 - 0.6 * t)
        page.draw_rect(fitz.Rect(0, y0, 400, y1), color=None, fill=color)
    # White-ish numbers on top of the gradient.
    page.insert_text((40, 90), "Balance: 9876", fontsize=22, fontname="helv",
                     color=(1, 1, 1))
    page.insert_text((40, 160), "Ref 5550123", fontsize=22, fontname="helv",
                     color=(1, 1, 1))
    doc.save(path)
    doc.close()


def main() -> None:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("tests/corpus")
    out_dir.mkdir(parents=True, exist_ok=True)
    make_simple_vector(out_dir / "simple_vector.pdf")
    make_textured_vector(out_dir / "textured_vector.pdf")
    print(f"wrote samples to {out_dir}/")


if __name__ == "__main__":
    main()
