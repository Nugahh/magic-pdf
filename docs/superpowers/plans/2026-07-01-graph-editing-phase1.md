# Graph Editing — Phase 1 Implementation Plan (bars + gauges)

> **For agentic workers:** implement task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> **Workflow note (user preference):** build directly; keep verification tests green; verify by running real artifacts (synthetic charts with known data), not strict red-green-first ceremony. Do not re-propose strict TDD.

**Goal:** From a PDF containing a **vector bar chart or gauge**, detect it, extract its data reliably (tiers A+B cross-validated), let the user edit the values, and reproduce the chart **surgically** (resize the existing bars in place) into a new PDF.

**Architecture:** New package `magic_pdf/graph/`. Detection classifies vector charts from `page.get_drawings()`. Two deterministic extraction tiers — **A (read data labels)** and **B (measure bar geometry + calibrate the value axis)** — run independently and are **cross-validated** per value (agreement → verified). Reproduction is **surgical**: recompute each bar rectangle's height from the new value and the axis calibration, rewrite the same shape (same colour/x), and update its label via the existing number-edit path. No regeneration in Phase 1.

**Tech Stack:** Python 3.11, PyMuPDF (`fitz`), NumPy, existing magic-pdf modules (`detect`, `edit/vector`, `writer`), matplotlib (test fixtures only).

## Global Constraints

- Python `>=3.11`; run everything via the project venv: `.venv/bin/python`, `.venv/bin/pytest`.
- Reuse existing modules; do not duplicate number detection or vector editing.
- Output is always a NEW pdf; never overwrite the input.
- Coordinates: PDF points, y increases downward (PyMuPDF convention). Bar "height" in value-space is derived via axis calibration, not raw pixels.
- Every value carries provenance (`set[str]` of tier names) and `confidence: float` in `[0,1]`; a value with a single tier or tier-disagreement is `verified=False`.
- matplotlib is a **test/dev dependency only** (used to synthesize fixtures), not a runtime dependency of the graph core in Phase 1.

---

## File Structure

- `magic_pdf/graph/__init__.py` — package marker + public exports.
- `magic_pdf/graph/model.py` — `ChartType`, `ChartValue`, `Bar`, `ChartRegion`, `ChartData`.
- `magic_pdf/graph/detect.py` — `detect_charts(page) -> list[ChartRegion]` (bars/gauges from drawings).
- `magic_pdf/graph/tiers/__init__.py`
- `magic_pdf/graph/tiers/labels.py` — tier A: `extract_labels(region, page) -> ChartData | None`.
- `magic_pdf/graph/tiers/geometry.py` — tier B: `extract_geometry(region, page) -> ChartData | None` + axis calibration.
- `magic_pdf/graph/validate.py` — `cross_check(candidates) -> ChartData` + type plausibility.
- `magic_pdf/graph/extract.py` — `extract(region, page) -> ChartData` (runs A+B, calls cross_check).
- `magic_pdf/graph/reproduce/__init__.py`
- `magic_pdf/graph/reproduce/surgical.py` — `apply_chart_edits(page, data) -> list[EditResult]`.
- `tools/make_sample_charts.py` — synthesize bar/gauge PDFs with known data (fixtures).
- `tests/test_graph_model.py`, `tests/test_graph_detect.py`, `tests/test_graph_geometry.py`, `tests/test_graph_validate.py`, `tests/test_graph_surgical.py`, `tests/test_graph_end_to_end.py`.

---

## Task 1: Data model (`graph/model.py`)

**Files:**
- Create: `magic_pdf/graph/__init__.py`, `magic_pdf/graph/model.py`
- Test: `tests/test_graph_model.py`

**Interfaces:**
- Produces:
  - `class ChartType(Enum)`: `BAR`, `GAUGE`, `UNKNOWN` (Phase 2 adds `PIE`, `LINE`).
  - `@dataclass ChartValue{ value: float; provenance: set[str]; confidence: float; verified: bool = False }`
  - `@dataclass Bar{ index: int; rect: tuple[float,float,float,float]; color: tuple; baseline_y: float; category: str = "" }`
  - `@dataclass ChartRegion{ page: int; bbox: tuple; chart_type: ChartType; bars: list[Bar]; type_confidence: float }`
  - `@dataclass ChartData{ chart_type: ChartType; categories: list[str]; values: list[ChartValue]; axis: Optional[tuple[float,float]]; region: ChartRegion }` where `axis=(value_at_baseline, value_per_point)`.

