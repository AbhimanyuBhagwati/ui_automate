"""Command line: `python -m ui_automate scan | click | scroll | run | serve`."""

from __future__ import annotations

import argparse
import json
import sys
import time

PERMISSION_HELP = """\
Accessibility permission is needed to read the screen.

Open System Settings → Privacy & Security → Accessibility, switch on the app
you're running this from (Terminal, iTerm, VS Code, ...), then run it again.
You may need to quit and reopen that app after switching it on."""

TARGET_HELP = 'Element number from a fresh scan, or label text such as "Applications".'


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ui-automate",
        description="Numbered list of what's on the Mac screen, for an LLM to act on.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    s = commands.add_parser("scan", help="List the visible elements on screen, numbered.")
    s.add_argument("--app", help="Only this app (e.g. Safari), as if it were in front.")
    s.add_argument("--no-text", action="store_true", help="Only interactive elements, no plain text.")
    s.add_argument("--json", action="store_true", help="Print JSON instead of text.")
    s.add_argument("--max", type=int, default=400, dest="max_elements", help="Stop after this many elements.")
    s.add_argument("--timeout", type=float, default=8.0, help="Stop after this many seconds.")
    s.add_argument("--delay", type=float, default=0.0, help="Wait this many seconds first, so you can switch apps.")

    c = commands.add_parser("click", help="Move the cursor to a visible element and click it.")
    c.add_argument("target", help=TARGET_HELP)
    c.add_argument("--app", help="Bring this app to the front first, and only match its elements.")
    c.add_argument("--double", action="store_true", help="Double-click.")

    r = commands.add_parser("scroll", help="Scroll the area under a visible element.")
    r.add_argument("target", help=TARGET_HELP)
    r.add_argument("lines", type=int, help="Lines to scroll; negative scrolls up.")
    r.add_argument("--app", help="Bring this app to the front first, and only match its elements.")

    g = commands.add_parser("run", help="Let a local Ollama model do a task: it reads the screen and clicks.")
    g.add_argument("task", help='What to do, e.g. "open Finder and go to Downloads".')
    g.add_argument("--model", help="Ollama model (default: qwen3:4b-instruct).")
    g.add_argument("--steps", type=int, default=15, help="Give up after this many actions.")

    commands.add_parser("serve", help="Engine for the floating assistant app (JSON lines on stdin/stdout).")

    args = parser.parse_args(argv)

    if args.command == "serve":  # the app handles permissions and shows them to the user
        from . import serve
        return serve.main()

    from . import macos
    from .scanner import ScanError, scan

    # Only pop up the system permission dialog when someone's at the keyboard.
    if not macos.is_trusted(prompt=sys.stdin.isatty()):
        print(PERMISSION_HELP, file=sys.stderr)
        return 2

    if args.command == "run":
        return _run(args)
    if args.command != "scan":
        return _act(args)

    if args.delay:
        time.sleep(args.delay)
    try:
        result = scan(args.app, include_text=not args.no_text,
                      max_elements=args.max_elements, timeout=args.timeout)
    except ScanError as e:
        print(e, file=sys.stderr)
        return 1

    print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False) if args.json else result.to_text())
    return 0


def _act(args: argparse.Namespace) -> int:
    from . import actor, macos
    from .scanner import scan

    pid = None
    if args.app:
        found = macos.find_app(args.app)
        if found is None:
            print(f'No running app called "{args.app}".', file=sys.stderr)
            return 1
        pid, name = found
        if not actor.activate(pid):
            print(f"Couldn't bring {name} to the front.", file=sys.stderr)
            return 1

    # Scan the whole screen, so only elements that are really visible can be hit.
    result = scan()
    if args.target.isdigit():
        element = result.get(int(args.target))
        if element is not None and pid is not None and element.pid != pid:
            element = None
    else:
        element = result.find(args.target, pid)
    if element is None:
        print(f'Nothing visible matches "{args.target}".', file=sys.stderr)
        return 1

    if args.command == "click":
        actor.click(*element.point, count=2 if args.double else 1)
        print(f"{'Double-clicked' if args.double else 'Clicked'} {element.describe()}")
    else:
        actor.scroll(*element.point, args.lines)
        print(f"Scrolled {args.lines} lines at {element.describe()}")
    return 0


def _run(args: argparse.Namespace) -> int:
    from . import agent

    def approve(action: agent.Action) -> bool:
        if not sys.stdin.isatty():
            print("  (not allowed: nobody at the keyboard to approve it)")
            return False
        answer = input(f"  ⚠ {action.risk}. Allow \"{action.describe()}\"? [y/N] ")
        return answer.strip().lower() in ("y", "yes")

    try:
        finished = agent.run(args.task, model=args.model or agent.DEFAULT_MODEL,
                             max_steps=args.steps, approve=approve)
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1
    return 0 if finished else 1


if __name__ == "__main__":
    sys.exit(main())
