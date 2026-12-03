"""GUI tests driven through the widget tree, without a visible window."""

from __future__ import annotations

import csv
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from tests import test_window

from peektable.app import PAGE_SIZE, PeekTableApp


def build_csv(path: Path, rows: int, encoding: str = "utf-8") -> Path:
    with open(path, "w", newline="", encoding=encoding) as handle:
        writer = csv.writer(handle)
        writer.writerow(["订单号", "客户", "金额"])
        for i in range(rows):
            writer.writerow(["ORD%05d" % i, "客户%d" % (i % 40), i * 1.5])
    return path


# One interpreter for the whole module. Creating and destroying a Tk root per
# test leaves StringVar objects to be collected after their interpreter is
# gone, which prints "main thread is not in main loop" noise for every test
# and obscures a real failure when one appears.
_SHARED_ROOT: list = []


def get_root():
    """返回整个测试进程共用的根窗口。

    每个用例各建一个窗口再销毁，会留下悬空的 Tk 变量，进程退出时崩溃。
    """
    return test_window()

class AppTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.window = get_root()
        self.app = PeekTableApp(self.window)
        # Tests must not inherit whatever page size the developer picked: it
        # is restored from the real settings file at startup.
        self.app.page_size = PAGE_SIZE
        self.app.var_page_size.set(PAGE_SIZE)

    def tearDown(self):
        try:
            self.app._close_source()
        except tk.TclError:
            pass
        self.tmp.cleanup()

    def test_open_csv_populates_table(self):
        path = build_csv(self.root / "a.csv", 50)
        self.app.load_path(str(path))
        self.assertEqual(self.app.total_rows, 50)
        # 虚拟滚动只挂载可视区附近的行，不再是整页。
        self.assertGreater(len(self.app.tree.get_children()), 0)
        self.assertLessEqual(len(self.app.tree.get_children()), 50)
        # Three data columns plus the display-only row-number column.
        self.assertEqual(len(self.app.tree["columns"]), 4)
        self.assertEqual(self.app.tree["columns"][0], "行号")

    def test_gbk_file_shows_readable_chinese(self):
        path = build_csv(self.root / "g.csv", 20, encoding="gbk")
        self.app.load_path(str(path))
        self.assertEqual(self.app.total_rows, 20)
        self.assertIn("gb", self.app.var_status.get())

    def test_paging_moves_forward_and_back(self):
        path = build_csv(self.root / "a.csv", PAGE_SIZE * 3)
        self.app.load_path(str(path))
        self.assertIn("1 /", self.app.var_pager.get())
        self.app.next_page()
        self.assertIn("2 /", self.app.var_pager.get())
        self.app.prev_page()
        self.assertIn("1 /", self.app.var_pager.get())

    def test_last_page_does_not_overrun(self):
        path = build_csv(self.root / "a.csv", 10)
        self.app.load_path(str(path))
        self.app.next_page()
        self.assertIn("1 /", self.app.var_pager.get())

    def test_search_filters_rows(self):
        path = build_csv(self.root / "a.csv", 200)
        self.app.load_path(str(path))
        self.app.var_search.set("客户7")
        self.app.do_search()
        self.assertTrue(self.app.filtered_rows)
        self.assertLess(len(self.app.filtered_rows), 200)

    def test_clear_search_restores_full_view(self):
        path = build_csv(self.root / "a.csv", 200)
        self.app.load_path(str(path))
        self.app.var_search.set("客户7")
        self.app.do_search()
        self.app.clear_search()
        self.assertIsNone(self.app.filtered_rows)
        self.assertIn("1 /", self.app.var_pager.get())

    def test_jump_moves_to_requested_row(self):
        path = build_csv(self.root / "a.csv", PAGE_SIZE * 4)
        self.app.load_path(str(path))
        self.app.var_jump.set(str(self.app.page_size * 2 + 5))
        self.app.do_jump()
        self.assertIn("3 /", self.app.var_pager.get())

    def test_excel_sheets_are_listed_and_switchable(self):
        try:
            import openpyxl
        except ImportError:
            self.skipTest("openpyxl not installed")
        workbook = openpyxl.Workbook()
        first = workbook.active
        first.title = "一月"
        first.append(["客户", "金额"])
        for i in range(5):
            first.append(["客户%d" % i, i])
        second = workbook.create_sheet("二月")
        second.append(["客户", "金额"])
        second.append(["甲", 1])
        path = self.root / "s.xlsx"
        workbook.save(path)

        self.app.load_path(str(path))
        self.assertEqual(len(self.app._sheet_buttons), 2)
        self.assertEqual(self.app.current_sheet, "一月")

        self.app.switch_sheet("二月")
        self.assertEqual(self.app.current_sheet, "二月")
        self.assertEqual(self.app.source.count_rows(), 1)


if __name__ == "__main__":
    unittest.main()