- [ ] **Step 1: Implement the dataclasses** in `magic_pdf/graph/model.py` exactly as the Interfaces block above (use `from __future__ import annotations`, `dataclasses.dataclass/field`, `enum.Enum`, `typing.Optional`). `__init__.py` re-exports all names.

- [ ] **Step 2: Write a verification test** `tests/test_graph_model.py`:

```python
from magic_pdf.graph.model import ChartType, ChartValue, Bar, ChartRegion, ChartData

def test_chart_value_defaults_unverified():
    v = ChartValue(value=80.0, provenance={"A"}, confidence=0.5)
    assert v.verified is False and v.provenance == {"A"}

def test_chartdata_holds_values_and_axis():
    r = ChartRegion(page=0, bbox=(0,0,10,10), chart_type=ChartType.BAR, bars=[], type_confidence=1.0)
    d = ChartData(chart_type=ChartType.BAR, categories=["a"], values=[ChartValue(1.0,{"B"},0.9)], axis=(0.0,2.0), region=r)
    assert d.axis == (0.0, 2.0) and d.values[0].value == 1.0
```

- [ ] **Step 3: Run and confirm green**

Run: `.venv/bin/python -m pytest tests/test_graph_model.py -q`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add magic_pdf/graph/__init__.py magic_pdf/graph/model.py tests/test_graph_model.py
git commit -m "feat(graph): data model for chart regions and values"
```

---

## Task 2: Synthetic chart fixtures (`tools/make_sample_charts.py`)

Verification for every later task depends on PDFs whose data we KNOW. matplotlib
draws vector bars into a PDF; the known data is written to a sidecar JSON.

**Files:**
- Create: `tools/make_sample_charts.py`
- Test: `tests/test_graph_detect.py` (uses the generated fixture; created in Task 3)

**Interfaces:**
- Produces: `make_bar_chart(path_pdf, values, categories, ymax) -> None` and `make_gauge(path_pdf, percent) -> None`, plus each writes `<path_pdf>.json` with `{"type","values","categories","ymax"}`.

- [ ] **Step 1: Implement** `tools/make_sample_charts.py`:

```python
"""Generate vector bar/gauge PDFs with KNOWN data for tests."""
import json, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

def make_bar_chart(path_pdf, values, categories, ymax):
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.bar(categories, values, color="#4C72B0")
    ax.set_ylim(0, ymax)
    fig.savefig(path_pdf)          # vector PDF (bars are vector paths)
    plt.close(fig)
    with open(f"{path_pdf}.json", "w") as f:
        json.dump({"type": "bar", "values": values, "categories": categories, "ymax": ymax}, f)

def make_gauge(path_pdf, percent):
    fig, ax = plt.subplots(figsize=(6, 1.2))
    ax.barh([0], [100], color="#DDDDDD")       # track
    ax.barh([0], [percent], color="#4C72B0")   # fill
    ax.set_xlim(0, 100); ax.axis("off")
    fig.savefig(path_pdf); plt.close(fig)
    with open(f"{path_pdf}.json", "w") as f:
        json.dump({"type": "gauge", "values": [percent], "categories": ["pct"], "ymax": 100}, f)

if __name__ == "__main__":
    import pathlib
    out = pathlib.Path("tests/corpus"); out.mkdir(parents=True, exist_ok=True)
    make_bar_chart(str(out / "bars.pdf"), [80, 30, 55, 90], ["A", "B", "C", "D"], 100)
    make_gauge(str(out / "gauge.pdf"), 42)
    print("wrote fixtures")
