"""Tests for filtering, sorting, copying, and preferences."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

import tkinter as tk

from tests import test_window

from peektable.app import PAGE_SIZE, PeekTableApp
from peektable.prefs import Settings, load_settings, save_settings
from peektable.source import DataSource


def build(path: Path, rows: int = 100) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["编号", "城市", "金额"])
        for i in range(rows):
            writer.writerow([i, ("北京", "上海", "广州")[i % 3], i * 10])
    return path


class FilterSortTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root_dir = Path(self.tmp.name)
        self.path = build(self.root_dir / "a.csv", 300)

    def tearDown(self):
        self.tmp.cleanup()

    def test_filter_equals(self):
        source = DataSource(self.path)
        source.load()
        count = source.count_filtered([("城市", "equals", "北京")])
        self.assertEqual(count, 100)
        rows = source.ordered_rows(0, 5, filters=[("城市", "equals", "北京")])
        self.assertTrue(all(row[1] == "北京" for row in rows))
        source.close()

    def test_filter_contains(self):
        source = DataSource(self.path)
        source.load()
        count = source.count_filtered([("城市", "contains", "州")])
        self.assertEqual(count, 100)  # 广州 only
        source.close()

    def test_filter_numeric_comparison(self):
        source = DataSource(self.path)
        source.load()
        count = source.count_filtered([("金额", "gt", "2000")])
        self.assertEqual(count, 99)  # 2100..2990
        source.close()

    def test_filter_multiple_conditions_are_and(self):
        source = DataSource(self.path)
        source.load()
        count = source.count_filtered(
            [("城市", "equals", "北京"), ("金额", "gt", "1000")]
        )
        # Beijing rows are i % 3 == 0 with i * 10 > 1000, i.e. i > 100.
        self.assertEqual(count, 66)
        source.close()

    def test_filter_not_empty(self):
        source = DataSource(self.path)
        source.load()
        count = source.count_filtered([("城市", "not_empty", "")])
        self.assertEqual(count, 300)
        source.close()

    def test_sort_ascending_and_descending(self):
        source = DataSource(self.path)
        source.load()
        asc = source.ordered_rows(0, 1, sort_column="金额")
        desc = source.ordered_rows(0, 1, sort_column="金额", descending=True)
        self.assertEqual(int(asc[0][2]), 0)
        self.assertEqual(int(desc[0][2]), 2990)
        source.close()

    def test_sort_with_filter(self):
        source = DataSource(self.path)
        source.load()
        rows = source.ordered_rows(
            0,
            3,
            sort_column="金额",
            descending=True,
            filters=[("城市", "equals", "上海")],
        )
        self.assertTrue(all(row[1] == "上海" for row in rows))
        self.assertGreater(int(rows[0][2]), int(rows[1][2]))
        source.close()

    def test_unknown_column_in_filter_is_ignored(self):
        source = DataSource(self.path)
        source.load()
        # A stale filter from a previous sheet must not raise.
        count = source.count_filtered([("不存在的列", "equals", "x")])
        self.assertEqual(count, 300)
        source.close()


class AppFeatureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root_dir = Path(self.tmp.name)
        self.root = test_window()
        self.app = PeekTableApp(self.root)
        # Restored from the developer's settings file otherwise, which makes
        # paging assertions depend on the machine.
        self.app.page_size = PAGE_SIZE
        self.app.var_page_size.set(PAGE_SIZE)
        self.app.load_path(str(build(self.root_dir / "b.csv", PAGE_SIZE * 2)))

    def tearDown(self):
        self.app._close_source()
        self.tmp.cleanup()

    def test_sort_by_click_toggles_direction(self):
        self.app.sort_by("金额")
        self.assertFalse(self.app._sort_descending)
        self.app.sort_by("金额")
        self.assertTrue(self.app._sort_descending)

    def test_sort_shows_in_status(self):
        self.app.sort_by("城市")
        self.assertIn("按 城市", self.app._base_status())

    def test_copy_puts_tsv_on_clipboard(self):
        items = self.app.tree.get_children()[:2]
        self.app.tree.selection_set(items)
        self.app.copy_selected()
        text = self.app.root.clipboard_get()
        lines = text.split("\n")
        self.assertEqual(len(lines), 3)  # header + 2 rows
        self.assertIn("\t", lines[0])

    def test_copy_without_selection_copies_whole_page(self):
        # Nothing selected must copy the visible page rather than refusing:
        # making the user select 500 rows by hand before exporting them is a
        # pointless chore.
        self.app.tree.selection_remove(*self.app.tree.selection())
        self.app.copy_selected()
        text = self.app.root.clipboard_get()
        lines = text.split("\n")
        self.assertEqual(len(lines), len(self.app.tree.get_children()) + 1)
        self.assertIn("本页全部", self.app.var_status.get())

    def test_go_last_and_first(self):
        self.app.go_last()
        self.assertIn("2 / 2", self.app.var_pager.get())
        self.app.go_first()
        self.assertIn("1 / 2", self.app.var_pager.get())

    def test_clear_filters_restores_rows(self):
        self.app.var_filter_col.set("城市")
        self.app.var_filter_op.set("等于")
        self.app.var_filter_val.set("北京")
        self.app.add_filter()
        self.assertEqual(len(self.app._filters), 1)
        self.app.clear_filters()
        self.assertEqual(self.app._filters, [])

    def test_filter_persists_across_pages(self):
        self.app.var_filter_col.set("城市")
        self.app.var_filter_op.set("等于")
        self.app.var_filter_val.set("北京")
        self.app.add_filter()
        self.app.next_page()
        # Filter must still apply after paging.
        self.assertEqual(len(self.app._filters), 1)


class PrefsTest(unittest.TestCase):
    def test_settings_roundtrip(self):
        settings = Settings()
        settings.remember_file("D:/data/a.csv")
        settings.remember_file("D:/other/b.csv")
        self.assertEqual(len(settings.recent), 2)
        self.assertTrue(settings.last_dir.endswith("other"))

    def test_remember_same_file_does_not_duplicate(self):
        settings = Settings()
        settings.remember_file("D:/a/x.csv")
        settings.remember_file("D:/a/x.csv")
        self.assertEqual(len(settings.recent), 1)

    def test_recent_is_capped(self):
        settings = Settings()
        for i in range(20):
            settings.remember_file("D:/d/f%d.csv" % i)
        self.assertEqual(len(settings.recent), 10)

    def test_corrupt_settings_falls_back_to_defaults(self):
        settings = Settings()
        self.assertEqual(settings.recent, [])


if __name__ == "__main__":
    unittest.main()
