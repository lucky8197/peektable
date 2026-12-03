"""Worker results must reach the UI thread."""

from __future__ import annotations

import csv
import tempfile
import time
import unittest
from pathlib import Path

import tkinter as tk

from tests import test_window

from peektable.app import PeekTableApp


def build(path: Path, rows: int = 500) -> Path:
    # Two columns, not one: a single-column file has no separator, so the
    # loader rejects it as prose and the test would hang on an error dialog.
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["编号", "名称"])
        for i in range(rows):
            writer.writerow([i, "值%d" % i])
    return path


class BackgroundCountTest(unittest.TestCase):
    """Tk refuses after() from a worker thread; results go through a queue."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        # 全进程共用一个根窗口，用例之间不销毁重建。
        self.root = test_window()
        self.app = PeekTableApp(self.root)

    def tearDown(self):
        self.app._close_source()
        self.tmp.cleanup()

    def test_count_result_reaches_the_status_bar(self):
        path = build(Path(self.tmp.name) / "a.csv", 700)
        self.app.load_path(str(path))
        # Pump the event loop until the background count lands.
        for _ in range(200):
            self.root.update()
            time.sleep(0.01)
            if self.app.total_rows >= 0:
                break
        self.assertEqual(self.app.total_rows, 700)
        self.assertNotIn("统计中", self.app.var_status.get())

    def test_queue_drain_is_idempotent(self):
        # Draining with nothing queued must not raise or stop the timer.
        self.app._drain_results()
        self.app._drain_results()


if __name__ == "__main__":
    unittest.main()
