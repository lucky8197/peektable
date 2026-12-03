"""Row numbering, Excel warmup, and long-jump feedback."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

import tkinter as tk

from tests import test_window

from peektable.app import PAGE_SIZE, ROWNUM_COLUMN, PeekTableApp
from peektable.source import prewarm_excel


def build(path: Path, rows: int = PAGE_SIZE * 2) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["编号", "名称"])
        for i in range(rows):
            writer.writerow([i, "名字%d" % i])
    return path


class RowNumberTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root_dir = Path(self.tmp.name)
        self.root = test_window()
        self.app = PeekTableApp(self.root)
        # Pin the page size: the app restores it from the user's real settings
        # file, and a test must not depend on how someone configured their
        # machine.
        self.app.page_size = PAGE_SIZE
        self.app.var_page_size.set(PAGE_SIZE)
        self.app.load_path(str(build(self.root_dir / "a.csv")))

    def tearDown(self):
        self.app._close_source()
        self.tmp.cleanup()

    def test_row_number_column_is_first(self):
        self.assertEqual(self.app.tree["columns"][0], ROWNUM_COLUMN)

    def test_row_numbers_start_at_one(self):
        first = self.app.tree.item(self.app.tree.get_children()[0], "values")
        self.assertEqual(first[0], "1")

    def test_row_numbers_continue_across_pages(self):
        self.app.next_page()
        first = self.app.tree.item(self.app.tree.get_children()[0], "values")
        self.assertEqual(first[0], str(self.app.page_size + 1))

    def test_copy_omits_row_numbers(self):
        self.app.tree.selection_set(self.app.tree.get_children()[:1])
        self.app.copy_selected()
        header = self.app.root.clipboard_get().split("\n")[0]
        self.assertNotIn(ROWNUM_COLUMN, header.split("\t"))
        self.assertIn("编号", header)

    def test_autosize_ignores_row_number_width(self):
        width = self.app.tree.column(ROWNUM_COLUMN, "width")
        self.assertLessEqual(int(width), 80)


class PrewarmTest(unittest.TestCase):
    def test_prewarm_never_raises(self):
        # May be fast (cached) or slow (downloads); either way it must not
        # throw, because it runs on a background thread at startup.
        elapsed = prewarm_excel()
        self.assertGreaterEqual(elapsed, 0.0)


if __name__ == "__main__":
    unittest.main()
