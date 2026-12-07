"""Tests for the tree walk, using plain dicts in place of live accessibility elements."""

import unittest

from ui_automate.geometry import Occluder, Rect, best_match
from ui_automate.inventory import Scan, Section, Walker

SCREEN = Rect(0, 0, 1000, 800)


def node(role, rect=None, *children, **attrs):
    n = {"AXRole": role, "AXChildren": list(children)}
    n.update({k if k.startswith("AX") else "AX" + k: v for k, v in attrs.items()})
    if rect:
        n["AXPosition"], n["AXSize"] = rect[:2], rect[2:]
    return n


def walk(tree, occluder=None, **options):
    walker = Walker(lambda n: n, **options)
    walker.walk(tree, SCREEN, Section("Test", "Test", 1, occluder=occluder or Occluder()))
    return walker, walker.finish()


class WalkTests(unittest.TestCase):
    def test_button_takes_label_from_child_text_which_is_not_listed_twice(self):
        tree = node("AXWindow", (0, 0, 500, 400),
                    node("AXButton", (10, 10, 80, 20), node("AXStaticText", (12, 12, 60, 16), Value="Download")),
                    node("AXStaticText", (10, 50, 200, 16), Value="Your bill is ready"))
        _, found = walk(tree)
        self.assertEqual([(e.id, e.role, e.label) for e in found],
                         [(1, "button", "Download"), (2, "text", "Your bill is ready")])

    def test_offscreen_and_scrolled_away_elements_are_skipped(self):
        tree = node("AXWindow", (0, 0, 500, 400),
                    node("AXScrollArea", (0, 0, 500, 100),
                         node("AXButton", (10, 10, 50, 20), Title="Visible"),
                         node("AXButton", (10, 150, 50, 20), Title="Scrolled away")),
                    node("AXButton", (1200, 10, 50, 20), Title="Off screen"))
        _, found = walk(tree)
        self.assertEqual([e.label for e in found], ["Visible"])

    def test_chromium_squashed_offscreen_elements_are_skipped(self):
        # Chromium reports scrolled-away content as a 1pt strip at the scroller's edge.
        tree = node("AXGroup", (0, 0, 500, 400),
                    node("AXGroup", (0, 75, 500, 1),
                         node("AXStaticText", (0, 75, 400, 1), Value="Old message"),
                         node("AXButton", (0, 75, 40, 1), Title="Copy")),
                    node("AXStaticText", (0, 34, 1, 1), Value="Screen-reader-only hint"),
                    node("AXStaticText", (0, 100, 400, 20), Value="New message"))
        _, found = walk(tree)
        self.assertEqual([e.label for e in found], ["New message"])

    def test_text_split_into_runs_is_rejoined_per_paragraph(self):
        tree = node("AXGroup", (0, 0, 500, 400),
                    node("AXStaticText", (0, 0, 40, 20), Value="Run"),
                    node("AXGroup", (42, 0, 50, 20), node("AXStaticText", (42, 0, 50, 20), Value="mdfind")),
                    node("AXStaticText", (0, 0, 400, 40), Value=", then wraps onto"),  # two lines tall
                    node("AXStaticText", (60, 20, 60, 20), Value="line two."),
                    node("AXStaticText", (0, 60, 200, 20), Value="Next paragraph"))
        _, found = walk(tree)
        self.assertEqual([e.label for e in found], ["Run mdfind, then wraps onto line two.", "Next paragraph"])

    def test_covered_elements_are_skipped_and_partly_covered_ones_get_a_visible_point(self):
        occluder = Occluder([Rect(0, 0, 50, 100)])  # another window over the left edge
        tree = node("AXWindow", (0, 0, 500, 400),
                    node("AXButton", (0, 0, 40, 20), Title="Hidden"),
                    node("AXButton", (10, 40, 60, 20), Title="Half"))
        _, found = walk(tree, occluder)
        self.assertEqual([e.label for e in found], ["Half"])
        self.assertEqual(found[0].point, (55.0, 50.0))  # centre (40, 50) is covered

    def test_closed_menus_are_not_opened_up(self):
        tree = node("AXMenuBar", (0, 0, 1000, 30),
                    node("AXMenuBarItem", (10, 0, 40, 30),
                         node("AXMenu", None, node("AXMenuItem", None, Title="Save")), Title="File"),
                    node("AXMenuBarItem", (60, 0, 40, 30),
                         node("AXMenu", (60, 30, 200, 100),
                              node("AXMenuItem", (60, 30, 200, 20), Title="Copy")),
                         Title="Edit", Selected=True))
        _, found = walk(tree)
        self.assertEqual([(e.role, e.label, e.states) for e in found],
                         [("menu", "File", []), ("menu", "Edit", ["open"]), ("menu item", "Copy", [])])

    def test_native_rows_hide_their_label_fields_and_name_their_controls(self):
        row = node("AXRow", (0, 0, 400, 40),
                   node("AXCell", (0, 0, 400, 40),
                        node("AXTextField", (0, 0, 200, 20), Value="invoice.pdf"),
                        node("AXCheckBox", (300, 10, 36, 16), Subrole="AXSwitch", Value=1)))
        _, native = walk(node("AXOutline", (0, 0, 500, 400), row))
        self.assertEqual([e.describe() for e in native], [
            '[1] row "invoice.pdf" @ (200, 20)',
            '[2] switch "invoice.pdf" (on) @ (318, 18)',
        ])
        _, web = walk(node("AXWebArea", (0, 0, 500, 400), row))  # web table cells can be real inputs
        self.assertIn("text field", [e.role for e in web])

    def test_password_values_are_never_reported(self):
        tree = node("AXTextField", (0, 0, 200, 20), Subrole="AXSecureTextField",
                    Description="Password", Value="hunter2")
        _, found = walk(tree)
        self.assertEqual(found[0].role, "password field")
        self.assertIsNone(found[0].value)
        self.assertNotIn("hunter2", found[0].describe())

    def test_field_value_states_and_placeholder(self):
        tree = node("AXGroup", (0, 0, 500, 400),
                    node("AXTextField", (0, 0, 200, 20), Subrole="AXSearchField",
                         PlaceholderValue="Search", Value="python", Focused=True),
                    node("AXCheckBox", (0, 30, 100, 20), Title="Remember me", Value=1),
                    node("AXButton", (0, 60, 100, 20), Title="Send", Enabled=False))
        _, found = walk(tree)
        self.assertEqual([e.describe() for e in found], [
            '[1] search field "Search" = "python" (focused) @ (100, 10)',
            '[2] checkbox "Remember me" (checked) @ (50, 40)',
            '[3] button "Send" (disabled) @ (50, 70)',
        ])

    def test_no_text_mode_lists_only_controls(self):
        tree = node("AXGroup", (0, 0, 500, 400),
                    node("AXHeading", (0, 0, 200, 20), node("AXStaticText", (0, 0, 200, 20), Value="Bills")),
                    node("AXLink", (0, 30, 100, 20), Title="September"))
        _, with_text = walk(tree)
        _, controls = walk(tree, include_text=False)
        self.assertEqual([e.label for e in with_text], ["Bills", "September"])
        self.assertEqual([e.label for e in controls], ["September"])

    def test_max_elements_truncates(self):
        buttons = [node("AXButton", (0, i * 20, 50, 20), Title=f"B{i}") for i in range(10)]
        walker, found = walk(node("AXGroup", (0, 0, 500, 400), *buttons), max_elements=3)
        self.assertEqual(len(found), 3)
        self.assertTrue(walker.truncated)

    def test_find_prefers_exact_label_then_leading_words(self):
        tree = node("AXGroup", (0, 0, 500, 400),
                    node("AXStaticText", (0, 0, 200, 20), Value="Open the Applications folder"),
                    node("AXRow", (0, 40, 400, 20), node("AXStaticText", (0, 40, 100, 20), Value="Ollama-2 12 MB")),
                    node("AXRow", (0, 70, 400, 20), node("AXStaticText", (0, 70, 100, 20), Value="Ollama 1 GB")),
                    node("AXRow", (0, 100, 400, 20), Title="Applications"))
        _, found = walk(tree)
        scan = Scan(found, SCREEN, 0)
        self.assertEqual(scan.find("applications").label, "Applications")
        self.assertEqual(scan.find("Ollama").label, "Ollama 1 GB")
        self.assertIsNone(scan.find("Ollama", pid=99))

    def test_scan_text_groups_by_section(self):
        _, found = walk(node("AXButton", (0, 0, 50, 20), Title="OK"))
        text = Scan(found, SCREEN, 0.5).to_text()
        self.assertEqual(text.splitlines(), [
            "Screen 1000x800 · 1 elements · 0.50s", "", "Test", '  [1] button "OK" @ (25, 10)',
        ])


class GeometryTests(unittest.TestCase):
    def test_best_match_pairs_windows_by_bounds(self):
        windows = [Rect(0, 0, 100, 100), Rect(200, 200, 300, 300)]
        self.assertEqual(best_match(Rect(201, 200, 300, 299), windows), 1)
        self.assertIsNone(best_match(Rect(50, 50, 100, 100), windows))


if __name__ == "__main__":
    unittest.main()
