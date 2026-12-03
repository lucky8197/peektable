"""外部修改检测、重新载入、窗口缩放。"""

from __future__ import annotations

import csv
import shutil
import tempfile
import time
import unittest
from pathlib import Path

import tkinter as tk

from peektable.app import PeekTableApp, _file_signature


def build(path: Path, rows: int = 100) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["编号", "名称"])
        for i in range(rows):
            writer.writerow([i, "值%d" % i])
    return path


def get_root():
    """复用同一个根窗口，避免反复新建 Tk 实例。"""
    try:
        return tk.Tk()
    except tk.TclError as exc:
        raise unittest.SkipTest("没有显示环境: " + str(exc))


class SignatureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pkt-sig-")
        self.path = build(Path(self.tmp) / "a.csv")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_signature_changes_when_file_grows(self):
        before = _file_signature(self.path)
        with open(self.path, "a", newline="", encoding="utf-8") as handle:
            csv.writer(handle).writerow([999, "新"])
        self.assertNotEqual(before, _file_signature(self.path))

    def test_missing_file_returns_none(self):
        self.assertIsNone(_file_signature(Path(self.tmp) / "nope.csv"))

    def test_same_file_keeps_signature(self):
        self.assertEqual(_file_signature(self.path), _file_signature(self.path))


class AppCase(unittest.TestCase):
    """带窗口的测试基类。

    每个用例用独立的 Tk 窗口，并在用例结束时销毁。共用同一个窗口的话，
    上一个用例留下的 StringVar 会在下一个用例里被 GC 回收，那时主循环
    已经不是同一个，Tk 会抛 "main thread is not in main loop"。
    """

    def _new_window(self):
        window = get_root()
        window.withdraw()
        window.geometry("900x600")
        return window

    def close_window(self):
        """收尾：关数据源、停定时器，但不销毁共享窗口。"""
        app = getattr(self, "app", None)
        if app is not None:
            for attr in ("_watch_job", "_resize_job", "_wheel_job", "_drain_job"):
                job = getattr(app, attr, None)
                if job is not None:
                    try:
                        self.root.after_cancel(job)
                    except tk.TclError:
                        pass
                    setattr(app, attr, None)
            try:
                app._closing = True
                app._close_source()
            except Exception:
                pass

    def settle(self, seconds: float = 0.4) -> None:
        end = time.time() + seconds
        while time.time() < end:
            self.root.update()
            time.sleep(0.02)


