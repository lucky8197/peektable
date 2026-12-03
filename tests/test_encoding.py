"""Tests for encoding detection."""

from __future__ import annotations

import codecs
import tempfile
import unittest
from pathlib import Path

from peektable.encoding import detect_encoding, looks_like_utf8


class DetectEncodingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name: str, data: bytes) -> Path:
        path = self.root / name
        path.write_bytes(data)
        return path

    def test_plain_utf8(self):
        path = self.write("a.csv", "订单号,客户\nORD0001,张三\n".encode("utf-8"))
        guess = detect_encoding(path)
        self.assertEqual(guess.encoding, "utf-8")
        self.assertGreater(guess.confidence, 0.9)

    def test_utf8_bom(self):
        path = self.write("bom.csv", codecs.BOM_UTF8 + "订单号,客户\n".encode("utf-8"))
        guess = detect_encoding(path)
        self.assertEqual(guess.encoding, "utf-8-sig")
        self.assertEqual(guess.confidence, 1.0)
        self.assertIn("字节序", guess.reason)

    def test_utf16_bom(self):
        path = self.write("u16.csv", "订单号,客户\n".encode("utf-16"))
        guess = detect_encoding(path)
        self.assertTrue(guess.encoding.startswith("utf-16"))

    def test_gbk_is_detected(self):
        path = self.write("gbk.csv", "订单号,客户,金额\nORD001,张三,100\nORD002,李四,200\n".encode("gbk"))
        guess = detect_encoding(path)
        self.assertIn(guess.encoding, ("gb18030", "gbk"))
        self.assertGreater(guess.confidence, 0.5)
        self.assertFalse(guess.is_utf8)

    def test_gbk_with_long_chinese_content(self):
        rows = ["订单号,客户,地址"]
        for i in range(200):
            rows.append("ORD%04d,客户%d,北京市朝阳区某路%d号" % (i, i, i))
        path = self.write("long.csv", "\n".join(rows).encode("gbk"))
        guess = detect_encoding(path)
        self.assertIn(guess.encoding, ("gb18030", "gbk"))

    def test_empty_file(self):
        path = self.write("empty.csv", b"")
        guess = detect_encoding(path)
        self.assertEqual(guess.encoding, "utf-8")
        self.assertEqual(guess.reason, "空文件")

    def test_ascii_only(self):
        path = self.write("ascii.csv", b"id,name,value\n1,test,100\n")
        guess = detect_encoding(path)
        self.assertEqual(guess.encoding, "utf-8")

    def test_looks_like_utf8_helper(self):
        self.assertTrue(looks_like_utf8("中文".encode("utf-8")))
        self.assertFalse(looks_like_utf8("中文".encode("gbk")))

    def test_needs_conversion_flag(self):
        utf8 = self.write("u.csv", "中文".encode("utf-8"))
        gbk = self.write("g.csv", "中文".encode("gbk"))
        self.assertFalse(detect_encoding(utf8).needs_conversion)
        self.assertTrue(detect_encoding(gbk).needs_conversion)


if __name__ == "__main__":
    unittest.main()
