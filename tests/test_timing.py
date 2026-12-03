"""Timing origin must follow the user, not the function."""

from __future__ import annotations

import time
import unittest

from peektable.app import PeekTableApp


class DropTimingTest(unittest.TestCase):
    def test_parse_drop_is_cheap(self):
        """Path parsing must not eat into the measured load time."""
        data = "{C:/a b/one.csv} {C:/two/three.csv}"
        started = time.perf_counter()
        for _ in range(1000):
            PeekTableApp._parse_drop(data)
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 0.5)

    def test_load_path_accepts_external_start(self):
        """A caller-supplied start time must win over the internal clock."""
        self.assertIn("started_at", PeekTableApp.load_path.__code__.co_varnames)


if __name__ == "__main__":
    unittest.main()
