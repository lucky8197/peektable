"""Run the test suite with preferences redirected away from the real profile.

    python run_tests.py            # everything
    python run_tests.py -k filter  # only tests matching a substring

The app writes %APPDATA%\\peektable\\settings.json on every file open, so a
plain `python -m unittest` run rewrites the developer's recent-files list and
page size. This wrapper points that at a temp file first.
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main(argv: list[str]) -> int:
    # Must be set before peektable.prefs is imported for the first time.
    if "PEEKTABLE_SETTINGS" not in os.environ:
        tmp = Path(tempfile.mkdtemp(prefix="peektable-tests-"))
        os.environ["PEEKTABLE_SETTINGS"] = str(tmp / "settings.json")

    sys.path.insert(0, str(ROOT / "src"))

    # Background materialisation would start a thread per workbook and make
    # the suite slower than the thing it is testing.
    from peektable import source as _source

    _source.BACKGROUND_DISABLED = True

    loader = unittest.TestLoader()
    suite = loader.discover(str(ROOT / "tests"))

    if "-k" in argv:
        pattern = argv[argv.index("-k") + 1].lower()

        def keep(test) -> bool:
            return pattern in test.id().lower()

        def filter_suite(s):
            out = unittest.TestSuite()
            for item in s:
                if isinstance(item, unittest.TestSuite):
                    sub = filter_suite(item)
                    if sub.countTestCases():
                        out.addTest(sub)
                elif keep(item):
                    out.addTest(item)
            return out

        suite = filter_suite(suite)

    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
