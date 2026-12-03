"""File type gating."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from peektable.source import DataSource, UnsupportedFormat, _looks_tabular


class TabularCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_comma_separated_is_tabular(self):
        path = self.root / "a.csv"
        path.write_text("a,b,c\n1,2,3\n4,5,6\n", encoding="utf-8")
        self.assertTrue(_looks_tabular(path))

    def test_tab_separated_is_tabular(self):
        path = self.root / "a.tsv"
        path.write_text("a\tb\tc\n1\t2\t3\n", encoding="utf-8")
        self.assertTrue(_looks_tabular(path))

    def test_prose_is_not_tabular(self):
        path = self.root / "a.csv"
        path.write_text("这是一段纯文本\n没有任何分隔符\n第三行\n", encoding="utf-8")
        self.assertFalse(_looks_tabular(path))

    def test_single_line_is_not_tabular(self):
        path = self.root / "a.csv"
        path.write_text("只有一行\n", encoding="utf-8")
        self.assertFalse(_looks_tabular(path))

    def test_mixed_mostly_separated_is_tabular(self):
        path = self.root / "a.csv"
        path.write_text("a,b\n1,2\n3,4\n5,6\n", encoding="utf-8")
        self.assertTrue(_looks_tabular(path))


class RejectNonTabularTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_txt_extension_is_refused(self):
        path = self.root / "notes.txt"
        path.write_text("a,b\n1,2\n", encoding="utf-8")
        # Even though the content has commas, .txt is not offered as a
        # supported type; the message names the formats it does accept.
        with self.assertRaises(UnsupportedFormat) as ctx:
            DataSource(path)
        self.assertIn(".txt", str(ctx.exception))

    def test_csv_of_prose_is_refused_at_load(self):
        path = self.root / "notes.csv"
        path.write_text("这是纯文本\n第二行\n第三行\n", encoding="utf-8")
        source = DataSource(path)
        with self.assertRaises(UnsupportedFormat):
            source.load()
        source.close()

    def test_real_csv_still_loads(self):
        path = self.root / "data.csv"
        path.write_text("a,b\n1,2\n3,4\n", encoding="utf-8")
        source = DataSource(path)
        info = source.load()
        self.assertEqual(info.column_count, 2)
        source.close()


if __name__ == "__main__":
    unittest.main()
