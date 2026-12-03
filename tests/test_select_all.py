"""Ctrl+A selects the visible page without stealing text-widget selection."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

import tkinter as tk
from tkinter import ttk

from tests import test_window

from peektable.app import PeekTableApp


def build(path: Path, rows: int = 120) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["编号", "名称"])
        for i in range(rows):
            writer.writerow([i, "值%d" % i])
    return path


class SelectAllTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # 全进程共用一个根窗口，用例之间不销毁重建。
        self.root = test_window()
        self.app = PeekTableApp(self.root)
        self.app.load_path(str(build(Path(self.tmp.name) / "a.csv")))
        self.root.update()

    def tearDown(self):
        self.app._close_source()
        self.tmp.cleanup()

    class _Event:
        def __init__(self, widget):
            self.widget = widget

    def test_selects_every_visible_row(self):
        expected = len(self.app.tree.get_children())
        self.app.select_all_rows()
        self.assertEqual(len(self.app.tree.selection()), expected)

    def test_reports_the_count(self):
        self.app.select_all_rows()
        self.assertIn("已全选本页", self.app.var_status.get())

    def test_copy_after_select_all_includes_header(self):
        self.app.select_all_rows()
        self.app.copy_selected()
        rows = len(self.app.tree.get_children())
        self.assertEqual(len(self.root.clipboard_get().split("\n")), rows + 1)

    def test_entry_keeps_its_own_ctrl_a(self):
        # Focus in a text entry must not be hijacked.
        result = self.app._on_select_all_key(self._Event(self.app.entry_search))
        self.assertIsNone(result)

    def test_tree_ctrl_a_is_consumed(self):
        result = self.app._on_select_all_key(self._Event(self.app.tree))
        self.assertEqual(result, "break")

    def test_select_all_on_empty_table_is_harmless(self):
        self.app._close_source()
        self.app.select_all_rows()


if __name__ == "__main__":
    unittest.main()
