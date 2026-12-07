"""Tests for turning the model's replies into safe, concrete actions."""

import unittest
from unittest.mock import patch

from test_inventory import SCREEN, node, walk
from ui_automate import actor
from ui_automate.actor import MODIFIERS, parse_keys
from ui_automate.agent import ActionError, build_prompt, plan
from ui_automate.geometry import Rect
from ui_automate.inventory import Scan


def screen():
    _, found = walk(node("AXWindow", (0, 0, 500, 400),
                         node("AXButton", (0, 0, 80, 20), Title="Send"),
                         node("AXButton", (0, 30, 80, 20), Title="Open"),
                         node("AXTextField", (0, 60, 200, 20), Subrole="AXSecureTextField", Description="Password"),
                         node("AXTextField", (0, 90, 200, 20), Description="Message")))
    return Scan(found, SCREEN, 0.1)


class PlanTests(unittest.TestCase):
    def test_actions_must_point_at_elements_on_the_current_screen(self):
        with self.assertRaisesRegex(ActionError, "element 9 isn't on the current screen"):
            plan({"action": "click", "element": 9}, screen())
        with self.assertRaises(ActionError):
            plan({"action": "scroll"}, screen())

    def test_risky_clicks_and_keys_need_approval(self):
        self.assertIn("Send", plan({"action": "click", "element": 1}, screen()).risk)
        self.assertIsNone(plan({"action": "click", "element": 2}, screen()).risk)
        self.assertIsNotNone(plan({"action": "press", "text": "Cmd + Q"}, screen()).risk)
        self.assertIsNone(plan({"action": "press", "text": "cmd+l"}, screen()).risk)

    def test_never_types_into_password_fields(self):
        with self.assertRaisesRegex(ActionError, "password"):
            plan({"action": "type", "element": 3, "text": "hunter2"}, screen())
        action = plan({"action": "type", "element": 4, "text": "hi"}, screen())
        self.assertEqual(action.describe(), 'type "hi" into text field "Message"')

    def test_unknown_keys_and_actions_are_rejected(self):
        with self.assertRaisesRegex(ActionError, "unknown key"):
            plan({"action": "press", "text": "cmd+banana"}, screen())
        with self.assertRaisesRegex(ActionError, "unknown action"):
            plan({"action": "hack"}, screen())

    def test_prompt_has_task_recent_history_and_screen(self):
        history = [f"click button \"{i}\" → done" for i in range(12)]
        prompt = build_prompt("open Mail", history, screen())
        self.assertIn("Task: open Mail", prompt)
        self.assertIn('3. click button "2" → done', prompt)  # only the last 10 are shown
        self.assertNotIn('click button "1" ', prompt)
        self.assertIn('[2] button "Open"', prompt)


class CornerTests(unittest.TestCase):
    def test_emergency_stop_is_each_displays_top_left_corner_not_any_negative_point(self):
        screens = [Rect(0, 0, 1512, 982), Rect(-1164, -1267, 3840, 1267)]  # a display above the main one
        cases = {(1, 2): True, (-1162, -1266): True, (1000, -126): False, (-500, -126): False, (700, 400): False}
        with patch.object(actor.macos, "screen_rects", return_value=screens):
            for point, expected in cases.items():
                with patch.object(actor, "cursor", return_value=point):
                    self.assertEqual(actor.in_corner(), expected, point)


class KeyTests(unittest.TestCase):
    def test_parse_keys(self):
        self.assertEqual(parse_keys("cmd+shift+t"), (17, MODIFIERS["cmd"] | MODIFIERS["shift"]))
        self.assertEqual(parse_keys("Return"), (36, 0))


if __name__ == "__main__":
    unittest.main()
