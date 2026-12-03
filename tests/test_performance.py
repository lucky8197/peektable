"""Performance regression guards.

These are not micro-benchmarks; they are the numbers the design promised in
the spec. If any of them regress by more than the stated factor, something in
the loading path changed shape and deserves a look.
"""

from __future__ import annotations

import csv
import tempfile
import time
import unittest
from pathlib import Path

from peektable.encoding import detect_encoding
from peektable.source import DataSource


def build_csv(path: Path, rows: int, encoding: str = "utf-8") -> Path:
    with open(path, "w", newline="", encoding=encoding) as handle:
        writer = csv.writer(handle)
        writer.writerow(["订单号", "客户", "金额", "状态"])
        for i in range(rows):
            writer.writerow(["ORD%07d" % i, "客户%d" % (i % 500), i * 1.5, "已完成"])
    return path


class PerformanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.rows = 200_000

    def tearDown(self):
        self.tmp.cleanup()

    def test_utf8_load_under_two_seconds(self):
        path = build_csv(self.root / "u.csv", self.rows)
        source = DataSource(path)
        started = time.perf_counter()
        info = source.load()
        elapsed = time.perf_counter() - started
        self.assertEqual(info.row_count, self.rows)
        self.assertLess(elapsed, 2.0, "UTF-8 load took %.2fs" % elapsed)
        source.close()

    def test_gbk_load_under_two_seconds(self):
        # The transcode-then-read path exists because DuckDB's own GBK
        # handling was 3.6x slower; this guards against that regression.
        path = build_csv(self.root / "g.csv", self.rows, encoding="gbk")
        source = DataSource(path)
        started = time.perf_counter()
        info = source.load()
        elapsed = time.perf_counter() - started
        self.assertEqual(info.row_count, self.rows)
        self.assertLess(elapsed, 2.0, "GBK load took %.2fs" % elapsed)
        source.close()

    def test_encoding_detection_under_half_second(self):
        path = build_csv(self.root / "g.csv", self.rows, encoding="gbk")
        started = time.perf_counter()
        guess = detect_encoding(path)
        elapsed = time.perf_counter() - started
        self.assertIn(guess.encoding, ("gb18030", "gbk"))
        self.assertLess(elapsed, 0.5, "detection took %.2fs" % elapsed)

    def test_page_fetch_under_50ms(self):
        path = build_csv(self.root / "u.csv", self.rows)
        source = DataSource(path)
        source.load()
        source.page(0, 100)  # warm the connection
        started = time.perf_counter()
        source.page(self.rows // 2, 100)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 0.05, "page fetch took %.3fs" % elapsed)
        source.close()


if __name__ == "__main__":
    unittest.main()