```

- [ ] **Step 2: Install matplotlib (dev) and generate fixtures**

Run:
```bash
~/.local/bin/uv pip install --python .venv matplotlib
.venv/bin/python tools/make_sample_charts.py
```
Expected: `tests/corpus/bars.pdf`, `tests/corpus/bars.pdf.json`, `tests/corpus/gauge.pdf` created.

- [ ] **Step 3: Sanity-inspect the drawings** (throwaway, confirms bars are vector rects):

Run:
```bash
.venv/bin/python -c "import fitz; d=fitz.open('tests/corpus/bars.pdf'); print(len(d[0].get_drawings()),'drawings')"
```
Expected: prints a nonzero count (bars present as vector paths). Note the shape of `get_drawings()[i]` (`items`, `rect`, `fill`) — Task 3 relies on these fields.

- [ ] **Step 4: Add matplotlib to dev extras** in `pyproject.toml` under `[project.optional-dependencies] dev` (append `"matplotlib>=3.8"`).

- [ ] **Step 5: Commit**

```bash
git add tools/make_sample_charts.py pyproject.toml tests/corpus/bars.pdf tests/corpus/bars.pdf.json tests/corpus/gauge.pdf tests/corpus/gauge.pdf.json
git commit -m "test(graph): synthetic bar/gauge fixtures with known data"
```

---

## Task 3: Chart detection (`graph/detect.py`)

**Files:**
- Create: `magic_pdf/graph/detect.py`
- Test: `tests/test_graph_detect.py`

**Interfaces:**
- Consumes: `page.get_drawings()` (list of dicts with `items`, `rect`, `fill`, `color`), `magic_pdf.loader.Page`.
- Produces: `detect_charts(page) -> list[ChartRegion]`.

**Algorithm (bars):** collect filled rectangles from `get_drawings()` (an item
`("re", rect)` OR a closed 4-segment path whose bounding box is `d["rect"]`).
Group rectangles that **share a baseline** (nearly-equal bottom `y1`, tolerance 1.5pt)
and have **similar width**; a group of ≥3 such rects → a `BAR` region.
`GAUGE`: exactly two overlapping horizontal rects (a short filled bar inside a
longer track) → one-value gauge. Each `Bar` records `rect`, `fill` colour,
`baseline_y`, and `index` left-to-right (by `rect.x0`). Region `bbox` = union.

- [ ] **Step 1: Implement `detect_charts`** with a helper `_filled_rects(drawings)` returning `[(rect, fill)]`, `_group_bars(rects)`, and gauge detection. Left-to-right order by `x0`; `baseline_y = max y1 in group`. Set `type_confidence` = 1.0 for a clean group, 0.6 for a 2-rect gauge.

- [ ] **Step 2: Write verification test** `tests/test_graph_detect.py`:

```python
import fitz
from magic_pdf.loader import Document
from magic_pdf.graph.detect import detect_charts
from magic_pdf.graph.model import ChartType

def test_detects_four_bars():
    with Document("tests/corpus/bars.pdf") as doc:
        regions = detect_charts(doc.pages_list()[0])
    bars = [r for r in regions if r.chart_type is ChartType.BAR]
    assert bars and len(bars[0].bars) == 4      # 4 known bars

def test_detects_gauge():
    with Document("tests/corpus/gauge.pdf") as doc:
        regions = detect_charts(doc.pages_list()[0])
    assert any(r.chart_type is ChartType.GAUGE for r in regions)
```

(If `Document` has no `pages_list()`, use the existing page-iteration API from `magic_pdf/loader.py` — adapt the accessor, keep the assertions.)

- [ ] **Step 3: Run and iterate against real drawings**

Run: `.venv/bin/python -m pytest tests/test_graph_detect.py -q`
Expected: PASS (4 bars, gauge found). If counts are off, print `get_drawings()` for the fixture and adjust the rectangle/grouping heuristic until the known bar count is recovered.

- [ ] **Step 4: Commit**

```bash
git add magic_pdf/graph/detect.py tests/test_graph_detect.py
git commit -m "feat(graph): detect vector bar and gauge regions"
```

---

## Task 4: Tier A — labels (`graph/tiers/labels.py`)

**Files:**
- Create: `magic_pdf/graph/tiers/__init__.py`, `magic_pdf/graph/tiers/labels.py`
- Test: folded into Task 6's cross-validation test.

**Interfaces:**
- Consumes: existing `magic_pdf.detect.detect_vector_candidates(page)` (returns `Candidate` with `.text`, `.bbox`), the `ChartRegion`.
- Produces: `extract_labels(region, page) -> ChartData | None`.

**Algorithm:** get number candidates on the page; keep those whose bbox centre is
near a bar (directly above/inside the bar's x-range, within the region bbox
expanded upward). Parse `text` to float (handle `,` decimal, `%`). Associate each
to its nearest bar by x; order by bar index. If every bar gets exactly one label
→ `ChartData` with `provenance={"A"}`, `confidence=0.9`, `axis=None`. Else return None.

- [ ] **Step 1: Implement `extract_labels`** (+ `_to_float(text)` handling `,`/`%`/spaces).

- [ ] **Step 2: Quick manual check**

Run:
```bash
.venv/bin/python -c "
from magic_pdf.loader import Document
from magic_pdf.graph.detect import detect_charts
from magic_pdf.graph.tiers.labels import extract_labels
with Document('tests/corpus/bars.pdf') as d:
    p=d.pages_list()[0]; r=[x for x in detect_charts(p) if x.bars][0]
    print(extract_labels(r,p))
