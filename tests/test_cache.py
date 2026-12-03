"""Cache correctness and column projection."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from peektable.source import DataSource


def build(path: Path, rows: int = 60) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["编号", "城市", "分数"])
        for i in range(rows):
            writer.writerow([i, ("北京", "上海", "广州")[i % 3], (rows - i) * 10])
    return path


class CacheCorrectnessTest(unittest.TestCase):
    """The page cache must key on everything that changes the result."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = build(Path(self.tmp.name) / "a.csv")
        self.source = DataSource(self.path)
        self.source.load()

    def tearDown(self):
        self.source.close()
        self.tmp.cleanup()

    def test_sort_does_not_leak_into_unsorted_query(self):
        plain = self.source.ordered_rows(0, 3)
        self.source.ordered_rows(0, 3, sort_column="分数", descending=True)
        again = self.source.ordered_rows(0, 3)
        self.assertEqual(plain, again)

    def test_two_sort_directions_coexist(self):
        asc = self.source.ordered_rows(0, 3, sort_column="分数")
        desc = self.source.ordered_rows(0, 3, sort_column="分数", descending=True)
        self.assertLess(int(asc[0][2]), int(desc[0][2]))

    def test_filtered_and_unfiltered_coexist(self):
        plain = self.source.ordered_rows(0, 3)
        filtered = self.source.ordered_rows(0, 3, filters=[("城市", "equals", "北京")])
        self.assertTrue(all(row[1] == "北京" for row in filtered))
        self.assertEqual(self.source.ordered_rows(0, 3), plain)

    def test_same_sort_different_pages_are_distinct(self):
        first = self.source.ordered_rows(0, 2, sort_column="分数", descending=True)
        second = self.source.ordered_rows(2, 2, sort_column="分数", descending=True)
        self.assertNotEqual(first, second)
        self.assertGreater(int(first[0][2]), int(second[0][2]))


class ProjectionTest(unittest.TestCase):
    """Querying a subset of columns must still return the right values."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = build(Path(self.tmp.name) / "b.csv")
        self.source = DataSource(self.path)
        self.source.load()

    def tearDown(self):
        self.source.close()
        self.tmp.cleanup()

    def test_projection_returns_only_requested_columns(self):
        rows = self.source.ordered_rows(0, 3, columns=["城市", "分数"])
        self.assertEqual(len(rows[0]), 2)
        self.assertEqual(rows[0][0], "北京")

    def test_projection_preserves_order(self):
        rows = self.source.ordered_rows(0, 1, columns=["分数", "城市"])
        self.assertEqual(len(rows[0]), 2)
        self.assertGreater(int(rows[0][0]), 0)
        self.assertIn(rows[0][1], ("北京", "上海", "广州"))

    def test_projection_with_sort_and_filter(self):
        rows = self.source.ordered_rows(
            0,
            3,
            sort_column="分数",
            descending=True,
            filters=[("城市", "equals", "上海")],
            columns=["城市", "分数"],
        )
        self.assertTrue(all(row[0] == "上海" for row in rows))

    def test_unknown_column_in_projection_is_ignored(self):
        rows = self.source.ordered_rows(0, 2, columns=["城市", "不存在"])
        self.assertEqual(len(rows[0]), 1)


if __name__ == "__main__":
    unittest.main()
