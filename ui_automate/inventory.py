"""Walk an accessibility tree and turn it into a numbered list of visible elements.

This module is pure logic. The tree is read through a `read(node) -> dict`
function that returns a node's attributes (AXRole, AXTitle, AXPosition,
AXChildren, ...), so tests can pass plain dicts instead of live macOS elements.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .geometry import Occluder, Rect, bounding_box

CONTROL_ROLES = frozenset({
    "AXButton", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXMenuButton",
    "AXComboBox", "AXTextField", "AXTextArea", "AXSlider", "AXLink", "AXMenuItem",
    "AXMenuBarItem", "AXDisclosureTriangle", "AXIncrementor", "AXColorWell",
    "AXDockItem", "AXRow",
})
TEXT_ROLES = frozenset({"AXStaticText", "AXHeading", "AXImage"})
FIELD_ROLES = frozenset({"AXTextField", "AXTextArea", "AXComboBox"})

# Elements whose own label usually lives in child text; that text is folded
# into their label instead of being listed again as separate lines.
ABSORBS_TEXT = CONTROL_ROLES | {"AXHeading"}

# Children are clipped to these (the visible viewport of scrolled content).
CLIP_ROLES = frozenset({"AXScrollArea"})

ROLE_NAMES = {
    "AXButton": "button", "AXCheckBox": "checkbox", "AXRadioButton": "radio button",
    "AXPopUpButton": "pop-up menu", "AXMenuButton": "menu button",
    "AXComboBox": "combo box", "AXTextField": "text field", "AXTextArea": "text area",
    "AXSlider": "slider", "AXLink": "link", "AXMenuItem": "menu item",
    "AXMenuBarItem": "menu", "AXDisclosureTriangle": "disclosure triangle",
    "AXIncrementor": "stepper", "AXColorWell": "color well", "AXDockItem": "dock item",
    "AXRow": "row", "AXStaticText": "text", "AXHeading": "heading", "AXImage": "image",
}
SUBROLE_NAMES = {
    "AXSearchField": "search field", "AXSecureTextField": "password field",
    "AXTabButton": "tab", "AXSwitch": "switch", "AXToggle": "toggle",
    "AXCloseButton": "close button", "AXMinimizeButton": "minimize button",
    "AXFullScreenButton": "full screen button", "AXZoomButton": "zoom button",
}

MAX_DEPTH = 100
MIN_SIZE = 2  # points; anything thinner isn't really on screen
LABEL_LIMIT = 100
TEXT_LIMIT = 200
VALUE_LIMIT = 60


@dataclass
class Element:
    kind: str  # "control" or "text"
    role: str  # friendly name, e.g. "button"
    label: str
    value: str | None
    states: list[str]
    rect: Rect  # the visible part, in screen points
    point: tuple[float, float]  # where to click
    section: str
    app: str
    pid: int
    window: str | None
    ax_role: str
    id: int = 0
    ref: Any = field(default=None, repr=False, compare=False)  # live element, for acting later

    def describe(self) -> str:
        parts = [f"[{self.id}] {self.role}"]
        if self.label:
            parts.append(_quote(self.label))
        if self.value:
            parts.append(f"= {_quote(self.value)}")
        if self.states:
            parts.append(f"({', '.join(self.states)})")
        parts.append(f"@ ({round(self.point[0])}, {round(self.point[1])})")
        return " ".join(parts)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "kind": self.kind, "role": self.role, "label": self.label,
            "value": self.value, "states": self.states,
            "point": [round(self.point[0]), round(self.point[1])],
            "rect": [round(v) for v in (self.rect.x, self.rect.y, self.rect.w, self.rect.h)],
            "app": self.app, "pid": self.pid, "window": self.window,
            "section": self.section, "ax_role": self.ax_role,
        }


@dataclass
class Section:
    """Where a subtree lives: which app/window it belongs to and what covers it."""
    title: str
    app: str
    pid: int
    window: str | None = None
    occluder: Occluder = field(default_factory=Occluder)


@dataclass
class Scan:
    elements: list[Element]
    screen: Rect
    seconds: float
    truncated: bool = False
    notes: list[str] = field(default_factory=list)

    def get(self, element_id: int) -> Element | None:
        if 1 <= element_id <= len(self.elements):
            return self.elements[element_id - 1]
        return None

    def find(self, text: str, pid: int | None = None) -> Element | None:
        """Best label match for `text`: exact, then first word(s), then anywhere. Controls win ties."""
        q = " ".join(text.lower().split())
        elements = [el for el in self.elements if pid is None or el.pid == pid]
        for matches in (
            lambda label: label == q,
            lambda label: label.startswith(q + " "),
            lambda label: q in label,
        ):
            found = [el for el in elements if matches(el.label.lower())]
            if found:
                return min(found, key=lambda el: el.kind != "control")
        return None

    def to_text(self) -> str:
        head = (f"Screen {round(self.screen.w)}x{round(self.screen.h)} · "
                f"{len(self.elements)} elements · {self.seconds:.2f}s")
        if self.truncated:
            head += " · truncated (raise --max or --timeout for more)"
        lines = [head] + [f"Note: {n}" for n in self.notes]
        section = None
        for el in self.elements:
            if el.section != section:
                section = el.section
                lines += ["", section]
            lines.append("  " + el.describe())
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {
            "screen": [round(v) for v in (self.screen.x, self.screen.y, self.screen.w, self.screen.h)],
            "seconds": round(self.seconds, 3),
            "truncated": self.truncated,
            "notes": self.notes,
            "elements": [el.to_dict() for el in self.elements],
        }


class Walker:
    """Collects visible elements from one or more subtrees, in reading order."""

    def __init__(
        self,
        read: Callable[[Any], dict],
        *,
        include_text: bool = True,
        max_elements: int = 400,
        deadline: float | None = None,
    ):
        self.read = read
        self.include_text = include_text
        self.max_elements = max_elements
        self.deadline = deadline
        self.nodes = 0
        self.truncated = False
        self._found: list[Element] = []

    def walk(self, node: Any, clip: Rect, section: Section) -> None:
        self._visit(node, clip, section, depth=0)

    def finish(self) -> list[Element]:
        """Rejoin text split into runs (bold, code, ...), drop empty text, number from 1."""
        kept: list[Element] = []
        for el in self._found:
            if el.kind == "text" and not el.label:
                continue
            prev = kept[-1] if kept else None
            if prev is not None and _continues(prev, el):
                if len(prev.label) < TEXT_LIMIT:
                    prev.label = _trim(_join_text(prev.label, el.label), TEXT_LIMIT)
                prev.rect = bounding_box([prev.rect, el.rect])
                continue
            kept.append(el)
        for i, el in enumerate(kept, 1):
            el.id = i
        return kept

    def _out_of_budget(self) -> bool:
        if len(self._found) >= self.max_elements or (
            self.deadline is not None and time.monotonic() > self.deadline
        ):
            self.truncated = True
        return self.truncated

    def _lists(self, kind: str, role: str, a: dict, in_control: bool, in_row: bool) -> bool:
        if kind == "text":
            return self.include_text and not in_control
        # In native lists (Finder, Mail) a row's text fields are only its labels,
        # and clicking one can start renaming the file.
        return not (in_row and role == "AXTextField" and a.get("AXFocused") is not True)

    def _visit(
        self, node: Any, clip: Rect, section: Section, depth: int,
        in_control: bool = False, in_web: bool = False, in_row: bool = False,
    ) -> str:
        """Visit a node; returns its text so a parent control can use it as a label."""
        if depth > MAX_DEPTH or self._out_of_budget():
            return ""
        self.nodes += 1
        a = self.read(node)
        role = _str(a.get("AXRole"))
        rect = _rect(a)
        in_web = in_web or role == "AXWebArea"

        visible = None
        if rect is not None and rect.area > 0:
            visible = rect.intersect(clip)
            # Off-screen, scrolled out of view, or under another window: skip the subtree.
            # Chromium squashes scrolled-away elements into a 1pt strip at the edge of
            # their scroller, so slivers count as out of view too.
            if (visible is None or visible.w < MIN_SIZE or visible.h < MIN_SIZE
                    or section.occluder.hides(visible)):
                return ""
            if role in CLIP_ROLES:
                clip = visible

        element = None
        kind = _kind(role, a)
        if visible is not None and kind and self._lists(kind, role, a, in_control, in_row):
            point = section.occluder.click_point(visible)
            if point is not None:
                element = _make_element(kind, role, a, visible, point, section, node)
                self._found.append(element)

        own_text = _own_text(role, a)
        if not _should_descend(role, a, rect):
            return own_text

        child_in_control = in_control or role in ABSORBS_TEXT
        child_in_row = in_row or (role == "AXRow" and not in_web)
        first_nested = len(self._found)
        texts = []
        for child in a.get("AXChildren") or ():
            text = self._visit(child, clip, section, depth + 1, child_in_control, in_web, child_in_row)
            if text and (not texts or texts[-1] != text):
                texts.append(text)
        child_text = _clean(" ".join(texts))

        if element is not None:
            if not element.label and child_text:
                element.label = _trim(child_text, _limit(element.kind))
            # A switch or button inside a row is named by the row, as VoiceOver reads it.
            if role == "AXRow" and element.label:
                for nested in self._found[first_nested:]:
                    if nested.kind == "control" and not nested.label:
                        nested.label = element.label
        return own_text or child_text


def _kind(role: str, a: dict) -> str | None:
    if role in CONTROL_ROLES:
        return "control"
    if role == "AXImage":
        return "text" if _first(a, "AXTitle", "AXDescription") else None
    if role in TEXT_ROLES:
        return "text"
    return None


def _should_descend(role: str, a: dict, rect: Rect | None) -> bool:
    if role == "AXMenuBarItem":  # closed menus still have their items in the tree
        return a.get("AXSelected") is True
    if role == "AXMenu":  # a menu that's open has a real frame
        return rect is not None and rect.area > 0
    return True


def _make_element(kind, role, a, visible, point, section, node) -> Element:
    subrole = _str(a.get("AXSubrole"))
    return Element(
        kind=kind,
        role=SUBROLE_NAMES.get(subrole) or ROLE_NAMES.get(role)
        or _str(a.get("AXRoleDescription")) or role.removeprefix("AX").lower(),
        label=_trim(_label(role, a), _limit(kind)),
        value=_value(role, subrole, a),
        states=_states(role, subrole, a),
        rect=visible,
        point=point,
        section=section.title,
        app=section.app,
        pid=section.pid,
        window=section.window,
        ax_role=role,
        ref=node,
    )


def _continues(prev: Element, el: Element) -> bool:
    """Whether `el` carries on the same line of text as `prev`."""
    return (
        prev.ax_role == el.ax_role == "AXStaticText"
        and prev.section == el.section
        and el.rect.y < prev.rect.y + prev.rect.h  # overlaps vertically
        and el.rect.y + el.rect.h > prev.rect.y
        and el.rect.x <= prev.rect.x + prev.rect.w + 24  # not a separate column
    )


_NO_SPACE_BEFORE = tuple(",.;:!?)]}%'’”")
_NO_SPACE_AFTER = tuple("([{“‘/")


def _join_text(a: str, b: str) -> str:
    if b.startswith(_NO_SPACE_BEFORE) or a.endswith(_NO_SPACE_AFTER):
        return a + b
    return f"{a} {b}"


def _limit(kind: str) -> int:
    return TEXT_LIMIT if kind == "text" else LABEL_LIMIT


def _label(role: str, a: dict) -> str:
    if role == "AXStaticText":
        return _first(a, "AXValue", "AXTitle", "AXDescription")
    label = _first(a, "AXTitle", "AXDescription")
    if not label and role in FIELD_ROLES:
        label = _first(a, "AXPlaceholderValue")
    return label or _first(a, "AXHelp")


def _value(role: str, subrole: str, a: dict) -> str | None:
    if subrole == "AXSecureTextField":
        return None  # never read passwords back
    v = a.get("AXValue")
    if role in FIELD_ROLES or role == "AXPopUpButton":
        return _trim(_clean(v), VALUE_LIMIT) or None
    if role in ("AXSlider", "AXIncrementor") and isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"{v:g}"
    return None


def _states(role: str, subrole: str, a: dict) -> list[str]:
    states = []
    v = a.get("AXValue")
    if role == "AXCheckBox" and isinstance(v, (int, float)):
        on = v == 1
        if subrole in ("AXSwitch", "AXToggle"):
            states.append("on" if on else "off")
        else:
            states.append("checked" if on else "unchecked")
    if (role == "AXRadioButton" and v == 1) or a.get("AXSelected") is True:
        states.append("open" if role == "AXMenuBarItem" else "selected")
    if a.get("AXFocused") is True:
        states.append("focused")
    if a.get("AXEnabled") is False:
        states.append("disabled")
    return states


def _own_text(role: str, a: dict) -> str:
    if role == "AXStaticText":
        return _clean(_first(a, "AXValue", "AXTitle", "AXDescription"))
    text = _first(a, "AXTitle", "AXDescription")
    if not text and role in FIELD_ROLES and a.get("AXSubrole") != "AXSecureTextField":
        v = a.get("AXValue")
        text = v if isinstance(v, str) else ""
    return _clean(text)


def _rect(a: dict) -> Rect | None:
    pos, size = a.get("AXPosition"), a.get("AXSize")
    if pos is None or size is None:
        return None
    return Rect(pos[0], pos[1], size[0], size[1])


def _first(a: dict, *names: str) -> str:
    for name in names:
        v = _clean(a.get(name))
        if v:
            return v
    return ""


def _str(v: Any) -> str:
    return v if isinstance(v, str) else ""


def _clean(v: Any) -> str:
    return " ".join(v.split()) if isinstance(v, str) else ""


def _trim(s: str, limit: int) -> str:
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _quote(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)
