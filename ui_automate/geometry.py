"""Rectangles in global screen points (origin at the top-left of the main display).

Accessibility positions, window-list bounds and mouse events all use this
coordinate space, so a point computed here can be clicked directly.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def area(self) -> float:
        return max(self.w, 0) * max(self.h, 0)

    @property
    def center(self) -> tuple[float, float]:
        return (self.x + self.w / 2, self.y + self.h / 2)

    def intersect(self, other: Rect) -> Rect | None:
        x1, y1 = max(self.x, other.x), max(self.y, other.y)
        x2 = min(self.x + self.w, other.x + other.w)
        y2 = min(self.y + self.h, other.y + other.h)
        if x2 <= x1 or y2 <= y1:
            return None
        return Rect(x1, y1, x2 - x1, y2 - y1)

    def contains_point(self, x: float, y: float) -> bool:
        return self.x <= x < self.x + self.w and self.y <= y < self.y + self.h

    def contains(self, other: Rect) -> bool:
        return (
            self.x <= other.x
            and self.y <= other.y
            and other.x + other.w <= self.x + self.w
            and other.y + other.h <= self.y + self.h
        )

    def iou(self, other: Rect) -> float:
        inter = self.intersect(other)
        if inter is None:
            return 0.0
        return inter.area / (self.area + other.area - inter.area)


def bounding_box(rects: list[Rect]) -> Rect:
    x1 = min(r.x for r in rects)
    y1 = min(r.y for r in rects)
    x2 = max(r.x + r.w for r in rects)
    y2 = max(r.y + r.h for r in rects)
    return Rect(x1, y1, x2 - x1, y2 - y1)


def best_match(rect: Rect, candidates: list[Rect], min_iou: float = 0.9) -> int | None:
    """Index of the candidate that overlaps `rect` most, if it overlaps enough."""
    best, best_iou = None, min_iou
    for i, c in enumerate(candidates):
        score = rect.iou(c)
        if score >= best_iou:
            best, best_iou = i, score
    return best


# Where to try clicking inside a rect: centre first, then a 3x3 grid.
_SAMPLES = [
    (0.5, 0.5),
    (0.25, 0.5), (0.75, 0.5), (0.5, 0.25), (0.5, 0.75),
    (0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75),
]


class Occluder:
    """The rectangles stacked on top of the window being scanned."""

    def __init__(self, above: list[Rect] | None = None):
        self.above = list(above or [])

    def hides(self, rect: Rect) -> bool:
        """True when a single window above covers `rect` completely."""
        return any(a.contains(rect) for a in self.above)

    def click_point(self, rect: Rect) -> tuple[float, float] | None:
        """The centre of `rect` if it's uncovered, else another uncovered point, else None."""
        for fx, fy in _SAMPLES:
            p = (rect.x + rect.w * fx, rect.y + rect.h * fy)
            if not any(a.contains_point(*p) for a in self.above):
                return p
        return None