"
```
Expected: a `ChartData` whose values match the label numbers on the fixture (matplotlib bars have no data labels by default → may be None; that's fine, tier B covers it — but if you added labels in the fixture, they appear here).

- [ ] **Step 3: Commit**

```bash
git add magic_pdf/graph/tiers/__init__.py magic_pdf/graph/tiers/labels.py
git commit -m "feat(graph): tier A label-based extraction"
```

---

## Task 5: Tier B — geometry + axis calibration (`graph/tiers/geometry.py`)

**Files:**
- Create: `magic_pdf/graph/tiers/geometry.py`
- Test: `tests/test_graph_geometry.py`

**Interfaces:**
- Consumes: `ChartRegion`, `page` (for axis tick text via `magic_pdf.detect.detect_vector_candidates`).
- Produces: `extract_geometry(region, page) -> ChartData | None`; helper `calibrate_axis(page, region) -> tuple[float,float] | None` returning `(value_at_baseline_y, value_per_pt)`.

**Algorithm (bars):**
1. **Calibrate:** find numeric tick labels to the LEFT of the region (x < region x0), read each `(number, y_center)`. Fit a line `value = a + b*(baseline_y - y)` via least squares over ticks → `(a_at_baseline, b_per_pt)`. Need ≥2 ticks; else None.
2. **Measure:** for each bar, `height_pt = baseline_y - rect.y0`; `value = b_per_pt * height_pt` (value at baseline is a=0 for a bar starting at axis origin; if baseline tick value ≠ 0, add it). `provenance={"B"}`, `confidence=0.8`, `axis=(a,b)`.
Gauge: value = `100 * filled_width / track_width` (no axis text needed).

- [ ] **Step 1: Implement `calibrate_axis` and `extract_geometry`** (least-squares via `numpy.polyfit(deg=1)`).

- [ ] **Step 2: Write verification test** `tests/test_graph_geometry.py`:

```python
import json
from magic_pdf.loader import Document
from magic_pdf.graph.detect import detect_charts
from magic_pdf.graph.tiers.geometry import extract_geometry
from magic_pdf.graph.model import ChartType

def test_bar_values_recovered_within_tolerance():
    known = json.load(open("tests/corpus/bars.pdf.json"))["values"]
    with Document("tests/corpus/bars.pdf") as d:
        p = d.pages_list()[0]
        region = [r for r in detect_charts(p) if r.chart_type is ChartType.BAR][0]
        data = extract_geometry(region, p)
    got = [v.value for v in data.values]
    for g, k in zip(got, known):
        assert abs(g - k) <= 0.03 * known and abs(g - k) <= 3  # within ~3% or 3 units
```

- [ ] **Step 3: Run and iterate**

Run: `.venv/bin/python -m pytest tests/test_graph_geometry.py -q`
Expected: PASS — recovered bar values match known `[80,30,55,90]` within tolerance. If off, print calibrated `(a,b)` and tick reads; fix axis-tick selection (exclude x-axis category labels; keep left-of-region numerics).

- [ ] **Step 4: Commit**

```bash
git add magic_pdf/graph/tiers/geometry.py tests/test_graph_geometry.py
git commit -m "feat(graph): tier B geometry extraction with axis calibration"
```

---

## Task 6: Cross-validation (`graph/validate.py`) + orchestrator (`graph/extract.py`)

**Files:**
- Create: `magic_pdf/graph/validate.py`, `magic_pdf/graph/extract.py`
- Test: `tests/test_graph_validate.py`

**Interfaces:**
- Produces:
  - `cross_check(candidates: list[ChartData]) -> ChartData` — merges per-index values across tiers.
  - `extract(region, page) -> ChartData` — runs `extract_labels` + `extract_geometry`, drops None, calls `cross_check`; if only one tier, returns it with `verified=False`.

**cross_check rule (per bar index):** collect the tier values present. If ≥2 agree
within `max(0.03*max_val, 1.0)` → `value = median(agreeing)`, `provenance = union`,
`confidence = 0.95`, `verified = True`. Else `value` from the highest-priority tier
(A>B), `verified = False`, `confidence = 0.5`. Type plausibility: for GAUGE clamp
`[0,100]`; return merged `ChartData` (axis from tier B if present).

- [ ] **Step 1: Implement `cross_check` and `extract`.**

- [ ] **Step 2: Write verification test** `tests/test_graph_validate.py`:

```python
from magic_pdf.graph.model import ChartType, ChartValue, ChartRegion, ChartData
from magic_pdf.graph.validate import cross_check

