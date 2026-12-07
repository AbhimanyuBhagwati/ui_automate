"""Act on what the scanner found: bring apps forward, move the real cursor, click, type."""

from __future__ import annotations

import time

import ApplicationServices as AS
import Quartz

from . import macos


def activate(pid: int, timeout: float = 2.0) -> bool:
    """Bring an app to the front, as clicking its Dock icon would. True once it's in front."""
    AS.AXUIElementSetAttributeValue(macos.app_element(pid), "AXFrontmost", True)
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        if macos.frontmost_pid() == pid:
            time.sleep(0.3)  # let its windows finish coming forward
            return True
        time.sleep(0.05)
    return False


def cursor() -> tuple[float, float]:
    p = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return (p.x, p.y)


def move(x: float, y: float, duration: float = 0.3) -> None:
    """Glide the visible cursor to (x, y), so you can watch where it's going."""
    sx, sy = cursor()
    steps = max(1, int(duration * 60))
    for i in range(1, steps + 1):
        t = i / steps
        t = t * t * (3 - 2 * t)  # ease in and out
        _mouse(Quartz.kCGEventMouseMoved, sx + (x - sx) * t, sy + (y - sy) * t)
        time.sleep(duration / steps)


def click(x: float, y: float, count: int = 1) -> None:
    """Move there and click; count=2 double-clicks."""
    move(x, y)
    for n in range(1, count + 1):
        _mouse(Quartz.kCGEventLeftMouseDown, x, y, n)
        _mouse(Quartz.kCGEventLeftMouseUp, x, y, n)


def scroll(x: float, y: float, lines: int) -> None:
    """Scroll whatever is under (x, y). Positive lines scroll down."""
    move(x, y)
    event = Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitLine, 1, -lines)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def in_corner() -> bool:
    """The emergency stop: the user has pushed the cursor into the top-left corner of a display.

    Displays above or left of the main one have negative coordinates, so this checks each
    display's own corner rather than (0, 0).
    """
    x, y = cursor()
    return any(0 <= x - s.x <= 3 and 0 <= y - s.y <= 3 for s in macos.screen_rects())


def type_text(text: str) -> None:
    """Type into whatever has keyboard focus, one character at a time (works in every app)."""
    for char in text:
        for down in (True, False):
            event = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
            Quartz.CGEventKeyboardSetUnicodeString(event, len(char.encode("utf-16-le")) // 2, char)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
        time.sleep(0.008)


def press(combo: str) -> None:
    """Press a key combination such as "return", "cmd+l" or "cmd+shift+t"."""
    code, flags = parse_keys(combo)
    for down in (True, False):
        event = Quartz.CGEventCreateKeyboardEvent(None, code, down)
        Quartz.CGEventSetFlags(event, flags)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


MODIFIERS = {
    "cmd": Quartz.kCGEventFlagMaskCommand, "command": Quartz.kCGEventFlagMaskCommand,
    "shift": Quartz.kCGEventFlagMaskShift,
    "option": Quartz.kCGEventFlagMaskAlternate, "alt": Quartz.kCGEventFlagMaskAlternate,
    "ctrl": Quartz.kCGEventFlagMaskControl, "control": Quartz.kCGEventFlagMaskControl,
}

# Virtual key codes for a US keyboard layout.
KEY_CODES = {
    "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51,
    "escape": 53, "esc": 53, "forwarddelete": 117, "home": 115, "end": 119,
    "pageup": 116, "pagedown": 121, "left": 123, "right": 124, "down": 125, "up": 126,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97,
    "f7": 98, "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111,
    **dict(zip("asdfhgzxcv", range(10))),
    **dict(zip("bqweryt", range(11, 18))),
    **dict(zip("123465=97-80]ou[ip", range(18, 36))),
    "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44,
    "n": 45, "m": 46, ".": 47, "`": 50,
}


def parse_keys(combo: str) -> tuple[int, int]:
    """("cmd+shift+t") -> (key code, modifier flags). Raises ValueError for unknown keys."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    if not parts:
        raise ValueError("no key given")
    *mods, key = parts
    if key not in KEY_CODES:
        raise ValueError(f'unknown key "{key}"')
    flags = 0
    for mod in mods:
        if mod not in MODIFIERS:
            raise ValueError(f'unknown modifier "{mod}"')
        flags |= MODIFIERS[mod]
    return KEY_CODES[key], flags


def _mouse(kind: int, x: float, y: float, click_state: int = 0) -> None:
    event = Quartz.CGEventCreateMouseEvent(None, kind, (x, y), Quartz.kCGMouseButtonLeft)
    if click_state:
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, click_state)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
