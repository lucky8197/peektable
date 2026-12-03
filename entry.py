"""Packaging entry point."""

import os
import sys
import time

_BOOT = time.perf_counter()
_dbg = os.environ.get("PEEKTABLE_DEBUG")

if _dbg:
    print("boot: python ready %.3fs" % (time.perf_counter() - _BOOT), file=sys.stderr)

# Imported separately under debug so the slow one is identifiable instead of
# hiding inside a single combined total.
import tkinter

if _dbg:
    print("boot: tkinter %.3fs" % (time.perf_counter() - _BOOT), file=sys.stderr)

from peektable.cli import main

if _dbg:
    print("boot: peektable.cli %.3fs" % (time.perf_counter() - _BOOT), file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
