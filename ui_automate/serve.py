"""Engine for the floating assistant app: JSON commands in on stdin, JSON events out on stdout.

Commands, one per line:
  {"type": "run", "task": "...", "model": "..."}   start a task (model optional)
  {"type": "stop"}                                  stop the running task
  {"type": "approval", "id": 3, "allow": true}      answer an approval request
  {"type": "warm_up"}                               load the model before it's needed

Events, one per line: everything agent.run() reports, plus
  {"event": "ready", "model": ..., "trusted": bool}
  {"event": "approval", "id": 3, "action": "click button \\"Send\\"", "risk": "..."}
  {"event": "error", "message": "..."}
  {"event": "idle"}                                 a task ended, however it ended
"""

from __future__ import annotations

import json
import os
import sys
import threading
from typing import Callable, TextIO

from . import agent


NEEDS_ACCESSIBILITY = (
    "I can't read the screen yet. In System Settings → Privacy & Security → Accessibility, turn on "
    "UI Automate. If it isn't listed (it drops off after a rebuild), click +, press ⌘⇧G, go to "
    "~/ui_automate/app/build and choose UI Automate.app, then reopen the app.")


def _accessibility_granted() -> bool:
    from . import macos
    return macos.is_trusted()


class Server:
    def __init__(self, out: TextIO = sys.stdout, runner: Callable[..., bool] = agent.run,
                 model: str = agent.DEFAULT_MODEL, is_trusted: Callable[[], bool] | None = None):
        self.out = out
        self.runner = runner
        self.model = model
        self.is_trusted = is_trusted or _accessibility_granted
        self.exclude_pids = {os.getppid()}  # never scan or click the assistant's own panel
        self._write_lock = threading.Lock()
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None
        self._approvals: dict[int, list] = {}  # id -> [answered Event, allowed?]
        self._next_id = 0

    def emit(self, event: dict) -> None:
        with self._write_lock:
            self.out.write(json.dumps(event, ensure_ascii=False) + "\n")
            self.out.flush()

    def handle(self, line: str) -> None:
        try:
            command = json.loads(line)
        except json.JSONDecodeError:
            self.emit({"event": "error", "message": f"not JSON: {line[:80]}"})
            return
        kind = command.get("type")
        if kind == "run":
            self._start(str(command.get("task") or "").strip(), command.get("model") or self.model)
        elif kind == "stop":
            self._stop.set()
            for answered, _ in self._approvals.values():
                answered.set()  # an unanswered approval counts as "no"
        elif kind == "approval":
            pending = self._approvals.get(command.get("id"))
            if pending:
                pending[1] = bool(command.get("allow"))
                pending[0].set()
        elif kind == "warm_up":
            threading.Thread(target=self._warm_up, daemon=True).start()
        else:
            self.emit({"event": "error", "message": f"unknown command {kind!r}"})

    def busy(self) -> bool:
        return self._worker is not None and self._worker.is_alive()

    def _start(self, task: str, model: str) -> None:
        if not task:
            self.emit({"event": "error", "message": "The task is empty."})
            return
        if self.busy():
            self.emit({"event": "error", "message": "Still working on the last task. Stop it first."})
            return
        if not self.is_trusted():  # without it the screen reads as empty and the model would guess
            self.emit({"event": "error", "message": NEEDS_ACCESSIBILITY})
            self.emit({"event": "idle"})
            return
        self._stop.clear()
        self._worker = threading.Thread(target=self._work, args=(task, model), daemon=True)
        self._worker.start()

    def _work(self, task: str, model: str) -> None:
        try:
            self.runner(task, model=model, approve=self._approve, emit=self.emit,
                        should_stop=self._stop.is_set, exclude_pids=self.exclude_pids)
        except Exception as e:  # report it to the app rather than dying silently
            self.emit({"event": "error", "message": str(e)})
        finally:
            self.emit({"event": "idle"})

    def _approve(self, action: agent.Action) -> bool:
        self._next_id += 1
        request_id = self._next_id
        answered = threading.Event()
        self._approvals[request_id] = [answered, False]
        self.emit({"event": "approval", "id": request_id, "action": action.describe(), "risk": action.risk})
        answered.wait()
        return self._approvals.pop(request_id)[1] and not self._stop.is_set()

    def _warm_up(self) -> None:
        try:
            agent.warm_up(self.model)
            self.emit({"event": "warm", "model": self.model})
        except Exception as e:
            self.emit({"event": "error", "message": f"Couldn't load {self.model}: {e}"})


def main() -> int:
    from . import macos

    server = Server()
    server.emit({"event": "ready", "model": server.model, "trusted": macos.is_trusted()})
    for line in sys.stdin:  # ends when the app quits and closes the pipe
        if line.strip():
            server.handle(line)
    server._stop.set()
    return 0
