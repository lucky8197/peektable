"""Memory guard for legacy .xls workbooks."""

from __future__ import annotations

import unittest

from peektable.source import _available_memory


class MemoryProbeTest(unittest.TestCase):
    def test_reports_positive_value(self):
        value = _available_memory()
        # None means the platform query failed; a real machine always reports
        # something positive.
        if value is not None:
            self.assertGreater(value, 0)

    def test_returns_int_or_none(self):
        value = _available_memory()
        self.assertTrue(value is None or isinstance(value, int))


class XlsGuardTest(unittest.TestCase):
    """The guard must refuse before the process is killed, not after."""

    def test_small_file_is_not_blocked(self):
        import tempfile
        from pathlib import Path

        from peektable.source import DataSource

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "small.xls"
            path.write_bytes(b"x" * 1024)  # 1 KB placeholder
            source = DataSource(path)
            # 1 KB * 1.3 is far below any real machine's free memory, so the
            # guard must let this through.
            source._xls_memory_guard()
            source.close()


if __name__ == "__main__":
    unittest.main()
