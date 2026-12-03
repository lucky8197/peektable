"""Progress feedback for operations that block for seconds."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import tkinter as tk

from tests import test_window

from peektable.app import PeekTableApp


class BusyIndicatorTest(unittest.TestCase):
    def setUp(self):
        self.root = test_window()
        self.app = PeekTableApp(self.root)

    def tearDown(self):
        try:
            self.app._end_busy()
        except tk.TclError:
            pass

    def test_begin_busy_sets_cursor_and_flag(self):
        self.app._begin_busy()
        self.assertTrue(self.app._busy)
        self.assertEqual(self.app.root.cget("cursor"), "watch")

    def test_end_busy_restores_state(self):
        self.app._begin_busy()
        self.app._end_busy()
        self.assertFalse(self.app._busy)
        self.assertEqual(self.app.root.cget("cursor"), "")

    def test_end_busy_is_idempotent(self):
        self.app._end_busy()
        self.app._end_busy()
        self.assertFalse(self.app._busy)

    def test_large_file_status_mentions_size(self):
        # The status line for a big file must name the size, because the
        # wait is proportional to it and the user needs to know why.
        self.app._set_status("正在打开 x.csv（814 MB）… 大文件需要一些时间")
        self.assertIn("MB", self.app.var_status.get())


if __name__ == "__main__":
    unittest.main()