class WatchTest(AppCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pkt-watch-")
        self.path = build(Path(self.tmp) / "a.csv")
        self.root = self._new_window()
        self.app = PeekTableApp(self.root)
        self.app.load_path(str(self.path))
        self.root.update()

    def tearDown(self):
        if self.app._watch_job is not None:
            try:
                self.root.after_cancel(self.app._watch_job)
            except tk.TclError:
                pass
            self.app._watch_job = None
        self.close_window()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_watch_is_running_after_load(self):
        self.assertIsNotNone(self.app._watch_job)

    def test_load_records_the_signature(self):
        self.assertIsNotNone(self.app._file_signature)

    def test_external_change_is_detected(self):
        with open(self.path, "a", newline="", encoding="utf-8") as handle:
            csv.writer(handle).writerow([999, "新增"])
        self.app._check_file_change()
        self.assertTrue(self.app._file_changed)

    def test_hint_mentions_external_change(self):
        with open(self.path, "a", newline="", encoding="utf-8") as handle:
            csv.writer(handle).writerow([999, "新增"])
        self.app._check_file_change()
        self.assertIn("外部修改", self.app.var_status.get())

    def test_unchanged_file_raises_no_hint(self):
        self.app._check_file_change()
        self.assertFalse(self.app._file_changed)

    def test_refresh_picks_up_new_rows(self):
        before = self.app.total_rows
        with open(self.path, "a", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            for i in range(5):
                writer.writerow([1000 + i, "追加%d" % i])
        self.app.refresh_from_disk()
        self.root.update()
        self.assertEqual(self.app.total_rows, before + 5)

    def test_refresh_clears_the_changed_flag(self):
        with open(self.path, "a", newline="", encoding="utf-8") as handle:
            csv.writer(handle).writerow([999, "新增"])
        self.app._check_file_change()
        self.assertTrue(self.app._file_changed)
        self.app.refresh_from_disk()
        self.assertFalse(self.app._file_changed)


class VisibleRowsTest(AppCase):
    """一屏能显示多少行，决定滚到底看不看得到末行。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pkt-vis-")
        self.path = build(Path(self.tmp) / "a.csv", 300)
        # 用独立窗口：共用根窗口的话，前面用例改过的尺寸会带过来，几何又
        # 要真正绘制后才生效，结果依赖执行顺序。
        self.root = get_root()
        self.root.geometry("900x600")
        self.app = PeekTableApp(self.root)
        self.app.page_size = 300
        self.app.var_page_size.set(300)
        self.app.load_path(str(self.path))
        self.root.update()
        self.settle(0.3)

    def tearDown(self):
        self.close_window()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_visible_rows_is_positive(self):
        self.assertGreaterEqual(self.app._visible_rows(), 1)

    def test_scrolling_to_bottom_reveals_the_last_row(self):
        total = len(self.app._view_rows)
        self.app._on_tree_scroll("moveto", "1.0")
        self.root.update()
        items = self.app.tree.get_children()
        shown = [item for item in items if self.app.tree.bbox(item)]
        self.assertTrue(shown, "滚到底之后没有任何可见行")
        last = self.app.tree.item(shown[-1], "values")[0].replace(",", "")
        self.assertEqual(int(last), total)

    def test_mounted_rows_all_fit_in_the_viewport(self):
        self.app._on_tree_scroll("moveto", "1.0")
        self.root.update()
        items = self.app.tree.get_children()
        shown = [item for item in items if self.app.tree.bbox(item)]
        self.assertEqual(len(shown), len(items))


class ResizeTest(AppCase):
    """窗口变大后必须补足挂载的行，否则下面露白。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pkt-resize-")
        self.path = build(Path(self.tmp) / "a.csv", 400)
        self.root = self._new_window()
        self.root.geometry("900x500")
        self.app = PeekTableApp(self.root)
        self.app.page_size = 400
        self.app.var_page_size.set(400)
        self.app.load_path(str(self.path))
        self.root.update()

    def tearDown(self):
        self.close_window()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_growing_the_window_adds_rows(self):
        before = len(self.app.tree.get_children())
        self.root.geometry("1400x900")
        self.settle()
        after = len(self.app.tree.get_children())
        self.assertGreater(after, before, "窗口变大后没有补足挂载的行")

    def test_mounted_rows_match_the_visible_count(self):
        self.root.geometry("1400x900")
        self.settle()
        self.assertEqual(
            len(self.app.tree.get_children()),
            self.app._visible_rows(),
            "挂载行数与可见行数不一致，会露白或藏行",
        )


class MaterializeCallbackTest(unittest.TestCase):
    """物化完成只能回调一次。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="pkt-mat-")
        self.path = build(Path(self.tmp) / "a.csv", 200)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_callback_fires_exactly_once(self):
        from peektable.source import DataSource

        source = DataSource(self.path)
        try:
            info = source.load()
            if info.materialized:
                self.skipTest("这份数据已经物化，无需再建")
            calls = []
            source.materialize_in_background(lambda ok: calls.append(ok))
            end = time.time() + 20
            while time.time() < end and not calls:
                time.sleep(0.05)
            time.sleep(0.3)
            self.assertEqual(len(calls), 1, "回调被调用了 %d 次" % len(calls))
        finally:
            source.close()


class TimerCleanupTest(unittest.TestCase):
    """关闭窗口时必须取消所有定时器，否则 Tk 会报 invalid command name。"""

    def test_close_cancels_pending_jobs(self):
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest("没有显示环境: " + str(exc))
        tmp = tempfile.mkdtemp(prefix="pkt-close-")
        path = build(Path(tmp) / "a.csv", 50)
        app = PeekTableApp(root)
        app.load_path(str(path))
        root.update()
        jobs = [app._watch_job, app._resize_job, app._wheel_job, app._drain_job]
        self.assertTrue(any(j is not None for j in jobs), "定时器一个都没启动")
        # 关闭之后不应再有待执行的定时器，且不能抛异常。
        try:
            app._on_close()
        except tk.TclError:
            pass
        for attr in ("_watch_job", "_resize_job", "_wheel_job", "_drain_job"):
            self.assertIsNone(getattr(app, attr, None), attr + " 没有取消")
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