def _data(vals, tier):
    r = ChartRegion(0,(0,0,1,1),ChartType.BAR,[],1.0)
    return ChartData(ChartType.BAR, [], [ChartValue(v,{tier},0.8) for v in vals], None, r)

def test_agreement_marks_verified():
    merged = cross_check([_data([80,30],"A"), _data([81,30],"B")])
    assert merged.values[0].verified is True
    assert merged.values[0].provenance == {"A","B"}

def test_disagreement_marks_unverified():
    merged = cross_check([_data([80],"A"), _data([50],"B")])
    assert merged.values[0].verified is False
```

- [ ] **Step 3: Run and confirm green**

Run: `.venv/bin/python -m pytest tests/test_graph_validate.py -q`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add magic_pdf/graph/validate.py magic_pdf/graph/extract.py tests/test_graph_validate.py
git commit -m "feat(graph): cross-validation across tiers + extract orchestrator"
```

---

## Task 7: Surgical reproduction (`graph/reproduce/surgical.py`)

**Files:**
- Create: `magic_pdf/graph/reproduce/__init__.py`, `magic_pdf/graph/reproduce/surgical.py`
- Test: `tests/test_graph_surgical.py`

**Interfaces:**
- Consumes: `page` (fitz), `ChartData` (with `axis=(a,b)` and `region.bars`), the new values set on `ChartData.values[i].value`. Reuses `magic_pdf.edit.vector.EditResult`.
- Produces: `apply_chart_edits(page, data, new_values: list[float]) -> list[EditResult]`.

**Algorithm (bars):** for each bar `i`, new pixel height `h = new_value / b`
(inverse of tier-B calibration; for gauge, `filled_width = track_width * pct/100`).
New rect top `y0' = baseline_y - h` (x, width, colour unchanged). **Erase** the old
bar: redaction over old rect with `fill=False` won't remove a vector fill, so
instead **draw** the new bar: cover old bar area by re-drawing background then the
bar — simplest correct approach: `page.draw_rect(new_rect, color=None, fill=bar.color)`
after clearing the old rect via `page.add_redact_annot(old_rect); page.apply_redactions(graphics=fitz.PDF_REDACT_LINE_ART_REMOVE, images=NONE, text=NONE)` limited to the bar rect. Then redraw the bar with `page.draw_rect(fitz.Rect(new_rect), fill=bar.color, color=bar.color)`. Return one `EditResult` per bar.

- [ ] **Step 1: Implement `apply_chart_edits`.** Handle BAR and GAUGE. Keep bar `x0,x1` and colour; only the value-dimension changes.

- [ ] **Step 2: Write end-to-end-ish verification test** `tests/test_graph_surgical.py`:

```python
import json, fitz
from magic_pdf.loader import Document
from magic_pdf.graph.detect import detect_charts
from magic_pdf.graph.extract import extract
from magic_pdf.graph.reproduce.surgical import apply_chart_edits
from magic_pdf.graph.model import ChartType

def test_resize_bar_changes_geometry(tmp_path):
    out = str(tmp_path / "bars_edited.pdf")
    with Document("tests/corpus/bars.pdf") as d:
        p = d.pages_list()[0]
        region = [r for r in detect_charts(p) if r.chart_type is ChartType.BAR][0]
        data = extract(region, p)
        apply_chart_edits(p, data, [10, 10, 10, 10])   # flatten all bars to value 10
        d.doc.save(out)
    # re-extract from the edited pdf: values should now be ~10
    with Document(out) as d2:
        p2 = d2.pages_list()[0]
        region2 = [r for r in detect_charts(p2) if r.chart_type is ChartType.BAR][0]
        data2 = extract(region2, p2)
    for v in data2.values:
        assert abs(v.value - 10) <= 4
```

- [ ] **Step 3: Run, then visually confirm**

Run: `.venv/bin/python -m pytest tests/test_graph_surgical.py -q`
Then render for the eye:
```bash
.venv/bin/python -c "import fitz; d=fitz.open('tests/corpus/bars.pdf'); d[0].get_pixmap(dpi=120).save('/tmp/bars_before.png')"
```
Expected: test PASS; before/after render shows bars resized, axes/labels/colours intact.

- [ ] **Step 4: Commit**

