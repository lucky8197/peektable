"""工作表名必须从 zip 清单里读，而不是逐格解析。"""

from __future__ import annotations

import shutil
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

from peektable.source import _xlsx_sheet_names


WORKBOOK_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    "<sheets>{sheets}</sheets></workbook>"
)


def make_xlsx(path: Path, names=("表A", "表2"), rows: int = 100) -> Path:
    """直接拼 zip 而不是用 openpyxl：后者保存一个 5000 行的工作簿要 30 秒。"""
    entries = "".join(
        '<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (n, i + 1, i + 1)
        for i, n in enumerate(names)
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("xl/workbook.xml", WORKBOOK_XML.format(sheets=entries))
        sheet_xml = "<sheetData>" + ("<row><c><v>1</v></c></row>" * rows) + "</sheetData>"
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return path


class SheetNameTest(unittest.TestCase):
    """工作表名从 zip 的 XML 清单里读，不解析单元格。"""

    @classmethod
    def setUpClass(cls):
        # 不用 TemporaryDirectory：它的 cleanup 在本机要卡 30 秒（删文件时
        # 被杀软或索引服务占用），一个 5 个用例的测试文件就白等 60 秒。
        cls.root = Path(tempfile.mkdtemp(prefix="pkt-sheets-"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def test_reads_all_sheet_names(self):
        path = make_xlsx(self.root / "a.xlsx", names=("表A", "表2", "表3"))
        self.assertEqual(_xlsx_sheet_names(path), ["表A", "表2", "表3"])

    def test_chinese_names_survive(self):
        path = make_xlsx(self.root / "b.xlsx", names=("数据表",))
        self.assertIn("数据表", _xlsx_sheet_names(path))

    def test_is_fast_regardless_of_row_count(self):
        # 要守住的回归：openpyxl 读一份 34 MB 工作簿要 54 秒。
        big = make_xlsx(self.root / "big.xlsx", names=("表A",), rows=50000)
        started = time.perf_counter()
        names = _xlsx_sheet_names(big)
        elapsed = time.perf_counter() - started
        self.assertEqual(names, ["表A"])
        self.assertLess(elapsed, 0.5, "列工作表花了 %.2f 秒" % elapsed)

    def test_non_zip_falls_back_without_raising(self):
        path = self.root / "fake.xlsx"
        path.write_bytes(b"not a zip file")
        self.assertEqual(_xlsx_sheet_names(path), [])

    def test_missing_sheet_member_returns_empty(self):
        path = self.root / "nested.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("other.xml", "<x/>")
        self.assertEqual(_xlsx_sheet_names(path), [])


if __name__ == "__main__":
    unittest.main()
