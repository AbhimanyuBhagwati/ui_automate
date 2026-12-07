"""Scan the screen: work out which windows are visible, then list what's in them."""

from __future__ import annotations

import time
from typing import Any, Collection

from . import macos
from .geometry import Occluder, Rect, best_match, bounding_box
from .inventory import Scan, Section, Walker


class ScanError(Exception):
    pass


def scan(
    app: str | None = None,
    *,
    include_text: bool = True,
    max_elements: int = 400,
    timeout: float = 8.0,
    exclude_pids: Collection[int] = (),
) -> Scan:
    """Numbered inventory of what's visible on screen, front window first.

    With `app`, only that app is listed, as if it were in front: other apps'
    windows don't hide its elements. Bring it forward before clicking.
    Apps in `exclude_pids` (the assistant's own panel) aren't listed, but their
    windows still hide what's underneath them.
    """
    start = time.monotonic()
    screen = bounding_box(macos.screen_rects())
    stack = macos.onscreen_windows()
    front = macos.frontmost_pid()
    walker = Walker(macos.read, include_text=include_text, max_elements=max_elements,
                    deadline=start + timeout)
    notes = []

    target = None
    if app:
        found = macos.find_app(app)
        if found is None:
            raise ScanError(f'No running app called "{app}".')
        target, name = found
        if target != front:
            notes.append(f"{name} is not in front; bring it forward before clicking.")
        pids = [target]
    else:
        pids = [pid for pid in _app_pids(stack) if pid not in exclude_pids]

    apps = {pid: macos.app_element(pid) for pid in pids}
    switched_on = [el for pid, el in apps.items() if macos.enable_web_accessibility(el, pid)]
    _wait_for_web_content(switched_on, until=time.monotonic() + 3.0)

    for index, window, ax_window, title in _visible_windows(apps, stack):
        above = [w.rect for w in stack[:index] if target is None or w.pid == target]
        occluder = Occluder(above)
        clip = window.rect.intersect(screen)
        if clip is None or occluder.hides(clip):
            continue
        name = window.owner or macos.app_name(window.pid)
        section = Section(
            title=f'{name} — "{title}"' if title else name,
            app=name, pid=window.pid, window=title or None, occluder=occluder,
        )
        walker.walk(ax_window, clip, section)

    menu_pid = target or front
    if menu_pid and menu_pid not in exclude_pids:
        _walk_menus(walker, apps.get(menu_pid) or macos.app_element(menu_pid), menu_pid, screen)

    dock = macos.dock_pid()
    # An auto-hidden Dock has no window on screen, so its items aren't visible.
    if target is None and dock and any(w.pid == dock and w.layer >= macos.DOCK_LEVEL for w in stack):
        walker.walk(macos.app_element(dock), screen, Section("Dock", "Dock", dock))

    elements = walker.finish()
    if app and not elements:
        notes.append(f"Nothing visible for {app}; its windows may be minimized or on another Space.")
    return Scan(elements=elements, screen=screen, seconds=time.monotonic() - start,
                truncated=walker.truncated, notes=notes)


def scan_settled(app: str | None = None, *, wait: float = 3.0, **options: Any) -> Scan:
    """Scan until two scans in a row mostly agree.

    Right after a click, a new window or page can still be loading; reading it
    half-built gives the model a wrong picture. Live timers and spinners never
    fully settle, so "mostly" means 95% of elements unchanged.
    """
    until = time.monotonic() + wait
    result = scan(app, **options)
    while time.monotonic() < until:
        time.sleep(0.4)
        again = scan(app, **options)
        if _similarity(result, again) >= 0.95:
            return again
        result = again
    return result


def _similarity(a: Scan, b: Scan) -> float:
    def sig(s: Scan) -> set:
        return {(e.role, e.label, e.value, round(e.point[0]), round(e.point[1])) for e in s.elements}
    sa, sb = sig(a), sig(b)
    return len(sa & sb) / max(len(sa), len(sb), 1)


def _app_pids(stack: list[macos.Window]) -> list[int]:
    """Apps that own a normal (below the menu bar) window, frontmost first."""
    pids: list[int] = []
    for w in stack:
        if w.layer < macos.MENUBAR_LEVEL and w.pid not in pids:
            pids.append(w.pid)
    return pids


def _visible_windows(apps: dict[int, Any], stack: list[macos.Window]):
    """(stack index, window, AX window, title) for each app window that's on screen, front to back.

    The Accessibility API and the window list don't share IDs, so windows are
    paired up by their bounds.
    """
    found = []
    for pid, app_el in apps.items():
        candidates = [(i, w) for i, w in enumerate(stack) if w.pid == pid]
        for ax_window in macos.read_attrs(app_el, ["AXWindows"]).get("AXWindows") or ():
            if not candidates:
                break
            a = macos.read_attrs(ax_window, ["AXTitle", "AXPosition", "AXSize"])
            if "AXPosition" not in a or "AXSize" not in a:
                continue
            rect = Rect(*a["AXPosition"], *a["AXSize"])
            k = best_match(rect, [w.rect for _, w in candidates])
            if k is None:
                continue  # minimized, hidden, or on another Space
            index, window = candidates.pop(k)
            title = " ".join(a["AXTitle"].split()) if isinstance(a.get("AXTitle"), str) else ""
            found.append((index, window, ax_window, title))
    return sorted(found, key=lambda f: f[0])


def _wait_for_web_content(app_elements: list[Any], until: float) -> None:
    """Chromium builds its web accessibility tree a second or two after being asked."""
    pending = app_elements
    while pending and time.monotonic() < until:
        pending = [el for el in pending if not macos.has_web_content(el)]
        if pending:
            time.sleep(0.2)


def _walk_menus(walker: Walker, app_el: Any, pid: int, screen: Rect) -> None:
    """Any open pop-up/context menu, then the app's menu bar. Both sit above all windows."""
    name = macos.app_name(pid)
    attrs = macos.read_attrs(app_el, ["AXChildren", "AXMenuBar"])
    for child in attrs.get("AXChildren") or ():
        if macos.read_attrs(child, ["AXRole"]).get("AXRole") == "AXMenu":
            walker.walk(child, screen, Section(f"Open menu · {name}", name, pid))
    if attrs.get("AXMenuBar") is not None:
        walker.walk(attrs["AXMenuBar"], screen, Section(f"Menu bar · {name}", name, pid))