```bash
git add magic_pdf/graph/reproduce/__init__.py magic_pdf/graph/reproduce/surgical.py tests/test_graph_surgical.py
git commit -m "feat(graph): surgical in-place bar/gauge resizing"
```

---

## Task 8: End-to-end round-trip + CLI hook

**Files:**
- Create: `tests/test_graph_end_to_end.py`
- Modify: `magic_pdf/cli.py` (add `--charts` flag: detect charts, print each chart's extracted values with verified/unverified flags, apply `--chart-edits JSON`, write new pdf).

**Interfaces:**
- Consumes: everything above; `magic_pdf.writer.save`.
- Produces: CLI path `magic-pdf <in.pdf> --charts --chart-edits edits.json -o out.pdf` where JSON is `{"0":[v0,v1,...]}` mapping chart-index → new values.

- [ ] **Step 1: Write the end-to-end test** `tests/test_graph_end_to_end.py`:

```python
import json
from magic_pdf.loader import Document
from magic_pdf.graph.detect import detect_charts
from magic_pdf.graph.extract import extract
from magic_pdf.graph.reproduce.surgical import apply_chart_edits

def test_full_roundtrip_recovers_new_values(tmp_path):
    out = str(tmp_path / "e2e.pdf")
    new = [20, 40, 60, 80]
    with Document("tests/corpus/bars.pdf") as d:
        p = d.pages_list()[0]
        region = [r for r in detect_charts(p) if r.bars][0]
        apply_chart_edits(p, extract(region, p), new)
        d.doc.save(out)
    with Document(out) as d2:
        p2 = d2.pages_list()[0]
        region2 = [r for r in detect_charts(p2) if r.bars][0]
        got = [v.value for v in extract(region2, p2).values]
    for g, k in zip(got, new):
        assert abs(g - k) <= 4
```

- [ ] **Step 2: Implement the `--charts` CLI branch** in `magic_pdf/cli.py`: when `args.charts`, run `detect_charts` per page, `extract` each, print a table (chart index, per-bar value, `[verified]`/`[?]`), read `--chart-edits` JSON, call `apply_chart_edits`, then `save`. Reuse `console`.

- [ ] **Step 3: Run the full graph suite + the whole suite**

Run:
```bash
.venv/bin/python -m pytest tests/ -q
```
Expected: all green (existing number tests + new graph tests).

- [ ] **Step 4: Real CLI smoke test**

Run:
```bash
printf '{"0":[20,40,60,80]}' > /tmp/ce.json
.venv/bin/magic-pdf tests/corpus/bars.pdf --charts --chart-edits /tmp/ce.json --yes --no-open -o /tmp/bars_cli.pdf
.venv/bin/python -c "import fitz; fitz.open('/tmp/bars_cli.pdf')[0].get_pixmap(dpi=120).save('/tmp/bars_cli.png')"
```
Expected: prints extracted values, writes `/tmp/bars_cli.pdf`; render shows resized bars.

- [ ] **Step 5: Commit**

```bash
git add tests/test_graph_end_to_end.py magic_pdf/cli.py
git commit -m "feat(graph): end-to-end bar-chart editing via --charts CLI"
```

---

## Self-Review (done)

- **Spec coverage (Phase 1):** detection (Task 3), tier A (Task 4), tier B + calibration (Task 5), cross-validation (Task 6), surgical reproduction (Task 7), CLI/round-trip (Task 8), fixtures/verification (Task 2). Pie/line, regenerate, ML/LLM tiers → Phases 2–3 (separate plans), per spec build order.
- **Placeholders:** none; each task has concrete code or an exact algorithm + verification command with expected output. Exploratory geometry (Tasks 3/5) is verified against known-data fixtures rather than asserted blind.
- **Type consistency:** `ChartData`, `ChartValue`, `ChartRegion`, `Bar`, `extract`, `extract_labels`, `extract_geometry`, `cross_check`, `apply_chart_edits`, `calibrate_axis` used consistently across tasks.

## Phase 2 / 3 (separate plans, not this document)

- **Phase 2:** pie/donut (arc-angle geometry, Σ≈100% validation) + line (vertex Y calibration) detection, extraction, surgical reproduction.
- **Phase 3:** `reproduce/regenerate.py` (matplotlib fallback for raster charts), tier C (`tiers/ml.py`, DePlot/UniChart, optional `[ml]` extra), tier D (`tiers/vision_llm.py`, Claude vision, optional `[vision]` extra), wired into the same cross-validation.
