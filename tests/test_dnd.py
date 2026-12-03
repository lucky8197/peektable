"""Drag and drop helpers."""

from __future__ import annotations

import unittest

from peektable.app import DND_AVAILABLE, PeekTableApp


class ParseDropTest(unittest.TestCase):
    """The payload is a Tcl list; these cover the shapes Windows produces."""

    def parse(self, data):
        return PeekTableApp._parse_drop(data)

    def test_single_plain_path(self):
        self.assertEqual(self.parse("C:/data/a.csv"), ["C:/data/a.csv"])

    def test_single_path_with_spaces_is_braced(self):
        self.assertEqual(
            self.parse("{C:/my data/order list.csv}"),
            ["C:/my data/order list.csv"],
        )

    def test_multiple_paths(self):
        self.assertEqual(
            self.parse("{C:/a b/one.csv} C:/two.xlsx"),
            ["C:/a b/one.csv", "C:/two.xlsx"],
        )

    def test_windows_backslashes_survive(self):
        self.assertEqual(
            self.parse(r"{D:\Desktop\dsh\a.csv}"),
            [r"D:\Desktop\dsh\a.csv"],
        )

    def test_empty_payload(self):
        self.assertEqual(self.parse(""), [])
        self.assertEqual(self.parse("   "), [])

    def test_quoted_path(self):
        self.assertEqual(self.parse('"C:/a b/c.csv"'), ["C:/a b/c.csv"])

    def test_chinese_filename(self):
        self.assertEqual(self.parse("{C:/数据/报表.xlsx}"), ["C:/数据/报表.xlsx"])


class DropRegistrationTest(unittest.TestCase):
    def test_flag_matches_import_availability(self):
        try:
            import tkinterdnd2  # noqa: F401

            self.assertTrue(DND_AVAILABLE)
        except ImportError:
            self.assertFalse(DND_AVAILABLE)


if __name__ == "__main__":
    unittest.main()
