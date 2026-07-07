"""Core data model shared across the pipeline.

A ``Candidate`` is one detected number; an ``EditPlan`` is the batch of
candidates built at detect time, previewed, edited, and applied together.
Stable ids are assigned once (at detect time) and reused everywhere — the
HTML report, the terminal table, and the selection prompt all key on them,
which is what prevents index drift between surfaces.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Iterable, List, Optional, Tuple

BBox = Tuple[float, float, float, float]


class Route(Enum):
    """Which edit pipeline a candidate is routed to."""

    VECTOR = "vector"
    RASTER = "raster"


@dataclass
class Candidate:
    """A single detected number and its (optional) replacement."""

    id: int
    page: int
    bbox: BBox
    text: str
    route: Route
    confidence: float
    background_is_image: bool = False
    new_value: Optional[str] = None
    #: route-specific edit payload (font xref, per-char origins, image xref, ...)
    context: dict = field(default_factory=dict)

    @property
    def width(self) -> float:
        return self.bbox[2] - self.bbox[0]

    @property
    def height(self) -> float:
        return self.bbox[3] - self.bbox[1]

    @property
    def is_edited(self) -> bool:
        return self.new_value is not None

    def set_new_value(self, value: str) -> None:
        if not isinstance(value, str):
            raise TypeError(f"new_value must be str, got {type(value).__name__}")
        self.new_value = value


@dataclass
class EditPlan:
    """An ordered batch of candidates keyed by stable id."""

    candidates: List[Candidate] = field(default_factory=list)

    @classmethod
    def from_candidates(cls, candidates: Iterable[Candidate]) -> "EditPlan":
        """Build a plan, assigning stable 1-based ids in iteration order."""
        numbered: List[Candidate] = []
        for new_id, cand in enumerate(candidates, start=1):
            cand.id = new_id
            numbered.append(cand)
        return cls(candidates=numbered)

    def __len__(self) -> int:
        return len(self.candidates)

    def get(self, candidate_id: int) -> Candidate:
        for cand in self.candidates:
            if cand.id == candidate_id:
                return cand
        raise KeyError(candidate_id)

    def edited(self) -> List[Candidate]:
        return [c for c in self.candidates if c.is_edited]
