"""Sheet tab rendering, switching guard, and cell formatting."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import tkinter as tk
from tkinter import ttk

from tests import test_window

from peektable.app import PeekTableApp
from peektable.source import _xls_cell


def make_xls(path: Path, sheets: int = 3, rows: int = 50) -> Path:
    try:
        import xlwt
    except ImportError:
        raise unittest.SkipTest("xlwt not installed")
    book = xlwt.Workbook()
    for s in range(sheets):
        sheet = book.add_sheet("表%d" % (s + 1))
        sheet.write(0, 0, "编号")
        sheet.write(0, 1, "数值")
        for i in range(rows):
            sheet.write(i + 1, 0, i)
            sheet.write(i + 1, 1, i * 0.137)
    book.save(str(path))
    return path


class CellFormatTest(unittest.TestCase):
    """xlrd gives floats; the display must not show binary noise."""

    def test_integer_float_has_no_decimal(self):
        self.assertEqual(_xls_cell(42.0), "42")

    def test_binary_noise_is_trimmed(self):
        # 8.14 is not representable; repr would show 8.140000000000001.
        self.assertEqual(_xls_cell(8.140000000000001), "8.14")

    def test_sum_of_tenths_reads_as_expected(self):
        self.assertEqual(_xls_cell(0.1 + 0.2), "0.3")

    def test_plain_decimal_is_unchanged(self):
        self.assertEqual(_xls_cell(99999.99), "99999.99")

    def test_negative_and_string_pass_through(self):
        self.assertEqual(_xls_cell(-3.5), "-3.5")
        self.assertEqual(_xls_cell("文本"), "文本")


class SheetTabTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # 全进程共用一个根窗口，用例之间不销毁重建。
        self.root = test_window()
        self.app = PeekTableApp(self.root)
        self.app.load_path(str(make_xls(Path(self.tmp.name) / "a.xls")))

    def tearDown(self):
        self.app._close_source()
        self.tmp.cleanup()

    def _labels(self):
        return [w for w in self.app.sheet_frame.winfo_children() if isinstance(w, ttk.Label)]

    def test_one_label_after_initial_render(self):
        self.assertEqual(len(self._labels()), 1)

    def test_label_does_not_duplicate_on_rebuild(self):
        for _ in range(3):
            self.app._render_sheet_tabs(self.app.source.info)
        self.assertEqual(len(self._labels()), 1)

    def test_switch_is_ignored_while_one_is_in_flight(self):
        self.app._switching_sheet = True
        before = self.app.current_sheet
        self.app.switch_sheet(self.app.source.info.sheets[1])
        self.assertEqual(self.app.current_sheet, before)
        self.app._switching_sheet = False

    def test_tabs_are_reenabled_after_switch(self):
        self.app.switch_sheet(self.app.source.info.sheets[1])
        states = {str(b.cget("state")) for b in self.app._sheet_buttons}
        self.assertEqual(states, {"normal"})
        self.assertFalse(self.app._switching_sheet)


if __name__ == "__main__":
    unittest.main()
