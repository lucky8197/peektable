"""Tests for the DuckDB-backed data source."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from peektable.source import DataSource, UnsupportedFormat


def write_csv(path: Path, rows, encoding="utf-8") -> Path:
    with open(path, "w", newline="", encoding=encoding) as handle:
        writer = csv.writer(handle)
        for row in rows:
            writer.writerow(row)
    return path


class DataSourceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.rows = [["订单号", "客户", "金额"]]
        for i in range(500):
            self.rows.append(["ORD%05d" % i, "客户%d" % (i % 25), i * 1.5])

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_utf8_csv(self):
        path = write_csv(self.root / "a.csv", self.rows)
        source = DataSource(path)
        info = source.load()
        self.assertEqual(info.row_count, 500)
        self.assertEqual(info.columns, ["订单号", "客户", "金额"])
        self.assertTrue(info.materialized)
        source.close()

    def test_load_gbk_csv(self):
        path = write_csv(self.root / "g.csv", self.rows, encoding="gbk")
        source = DataSource(path)
        info = source.load()
        self.assertEqual(info.row_count, 500)
        rows = source.page(0, 3)
        self.assertEqual(rows[0][1], "客户0")
        source.close()

    def test_bom_csv_does_not_break(self):
        path = write_csv(self.root / "b.csv", self.rows, encoding="utf-8-sig")
        source = DataSource(path)
        info = source.load()
        self.assertEqual(info.row_count, 500)
        self.assertEqual(info.columns[0], "订单号")
        source.close()

    def test_page_and_offset(self):
        path = write_csv(self.root / "a.csv", self.rows)
        source = DataSource(path)
        source.load()
        first = source.page(0, 2)
        last = source.page(498, 2)
        self.assertEqual(first[0][0], "ORD00000")
        self.assertEqual(last[-1][0], "ORD00499")
        source.close()

    def test_search_across_columns(self):
        path = write_csv(self.root / "a.csv", self.rows)
        source = DataSource(path)
        source.load()
        hits = source.search("客户7")
        self.assertTrue(hits)
        self.assertTrue(all("客户7" in str(row[1]) for row in hits))
        source.close()

    def test_search_is_case_insensitive(self):
        rows = [["id", "name"], [1, "Alpha"], [2, "beta"]]
        path = write_csv(self.root / "c.csv", rows)
        source = DataSource(path)
        source.load()
        self.assertEqual(len(source.search("alpha")), 1)
        source.close()

    def test_empty_search_returns_nothing(self):
        path = write_csv(self.root / "a.csv", self.rows)
        source = DataSource(path)
        source.load()
        self.assertEqual(source.search(""), [])
        source.close()

    def test_unsupported_extension_raises(self):
        path = self.root / "x.bin"
        path.write_bytes(b"binary")
        with self.assertRaises(UnsupportedFormat):
            DataSource(path)

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            DataSource(self.root / "nope.csv")

    def test_excel_load_and_sheets(self):
        try:
            import openpyxl
        except ImportError:
            self.skipTest("openpyxl not installed")
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "订单"
        ws.append(["订单号", "商品"])
        for i in range(50):
            ws.append(["X%03d" % i, "商品%d" % i])
        second = wb.create_sheet("汇总")
        second.append(["月份", "总额"])
        second.append([1, 100])
        path = self.root / "t.xlsx"
        wb.save(path)

        source = DataSource(path)
        info = source.load()
        # Excel is streamed, so the row count is deferred: asking for it up
        # front would cost more than showing the first screen.
        self.assertEqual(info.row_count, -1)
        self.assertFalse(info.materialized)
        self.assertEqual(source.count_rows(), 50)
        self.assertIn("订单", info.sheets)
        self.assertIn("汇总", info.sheets)

        info2 = source.load(sheet="汇总")
        self.assertEqual(source.count_rows(), 1)
        self.assertEqual(info2.columns, ["月份", "总额"])
        source.close()


if __name__ == "__main__":
    unittest.main()
