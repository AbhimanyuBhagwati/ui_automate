"""Tests for the app-facing engine protocol, with a fake agent in place of the real one."""

import io
import json
import threading
import time
import unittest

from ui_automate.agent import Action
from ui_automate.serve import Server


class FakeAgent:
    """Asks for approval once, then reports whether it was allowed; can be stopped while waiting."""

    def __init__(self):
        self.release = threading.Event()

    def __call__(self, task, *, model, approve, emit, should_stop, exclude_pids):
        emit({"event": "start", "task": task, "model": model})
        allowed = approve(Action("click", risk="it sends"))
        emit({"event": "done" if allowed else "stopped", "summary": task})
        self.release.wait(1)
        return allowed


class ServeTests(unittest.TestCase):
    def setUp(self):
        self.out = io.StringIO()
        self.agent = FakeAgent()
        self.server = Server(out=self.out, runner=self.agent, model="tiny", is_trusted=lambda: True)

    def events(self):
        return [json.loads(line) for line in self.out.getvalue().splitlines()]

    def wait_for(self, kind, timeout=2.0):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            found = [e for e in self.events() if e["event"] == kind]
            if found:
                return found[-1]
            time.sleep(0.01)
        self.fail(f"no {kind} event; got {self.events()}")

    def test_run_asks_for_approval_and_continues_when_allowed(self):
        self.server.handle(json.dumps({"type": "run", "task": "send it"}))
        request = self.wait_for("approval")
        self.assertEqual(request["risk"], "it sends")
        self.server.handle(json.dumps({"type": "approval", "id": request["id"], "allow": True}))
        self.assertEqual(self.wait_for("done")["summary"], "send it")
        self.agent.release.set()
        self.wait_for("idle")

    def test_stop_answers_pending_approvals_with_no(self):
        self.server.handle(json.dumps({"type": "run", "task": "send it"}))
        self.wait_for("approval")
        self.server.handle(json.dumps({"type": "stop"}))
        self.wait_for("stopped")
        self.agent.release.set()
        self.wait_for("idle")

    def test_only_one_task_at_a_time_and_bad_input_is_reported(self):
        self.server.handle(json.dumps({"type": "run", "task": "first"}))
        self.wait_for("approval")
        self.server.handle(json.dumps({"type": "run", "task": "second"}))
        self.assertIn("Still working", self.wait_for("error")["message"])
        self.server.handle("not json")
        self.assertIn("not JSON", self.wait_for("error")["message"])
        self.server.handle(json.dumps({"type": "stop"}))
        self.agent.release.set()
        self.wait_for("idle")

    def test_refuses_to_run_blind_without_accessibility(self):
        self.server.is_trusted = lambda: False
        self.server.handle(json.dumps({"type": "run", "task": "anything"}))
        self.assertIn("Accessibility", self.wait_for("error")["message"])
        self.wait_for("idle")
        self.assertFalse(any(e["event"] == "start" for e in self.events()))


if __name__ == "__main__":
    unittest.main()
