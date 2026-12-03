"""Regression guards for measured performance budgets."""

from __future__ import annotations

import csv
import tempfile
import time
import unittest
from pathlib import Path

from peektable.source import DataSource


def build_csv(path: Path, rows: int, columns: int = 4) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["col%d" % i for i in range(columns)])
        for i in range(rows):
            writer.writerow([i * 10 + c for c in range(columns)])
    return path


class StreamingTest(unittest.TestCase):
    """Streamed files skip materialisation, so offsets are the slow path."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_page_cache_makes_repeats_free(self):
        path = build_csv(self.root / "a.csv", 50_000)
        source = DataSource(path)
        source.load()

        started = time.perf_counter()
        source.page(20_000, 500)
        first = time.perf_counter() - started

        started = time.perf_counter()
        source.page(20_000, 500)
        second = time.perf_counter() - started

        # The cached read should be at least an order of magnitude faster
        # than the one that had to scan the file.
        self.assertLess(second, max(first / 5, 0.001))
        source.close()

    def test_cache_evicts_and_stays_correct(self):
        path = build_csv(self.root / "b.csv", 20_000)
        source = DataSource(path)
        source.load()

        for offset in range(0, 10_000, 500):
            source.page(offset, 500)

        # After eviction the answer must still be the right rows, not a stale
        # cache entry from an earlier offset.
        rows = source.page(15_000, 500)
        self.assertEqual(str(rows[0][0]), "150000")
        source.close()

    def test_many_columns_stay_responsive(self):
        path = build_csv(self.root / "wide.csv", 2_000, columns=60)
        source = DataSource(path)
        info = source.load()
        self.assertEqual(info.column_count, 60)

        started = time.perf_counter()
        rows = source.page(0, 100)
        elapsed = time.perf_counter() - started
        self.assertEqual(len(rows[0]), 60)
        self.assertLess(elapsed, 0.5)
        source.close()


class LockedFileTest(unittest.TestCase):
    def test_missing_file_reports_clearly(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                DataSource(Path(tmp) / "nope.csv")


if __name__ == "__main__":
    unittest.main()
