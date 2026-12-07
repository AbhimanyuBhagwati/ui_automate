"""Everything that talks to macOS: accessibility reads, the window list, screens, apps."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import ApplicationServices as AS
import Quartz
from AppKit import NSScreen, NSWorkspace

from .geometry import Rect

# Read for every element in one round trip.
ATTRIBUTES = [
    "AXRole", "AXSubrole", "AXRoleDescription", "AXTitle", "AXDescription",
    "AXValue", "AXPlaceholderValue", "AXHelp", "AXPosition", "AXSize",
    "AXEnabled", "AXFocused", "AXSelected", "AXChildren",
]

MENUBAR_LEVEL = Quartz.CGWindowLevelForKey(Quartz.kCGMainMenuWindowLevelKey)
DOCK_LEVEL = Quartz.CGWindowLevelForKey(Quartz.kCGDockWindowLevelKey)
CURSOR_LEVEL = Quartz.CGWindowLevelForKey(Quartz.kCGCursorWindowLevelKey)


def is_trusted(prompt: bool = False) -> bool:
    """Whether this process may use the Accessibility API. `prompt` shows the system dialog."""
    if prompt:
        return bool(AS.AXIsProcessTrustedWithOptions({AS.kAXTrustedCheckOptionPrompt: True}))
    return bool(AS.AXIsProcessTrusted())


def app_element(pid: int, timeout: float = 1.0) -> Any:
    el = AS.AXUIElementCreateApplication(pid)
    # An app that's busy or hung shouldn't stall the whole scan.
    AS.AXUIElementSetMessagingTimeout(el, timeout)
    return el


def read(node: Any) -> dict:
    """The standard attribute set for one element."""
    return read_attrs(node, ATTRIBUTES)


def read_attrs(node: Any, names: list[str]) -> dict:
    """Attributes the element has, as plain Python values. Missing ones are left out."""
    err, values = AS.AXUIElementCopyMultipleAttributeValues(node, names, 0, None)
    if err != AS.kAXErrorSuccess or values is None:
        return {}
    out = {}
    for name, value in zip(names, values):
        value = _convert(value)
        if value is not None:
            out[name] = value
    return out


# Chromium browsers only build their web accessibility tree when they think a
# screen reader is running, which they detect through AXEnhancedUserInterface.
CHROMIUM_BROWSERS = frozenset({
    "com.google.Chrome", "com.google.Chrome.beta", "com.google.Chrome.canary",
    "com.brave.Browser", "com.microsoft.edgemac", "com.vivaldi.Vivaldi",
    "company.thebrowser.Browser", "com.operasoftware.Opera", "org.chromium.Chromium",
})


def enable_web_accessibility(app: Any, pid: int) -> bool:
    """Ask apps that draw web content to expose it.

    Electron apps listen for AXManualAccessibility; Chromium browsers for
    AXEnhancedUserInterface, the flag VoiceOver sets. Like a screen reader, this
    leaves it on until the app quits. Returns True if it was just switched on.
    """
    attr = "AXEnhancedUserInterface" if bundle_id(pid) in CHROMIUM_BROWSERS else "AXManualAccessibility"
    err, current = AS.AXUIElementCopyAttributeValue(app, attr, None)
    if err != AS.kAXErrorSuccess or current:
        return False  # not supported, or already on
    AS.AXUIElementSetAttributeValue(app, attr, True)  # Chromium reports an error but still applies it
    return True


def has_web_content(app: Any) -> bool:
    """Whether one of the app's windows has a web page with something in it."""
    def search(node: Any, depth: int) -> bool:
        a = read_attrs(node, ["AXRole", "AXChildren"])
        children = a.get("AXChildren") or ()
        if a.get("AXRole") == "AXWebArea":
            return len(children) > 0
        return depth < 40 and any(search(c, depth + 1) for c in children)

    return any(search(w, 0) for w in read_attrs(app, ["AXWindows"]).get("AXWindows") or ())


def _convert(value: Any) -> Any:
    if not isinstance(value, AS.AXValueRef):
        return value
    kind = AS.AXValueGetType(value)
    if kind == AS.kAXValueTypeCGPoint:
        ok, p = AS.AXValueGetValue(value, kind, None)
        return (p.x, p.y) if ok else None
    if kind == AS.kAXValueTypeCGSize:
        ok, s = AS.AXValueGetValue(value, kind, None)
        return (s.width, s.height) if ok else None
    return None  # errors (missing attributes) and value types we don't use


@dataclass(frozen=True)
class Window:
    number: int
    pid: int
    owner: str
    layer: int
    rect: Rect


def onscreen_windows() -> list[Window]:
    """Visible windows on the current Space, front to back."""
    infos = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
        Quartz.kCGNullWindowID,
    ) or []
    windows = []
    for info in infos:
        b = info.get("kCGWindowBounds") or {}
        rect = Rect(b.get("X", 0), b.get("Y", 0), b.get("Width", 0), b.get("Height", 0))
        layer = int(info.get("kCGWindowLayer", 0))
        # Skip invisible overlays and the mouse cursor itself.
        if info.get("kCGWindowAlpha", 1) <= 0 or rect.w < 2 or rect.h < 2 or layer >= CURSOR_LEVEL:
            continue
        windows.append(Window(
            number=int(info["kCGWindowNumber"]),
            pid=int(info["kCGWindowOwnerPID"]),
            owner=str(info.get("kCGWindowOwnerName") or ""),
            layer=layer,
            rect=rect,
        ))
    return windows


def screen_rects() -> list[Rect]:
    """Each display, converted from Cocoa's bottom-left origin to top-left screen points."""
    screens = NSScreen.screens()
    main_height = screens[0].frame().size.height
    rects = []
    for s in screens:
        f = s.frame()
        rects.append(Rect(f.origin.x, main_height - f.origin.y - f.size.height, f.size.width, f.size.height))
    return rects


def frontmost_pid() -> int | None:
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    return int(app.processIdentifier()) if app else None


def app_name(pid: int) -> str:
    for app in NSWorkspace.sharedWorkspace().runningApplications():
        if app.processIdentifier() == pid:
            return str(app.localizedName() or "")
    return ""


def find_app(name: str) -> tuple[int, str] | None:
    """(pid, name) of a running app, matched by name or bundle id, exact match first."""
    name = name.lower()
    apps = [
        (int(a.processIdentifier()), str(a.localizedName() or ""), str(a.bundleIdentifier() or ""))
        for a in NSWorkspace.sharedWorkspace().runningApplications()
    ]
    for pid, app, bundle in apps:
        if name in (app.lower(), bundle.lower()):
            return pid, app
    for pid, app, _ in apps:
        if name in app.lower():
            return pid, app
    return None


def bundle_id(pid: int) -> str:
    for app in NSWorkspace.sharedWorkspace().runningApplications():
        if app.processIdentifier() == pid:
            return str(app.bundleIdentifier() or "")
    return ""


def dock_pid() -> int | None:
    for app in NSWorkspace.sharedWorkspace().runningApplications():
        if app.bundleIdentifier() == "com.apple.dock":
            return int(app.processIdentifier())
    return None
