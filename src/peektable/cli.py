"""命令行入口：不开窗口时也能看文件。

info / head / tail / find 四个子命令。
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import List, Sequence

from . import __version__
from .encoding import detect_encoding
from .source import DataSource, UnsupportedFormat


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="peektable",
        description="Inspect a table file without opening a spreadsheet.",
    )
    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    sub = parser.add_subparsers(dest="command", required=True)

    info = sub.add_parser("info", help="detect encoding, count rows, list columns")
    info.add_argument("path")

    peek = sub.add_parser("head", help="print the first rows")
    peek.add_argument("path")
    peek.add_argument("-n", "--rows", type=int, default=10)

    tail = sub.add_parser("tail", help="jump to the end to prove paging holds")
    tail.add_argument("path")
    tail.add_argument("-n", "--rows", type=int, default=10)

    find = sub.add_parser("find", help="search every column")
    find.add_argument("path")
    find.add_argument("needle")

    return parser


def _print_rows(columns: Sequence[str], rows: List[Sequence]) -> None:
    if not rows:
        print("(no rows)")
        return
    widths = [len(str(c)) for c in columns]
    for row in rows:
        for i, value in enumerate(row):
            widths[i] = max(widths[i], len(str(value)))
    header = "  ".join(str(c).ljust(widths[i]) for i, c in enumerate(columns))
    print(header)
    print("-" * len(header))
    for row in rows:
        print("  ".join(str(v).ljust(widths[i]) for i, v in enumerate(row)))


def _open(path: str) -> DataSource:
    source = DataSource(path)
    source.load()
    return source


def cmd_info(args: argparse.Namespace) -> int:
    path = Path(args.path)
    print("file      ", path)
    print("size      ", "%.1f MB" % (path.stat().st_size / 1024 / 1024))

    if path.suffix.lower() in (".csv", ".tsv", ".txt"):
        guess = detect_encoding(path)
        print("encoding  ", guess.encoding, "(%.0f%% confident, %s)" % (
            guess.confidence * 100, guess.reason))

    started = time.perf_counter()
    source = _open(args.path)
    elapsed = time.perf_counter() - started
    info = source.info

    print("rows      ", "{:,}".format(info.row_count))
    print("columns   ", info.column_count)
    print("loaded in ", "%.3fs" % elapsed)
    print("mode      ", "in-memory table" if info.materialized else "streamed from file")
    if info.sheets:
        print("sheets    ", ", ".join(info.sheets))
    print("column names:")
    for name in info.columns:
        print("  - " + name)

    source.close()
    return 0


def cmd_head(args: argparse.Namespace) -> int:
    source = _open(args.path)
    started = time.perf_counter()
    rows = source.page(0, args.rows)
    elapsed = time.perf_counter() - started
    _print_rows(source.info.columns, rows)
    print()
    print("first %d rows in %.3fs" % (len(rows), elapsed))
    source.close()
    return 0


def cmd_tail(args: argparse.Namespace) -> int:
    source = _open(args.path)
    total = source.info.row_count
    offset = max(0, total - args.rows)
    started = time.perf_counter()
    rows = source.page(offset, args.rows)
    elapsed = time.perf_counter() - started
    _print_rows(source.info.columns, rows)
    print()
    print("last %d rows (offset %s) in %.3fs" % (len(rows), "{:,}".format(offset), elapsed))
    source.close()
    return 0


def cmd_find(args: argparse.Namespace) -> int:
    source = _open(args.path)
    started = time.perf_counter()
    rows = source.search(args.needle)
    elapsed = time.perf_counter() - started
    _print_rows(source.info.columns, rows)
    print()
    print("%d matches in %.3fs" % (len(rows), elapsed))
    source.close()
    return 0


COMMANDS = {"info": cmd_info, "head": cmd_head, "tail": cmd_tail, "find": cmd_find}


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # 没有子命令就是“给我看看这个文件”，那是图形界面的活。把图形界面作为默认
    # 行为，能让打包出来的 exe 表现得像一个查看器，而不是一个恰好带窗口的命令
    # 行工具。
    if not argv or (len(argv) == 1 and not argv[0].startswith("-")):
        from .app import run

        return run(argv[0] if argv else None)

    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except UnsupportedFormat as exc:
        print("error: " + str(exc), file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print("error: " + str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        print("error: " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
