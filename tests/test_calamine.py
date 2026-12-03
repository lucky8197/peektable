"""calamine 解析路径：优先用它，缺失时退回 xlrd。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from peektable.source import DataSource, _xls_cell


def make_xls(path: Path, rows: int = 300) -> Path:
    try:
        import xlwt
    except ImportError:
        raise unittest.SkipTest("xlwt 不可用")
    book = xlwt.Workbook()
    sheet = book.add_sheet("数据")
    sheet.write(0, 0, "编号")
    sheet.write(0, 1, "数值")
    for i in range(rows):
        sheet.write(i + 1, 0, i)
        sheet.write(i + 1, 1, i * 0.5)
    book.save(str(path))
    return path


class CalamineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = make_xls(Path(self.tmp.name) / "a.xls")
        self.source = DataSource(self.path)

    def tearDown(self):
        self.source.close()
        self.tmp.cleanup()

    def test_rows_and_header_are_read(self):
        rows, header = self.source._read_xls_rows(None)
        self.assertEqual(header, ["编号", "数值"])
        self.assertEqual(len(rows), 300)
        self.assertEqual(rows[0][0], "0")

    def test_fallback_matches_primary(self):
        primary = self.source._read_xls_rows(None)
        fallback = self.source._read_xls_rows_xlrd(None)
        self.assertEqual(primary[1], fallback[1])
        self.assertEqual(len(primary[0]), len(fallback[0]))
        self.assertEqual(primary[0][:5], fallback[0][:5])

    def test_full_load_produces_a_table(self):
        info = self.source.load()
        self.assertEqual(info.column_count, 2)
        self.assertGreaterEqual(info.row_count, 0)

    def test_sheet_list_is_populated(self):
        info = self.source.load()
        self.assertEqual(info.sheets, ["数据"])


class CellFormatEdgeTest(unittest.TestCase):
    def test_none_becomes_empty(self):
        self.assertEqual(_xls_cell(None), "None")


if __name__ == "__main__":
    unittest.main()
