"""Legacy .xls support.

.xls is a different binary format from .xlsx: DuckDB cannot open it and
openpyxl cannot read it. xlrd handles it, and the rows go through Arrow so
the insert crosses the Python/C++ boundary once instead of per row.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from peektable.source import DataSource


def build_xls(path: Path, rows: int = 2000) -> Path:
    try:
        import xlwt
    except ImportError:
        raise unittest.SkipTest("xlwt not installed")
    book = xlwt.Workbook()
    sheet = book.add_sheet("订单")
    sheet.write(0, 0, "订单号")
    sheet.write(0, 1, "客户")
    sheet.write(0, 2, "金额")
    for i in range(rows):
        sheet.write(i + 1, 0, "ORD%05d" % i)
        sheet.write(i + 1, 1, "客户%d" % (i % 50))
        sheet.write(i + 1, 2, i * 1.5)
    book.save(str(path))
    return path


class XlsTest(unittest.TestCase):
    def setUp(self):
        try:
            import xlrd  # noqa: F401
        except ImportError:
            self.skipTest("xlrd not installed")
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_xls(self):
        path = build_xls(self.root / "a.xls", 500)
        source = DataSource(path)
        info = source.load()
        self.assertEqual(info.row_count, 500)
        self.assertEqual(info.columns, ["订单号", "客户", "金额"])
        self.assertTrue(info.materialized)
        self.assertEqual(source.page(0, 1)[0][1], "客户0")
        source.close()

    def test_xls_integers_have_no_trailing_zero(self):
        path = build_xls(self.root / "b.xls", 10)
        source = DataSource(path)
        source.load()
        # xlrd reports every number as a float; 0.0 must read as 0, not 0.0.
        values = [row[2] for row in source.page(0, 3)]
        self.assertEqual(values[0], "0")
        self.assertEqual(values[1], "1.5")
        source.close()

    def test_xls_sheets_listed(self):
        path = build_xls(self.root / "c.xls", 5)
        source = DataSource(path)
        source.load()
        self.assertEqual(source.list_sheets(), ["订单"])
        source.close()


if __name__ == "__main__":
    unittest.main()
