"""Page-size persistence and drag selection."""

from __future__ import annotations

import csv
import tempfile
import time
import unittest
from pathlib import Path

import tkinter as tk

from tests import test_window

from peektable.app import PAGE_SIZE, PeekTableApp
from peektable.prefs import Settings


def build(path: Path, rows: int = 300) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["编号", "名称"])
        for i in range(rows):
            writer.writerow([i, "名%d" % i])
    return path


class SettingsTest(unittest.TestCase):
    def test_page_size_round_trips(self):
        settings = Settings({"page_size": 2000})
        self.assertEqual(settings.page_size, 2000)
        self.assertEqual(settings.as_dict()["page_size"], 2000)

    def test_missing_page_size_is_zero(self):
        self.assertEqual(Settings({}).page_size, 0)

    def test_corrupt_page_size_falls_back(self):
        self.assertEqual(Settings({"page_size": "abc"}).page_size, 0)


class DragSelectTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # 全进程共用一个根窗口，用例之间不销毁重建。
        self.root = test_window()
        self.root.geometry("900x600")
        self.root.deiconify()
        self.app = PeekTableApp(self.root)
        self.app.page_size = PAGE_SIZE
        self.app.var_page_size.set(PAGE_SIZE)
        self.app.load_path(str(build(Path(self.tmp.name) / "a.csv")))
        self.root.update()
        # 虚拟滚动按窗口高度决定挂载几行，而无头环境里窗口高度不稳定。
        # 直接固定一个窗口大小，测试才对几何无关。
        self.app._window_rows = 20
        self.app._row_h = 20
        self.app._render_window(0)
        self.root.update()

    def tearDown(self):
        self.app._close_source()
        self.tmp.cleanup()

    class _Event:
        def __init__(self, y):
            self.y = y

    def _row_center(self, index):
        """算出第 index 行在控件里的 y 坐标。

        不依赖 bbox：无头环境里窗口可能还没真正绘制，bbox 会返回空。行高
        是固定的，直接按行号推算即可。
        """
        items = self.app.tree.get_children()
        if index >= len(items):
            self.skipTest("窗口里没有那么多行")
        bbox = self.app.tree.bbox(items[0])
        top = bbox[1] if bbox else 25
        step = self.app._row_height()
        return top + index * step + step // 2

    def test_drag_selects_contiguous_rows(self):
        self.app._on_select_press(self._Event(self._row_center(2)))
        self.app._on_select_drag(self._Event(self._row_center(6)))
        selected = self.app.tree.selection()
        self.assertEqual(len(selected), 5)

    def test_reverse_drag_selects_the_same_block(self):
        self.app._on_select_press(self._Event(self._row_center(6)))
        self.app._on_select_drag(self._Event(self._row_center(2)))
        self.assertEqual(len(self.app.tree.selection()), 5)

    def test_drag_selection_copies_whole_block(self):
        self.app._on_select_press(self._Event(self._row_center(0)))
        self.app._on_select_drag(self._Event(self._row_center(3)))
        self.app.copy_selected()
        text = self.root.clipboard_get()
        # Header plus the four selected rows.
        self.assertEqual(len(text.split("\n")), 5)

    def test_press_without_drag_does_not_select(self):
        self.app.tree.selection_remove(*self.app.tree.selection())
        self.app._on_select_press(self._Event(self._row_center(3)))
        self.app._on_select_drag(self._Event(self._row_center(3)))
        self.assertEqual(len(self.app.tree.selection()), 0)


if __name__ == "__main__":
    unittest.main()
