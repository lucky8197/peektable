"""滚轮滚动：方向、步长、以及虚拟滚动下的行为。"""

from __future__ import annotations

import csv
import tempfile
import time
import unittest
from pathlib import Path

import tkinter as tk

from tests import test_window

from peektable.app import PAGE_SIZE, WHEEL_ROWS, PeekTableApp


def build(path: Path, rows: int = 400) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["编号", "名称"])
        for i in range(rows):
            writer.writerow([i, "值%d" % i])
    return path


class _Wheel:
    def __init__(self, delta):
        self.delta = delta


class WheelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # 全进程共用一个根窗口，用例之间不销毁重建。
        self.root = test_window()
        self.app = PeekTableApp(self.root)
        self.app.page_size = PAGE_SIZE
        self.app.var_page_size.set(PAGE_SIZE)
        self.app.load_path(str(build(Path(self.tmp.name) / "a.csv")))
        self.root.update()

    def tearDown(self):
        self.app._close_source()
        self.tmp.cleanup()

    def _first_row_number(self) -> int:
        items = self.app.tree.get_children()
        raw = self.app.tree.item(items[0], "values")[0]
        return int(raw.replace(",", ""))

    def test_handler_consumes_the_event(self):
        # 返回 "break" 才不会让 Tk 再按默认方式滚一次。
        self.assertEqual(self.app._on_wheel(_Wheel(-120)), "break")

    def test_scrolling_down_moves_forward(self):
        before = self._first_row_number()
        self.app._on_wheel(_Wheel(-120))
        self.root.update()
        self.assertGreater(self._first_row_number(), before)

    def test_scrolling_up_moves_backward(self):
        # 先滚下去，再滚回来。
        for _ in range(5):
            self.app._on_wheel(_Wheel(-120))
        self.root.update()
        before = self._first_row_number()
        self.app._on_wheel(_Wheel(120))
        self.root.update()
        self.assertLess(self._first_row_number(), before)

    def test_cannot_scroll_before_the_first_row(self):
        for _ in range(5):
            self.app._on_wheel(_Wheel(120))
        self.root.update()
        self.assertEqual(self._first_row_number(), 1)

    def test_step_size_is_visible_per_notch(self):
        # 每格必须能看出变化，否则用户会觉得滚轮没反应。
        self.assertGreaterEqual(WHEEL_ROWS, 2)

    def test_scroll_never_leaves_the_page_empty(self):
        # 滚到最底也不能出现空表。直接跳到末尾附近，不必真滚 200 次。
        self.app._scroll_to_row(max(0, len(self.app._view_rows) - 10))
        self.root.update()
        self.assertGreater(len(self.app.tree.get_children()), 0)


if __name__ == "__main__":
    unittest.main()
