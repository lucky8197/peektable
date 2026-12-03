"""Sheet switching must reuse parsed work, not redo it."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from peektable.source import XLS_SHEET_CACHE_LIMIT


def make_xls(path: Path, sheets: int = 3, rows: int = 200) -> Path:
    try:
        import xlwt
    except ImportError:
        raise unittest.SkipTest("xlwt not installed")
    book = xlwt.Workbook()
    for s in range(sheets):
        sheet = book.add_sheet("表%d" % (s + 1))
        sheet.write(0, 0, "编号")
        sheet.write(0, 1, "名称")
        for i in range(rows):
            sheet.write(i + 1, 0, i)
            sheet.write(i + 1, 1, "值%d" % i)
    book.save(str(path))
    return path


class SheetCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = make_xls(Path(self.tmp.name) / "a.xls")
        from peektable.source import DataSource

        self.source = DataSource(self.path)
        self.source.load()

    def tearDown(self):
        self.source.close()
        self.tmp.cleanup()

    def test_all_sheets_are_listed(self):
        self.assertEqual(len(self.source.info.sheets), 3)

    def test_switching_records_the_sheet(self):
        second = self.source.info.sheets[1]
        info = self.source.load(sheet=second)
        self.assertEqual(info.row_count, 200)

    def test_revisit_uses_the_cache(self):
        names = self.source.info.sheets
        self.source.load(sheet=names[0])
        cached = len(self.source._xls_sheet_cache)
        self.source.load(sheet=names[1])
        self.assertGreater(len(self.source._xls_sheet_cache), cached)
        # Revisiting must not add a new cache entry.
        before = len(self.source._xls_sheet_cache)
        self.source.load(sheet=names[0])
        self.assertEqual(len(self.source._xls_sheet_cache), before)

    def test_cache_is_bounded(self):
        self.assertLessEqual(XLS_SHEET_CACHE_LIMIT, 16)

    def test_close_removes_cached_files(self):
        names = self.source.info.sheets
        self.source.load(sheet=names[0])
        paths = list(self.source._xls_sheet_cache.values())
        self.assertTrue(all(p.exists() for p in paths))
        self.source.close()
        self.assertTrue(all(not p.exists() for p in paths))
        # Restore an empty source so tearDown's close() is harmless.
        from peektable.source import DataSource

        self.source = DataSource(self.path)


if __name__ == "__main__":
    unittest.main()
