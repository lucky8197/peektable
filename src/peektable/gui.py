"""启动入口：在图形界面里打开文件。"""

from __future__ import annotations

import sys

from .app import run


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    path = args[0] if args else None
    return run(path)


if __name__ == "__main__":
    raise SystemExit(main())
