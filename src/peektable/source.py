"""用统一接口访问本地表格文件。

界面层不知道底层是什么格式，一切都变成 DuckDB 表。格式相关的怪癖
（Excel 扩展、GBK 转码、JSON 推断）都关在这里。

小文件物化成内存表换取翻页速度，大文件直接查原文件以控制内存。
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

# 导入要 0.35 秒，推迟到真正打开文件时。
_duckdb = None


def _duck():
    global _duckdb
    if _duckdb is None:
        import duckdb as _module

        _duckdb = _module
    return _duckdb


def _duckdb_error():
    return _duck().Error


from .encoding import detect_encoding

__all__ = ["DataSource", "TableInfo", "UnsupportedFormat", "prewarm_excel"]

# 超过这个大小就直接查文件，不再物化成表。
MATERIALIZE_LIMIT_BYTES = 200 * 1024 * 1024

# 保留多少个已解析的 .xls 工作表（每个占一份临时 CSV）。
XLS_SHEET_CACHE_LIMIT = 8

# 测试里置为 True：后台复制耗时，且会让并行的用例互相拖慢。
BACKGROUND_DISABLED = False

# DuckDB 只认固定几个编码名，utf-8-sig 会被直接拒绝。
_DUCKDB_ENCODINGS = {
    "utf-8-sig": "utf-8",
    "utf8": "utf-8",
    "ascii": "utf-8",
    "gbk": "gb18030",
    "gb2312": "gb18030",
    "utf-16-le": "utf-16",
    "utf-16-be": "utf-16",
}


def _duckdb_encoding(name: str) -> str:
    """把 Python 的 codec 名字翻译成 DuckDB 的 CSV 读取器认的名字。"""
    return _DUCKDB_ENCODINGS.get(name.lower(), name)


EXCEL_EXTENSIONS = {".xlsx", ".xlsm"}
# DuckDB 读不了 .xls，先用 xlrd 读进临时表。
LEGACY_EXCEL_EXTENSIONS = {".xls"}
# 不含 .txt：纯文本没有列，打开只会得到一列散文，看起来像成功了。
TEXT_EXTENSIONS = {".csv", ".tsv"}
JSON_EXTENSIONS = {".json", ".ndjson", ".jsonl"}
COLUMNAR_EXTENSIONS = {".parquet"}


class UnsupportedFormat(ValueError):
    """本工具不会打开这个文件时抛出。"""


def prewarm_excel() -> float:
    """
    在打开工作簿前加载 Excel 扩展。

    首次使用 DuckDB 要现下载注册，联网下约 17 秒。
    """
    started = time.perf_counter()
    try:
        connection = _duck().connect(database=":memory:")
        try:
            connection.execute("LOAD excel").fetchall()
        except _duckdb_error():
# 未安装时先 INSTALL 再 LOAD。
            connection.execute("INSTALL excel").fetchall()
            connection.execute("LOAD excel").fetchall()
        finally:
            connection.close()
    except Exception:
# 离线或版本不支持：留给真正用 .xlsx 时报错。
        pass
    return time.perf_counter() - started


def _xlsx_sheet_names(path: Path) -> List[str]:
    """
    直接从工作簿 XML 读表名。

    用 openpyxl 列一份 34 MB 工作簿要 54 秒。
    """
    import re
    import zipfile

    try:
        with zipfile.ZipFile(path) as archive:
            with archive.open("xl/workbook.xml") as handle:
                data = handle.read(512 * 1024).decode("utf-8", "replace")
        return re.findall(r'<sheet[^>]*name="([^"]+)"', data)
    except (OSError, KeyError, zipfile.BadZipFile):
# 解不出时退回 openpyxl。
        try:
            from openpyxl import load_workbook
        except ImportError:
            return []
        try:
            workbook = load_workbook(path, read_only=True)
            try:
                return list(workbook.sheetnames)
            finally:
                workbook.close()
        except Exception:
            return []


def _looks_tabular(path: Path, encoding: str = "utf-8") -> bool:
    """判断文本是否真的像表。"""
    try:
        with open(path, encoding=encoding, errors="replace") as handle:
            rows = []
            for _ in range(20):
                line = handle.readline()
                if not line:
                    break
                rows.append(line)
    except OSError:
        return True  # let the reader surface the real error

    if len(rows) < 2:
        return False

    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    multi = sum(1 for line in rows if delimiter in line)
    return multi >= max(1, len(rows) // 2)


@dataclass
class TableInfo:
    """加载一次文件所了解到的一切。"""

    path: Path
    columns: List[str]
    row_count: int
    encoding: str
    encoding_confidence: float
    materialized: bool
    load_seconds: float
    sheets: List[str] = field(default_factory=list)

    @property
    def column_count(self) -> int:
        return len(self.columns)


def _quote(value: str) -> str:
    """为 SQL 引用一个字符串字面量。"""
    return "'" + str(value).replace("'", "''") + "'"


class DataSource:
    """对一个本地表格文件的统一访问入口。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        if not self.path.exists():
            raise FileNotFoundError("file not found: " + str(self.path))
# Excel 打开着的文件带字节范围锁，早拦比后面读 CSV 失败更好查。
        try:
            with open(self.path, "rb") as probe:
                probe.read(1)
        except PermissionError as exc:
            raise PermissionError(
                "cannot read " + self.path.name + ": it is locked by another program"
                " (close it in Excel and try again)"
            ) from exc

        ext = self.path.suffix.lower()
        self.kind = self._kind_for(ext)
# 有名内存库而非 ":memory:"，后者只属于单个连接，后台物化要第二条连接。
        self._db_name = "peektable_" + uuid.uuid4().hex
        self.conn = _duck().connect(database=self._db_name)
        self._lock = threading.Lock()

        self.info: Optional[TableInfo] = None
        self._encodings: dict = {}
        self._transcoded: Optional[Path] = None
        self._page_cache: dict = {}
        self._xls_sheets: List[str] = []
        self._xls_handle = None
# 已解析的工作表，按表名索引，有数量上限。
        self._xls_sheet_cache: dict = {}
        self._materializing = False
        self._closing = False

    @staticmethod
    def _kind_for(ext: str) -> str:
        if ext in EXCEL_EXTENSIONS:
            return "excel"
        if ext in LEGACY_EXCEL_EXTENSIONS:
            return "xls"
        if ext in TEXT_EXTENSIONS:
            return "text"
        if ext in JSON_EXTENSIONS:
            return "json"
        if ext in COLUMNAR_EXTENSIONS:
            return "parquet"
        raise UnsupportedFormat(
            "unsupported file type: " + ext + " (supported: csv, tsv, xlsx, json, parquet)"
        )


    def list_sheets(self) -> List[str]:
        """
        工作簿的表名，其他格式返回空。

        DuckDB 不支持列表名，xlsx 读 zip、xls 用 xlrd。
        """
        if self.kind == "xls":
# 复用加载时记下的名字，避免二次打开工作簿。
            return list(self._xls_sheets)

        if self.kind != "excel":
            return []
        return _xlsx_sheet_names(self.path)

    def load(self, sheet: Optional[str] = None) -> TableInfo:
        """打开文件。切换工作表时可以再次调用。"""
        started = time.perf_counter()
        size = self.path.stat().st_size
# Excel 一律走流式，见 _load_excel。
        materialize = size <= MATERIALIZE_LIMIT_BYTES and self.kind != "excel"

        self._page_cache.clear()
        with self._lock:
            self._drop_table()
            encoding = ""
            confidence = 1.0
            if self.kind == "text":
                guess = detect_encoding(self.path)
                encoding, confidence = guess.encoding, guess.confidence

            if self.kind == "text":
                if not _looks_tabular(self.path, encoding):
# 已经是 .csv，所以建议说的是分隔符而不是后缀。
                    raise UnsupportedFormat(
                        "这不是表格文件：" + self.path.name
                        + "\n\n文件里没有找到稳定的分隔符（逗号或制表符），"
                        "看起来是纯文本。\n本工具只打开有列的表格，请确认文件内容。"
                    )
                self._load_text(encoding, materialize)
            elif self.kind == "excel":
                self._load_excel(sheet)
            elif self.kind == "xls":
                self._load_xls(sheet)
            elif self.kind == "json":
                self._load_json(materialize)
            else:
                self._load_parquet(materialize)

            columns = self._columns()
# 计数很贵（20 万行约 0.8 秒），视图先报 -1，后台补。
            rows = self._count() if materialize else -1

        elapsed = time.perf_counter() - started
        self.info = TableInfo(
            path=self.path,
            columns=columns,
            row_count=rows,
            encoding=encoding,
            encoding_confidence=confidence,
            materialized=materialize,
            load_seconds=round(elapsed, 3),
# xls 也要报工作表列表，界面靠它生成切换按钮。
            sheets=self.list_sheets() if self.kind in ("excel", "xls") else [],
        )
        return self.info

    def _load_text(self, encoding: str, materialize: bool) -> None:
        # 非 UTF-8 输入先转码到临时文件。原位解码打开最快但每次查询都要
        # 重新解码，翻页不可用；物化要 1.3 GB。临时副本只解码一次。
        duck_encoding = _duckdb_encoding(encoding)
        if duck_encoding != "utf-8":
            read_path = self._transcode(encoding)
            source = "read_csv_auto(" + _quote(str(read_path)) + ")"
        else:
            source = "read_csv_auto(" + _quote(str(self.path)) + ")"
        if materialize:
            self._exec("CREATE TABLE t AS SELECT * FROM " + source)
        else:
            self._exec("CREATE VIEW t AS SELECT * FROM " + source)

    def _transcode(self, encoding: str) -> Path:
        """
        转成 UTF-8 临时副本并返回路径，按源文件路径和 mtime 缓存。

        关闭时删除，启动时清扫残留。
        """
        import tempfile

        target = _temp_dir() / (
            "peektable-utf8-" + str(abs(hash((str(self.path), self.path.stat().st_mtime)))) + ".csv"
        )
        if target.exists():
            self._transcoded = target
            return target

# 分块转码，内存不随文件增长。
        import shutil as _shutil

        with open(self.path, "r", encoding=encoding, errors="replace") as src, open(
            target, "w", encoding="utf-8", newline=""
        ) as dst:
            _shutil.copyfileobj(src, dst, 1024 * 1024)

        self._transcoded = target
        _TRANSCODE_FILES.add(target)
        return target

    def materialize_in_background(self, callback=None) -> None:
        """
        在后台把视图建成表。

        流式视图每翻到深处都要重读文件（第 301 页 6.2 秒），物化后每页 10ms。
        """
        if self.info is None or self.info.materialized:
            return
        if self._materializing or self._closing or BACKGROUND_DISABLED:
            return
        self._materializing = True

        def worker():
# 用独立连接：CREATE TABLE 期间持写锁，共用连接会报 connection is busy。
            other = None
            try:
                other = _duck().connect(database=self._db_name)
                other.execute("CREATE TABLE t_fast AS SELECT * FROM t")
                other.execute("DROP VIEW t")
                other.execute("ALTER TABLE t_fast RENAME TO t")
                other.close()
                other = None
                self.info.materialized = True
                self._page_cache.clear()
                ok = True
            except Exception:
                ok = False
            finally:
                if other is not None:
                    try:
                        other.close()
                    except Exception:
                        pass
                self._materializing = False
                # 只调一次，否则界面提示会重复。
                if callback is not None:
                    try:
                        callback(ok)
                    except Exception:
                        pass

        threading.Thread(target=worker, daemon=True).start()

    def _load_excel(self, sheet: Optional[str]) -> None:
# 建成视图而非物化：建表要 1.2 秒，视图让首屏 0.05 秒就能出来。
        args = _quote(str(self.path)) + ", all_varchar=true"
        if sheet:
            args += ", sheet=" + _quote(sheet)
        self._exec("CREATE VIEW t AS SELECT * FROM read_xlsx(" + args + ")")

    def _xls_book(self):
        """打开旧版工作簿并留住它，供后续切换工作表复用。"""
        if self._xls_handle is None:
            import xlrd

            self._xls_handle = xlrd.open_workbook(str(self.path), on_demand=True)
        return self._xls_handle

    def _xls_memory_guard(self) -> None:
        """
        拒绝会吃光内存的 .xls。

        xlrd 要整份载入，958 MB 峰值 1175 MB，超出可用就提前报错。
        """
        try:
            import xlrd  # noqa: F401
        except ImportError:
            return

        size = self.path.stat().st_size
        needed = int(size * 1.3)
        available = _available_memory()
        if available is not None and needed > available:
            raise UnsupportedFormat(
                "这个 .xls 文件太大，打开需要约 %.1f GB 内存，"
                "当前可用只有 %.1f GB。\n\n"
                "建议：用 Excel 或 WPS 打开后另存为 .xlsx，"
                "再回来查看。.xlsx 是按需读取的，不需要整份载入内存。"
                % (needed / 1024 ** 3, available / 1024 ** 3)
            )

    def _load_xls(self, sheet: Optional[str]) -> None:
        """
        把 .xls 的某张表读进内存表。

        工作簿对象一直留着，否则每次切换都要重新打开。
        """
        try:
            import xlrd
        except ImportError as exc:
            raise UnsupportedFormat(
                "reading .xls requires xlrd; install it with: pip install xlrd"
            ) from exc

        self._xls_memory_guard()

        cache_key = sheet or ""
        rows_csv = self._xls_sheet_cache.get(cache_key)
        if rows_csv is None or not rows_csv.exists():
            rows_csv = self._extract_xls_sheet(sheet)
            self._xls_sheet_cache[cache_key] = rows_csv
            while len(self._xls_sheet_cache) > XLS_SHEET_CACHE_LIMIT:
                stale = self._xls_sheet_cache.pop(next(iter(self._xls_sheet_cache)))
                try:
                    stale.unlink(missing_ok=True)
                except OSError:
                    pass

        self._exec(
            "CREATE TABLE t AS SELECT * FROM read_csv_auto("
            + _quote(str(rows_csv))
            + ", header=true, all_varchar=true)"
        )

    def _extract_xls_sheet(self, sheet: Optional[str]):
        """
        把一张表写成临时 CSV 并返回路径。优先 calamine，缺失时退回 xlrd。
        """
        import csv
        import tempfile

        rows, columns = self._read_xls_rows(sheet)
        handle = tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False, encoding="utf-8", newline=""
        )
        try:
            writer = csv.writer(handle)
            writer.writerow(columns)
            writer.writerows(rows)
        finally:
            handle.close()
        return Path(handle.name)

    def _read_xls_rows(self, sheet: Optional[str]):
        """读出某张表的全部行和列名，优先走 calamine。"""
        try:
            from python_calamine import CalamineWorkbook
        except ImportError:
            return self._read_xls_rows_xlrd(sheet)

        try:
            book = CalamineWorkbook.from_path(str(self.path))
            try:
                names = book.sheet_names
                self._xls_sheets = list(names)
                if sheet and sheet in names:
                    data = book.get_sheet_by_name(sheet).to_python(skip_empty_area=False)
                else:
                    data = book.get_sheet_by_index(0).to_python(skip_empty_area=False)
            finally:
                book.close()
        except Exception:
            # 交给 xlrd 兜底。
            return self._read_xls_rows_xlrd(sheet)

        if not data:
            return [], []
        header = [_xls_cell(v) for v in data[0]]
        return [[_xls_cell(v) for v in row] for row in data[1:]], header

    def _read_xls_rows_xlrd(self, sheet: Optional[str]):
        """xlrd 兜底路径。"""
        book = self._xls_book()
        # 记下名单，list_sheets 就不用再开一次。
        self._xls_sheets = list(book.sheet_names())
        # 故意不关，否则切换工作表要重新打开；由 close() 释放。
        if sheet:
            sheet_obj = book.sheet_by_name(sheet)
        else:
            sheet_obj = book.sheet_by_index(0)

        values = [
            [_xls_cell(sheet_obj.cell_value(r, c)) for c in range(sheet_obj.ncols)]
            for r in range(sheet_obj.nrows)
        ]
        if not values:
            return [], []
        return values[1:], values[0]

    def _load_json(self, materialize: bool) -> None:
        source = "read_json_auto(" + _quote(str(self.path)) + ")"
        if materialize:
            self._exec("CREATE TABLE t AS SELECT * FROM " + source)
        else:
            self._exec("CREATE VIEW t AS SELECT * FROM " + source)

    def _load_parquet(self, materialize: bool) -> None:
        source = "read_parquet(" + _quote(str(self.path)) + ")"
        if materialize:
            self._exec("CREATE TABLE t AS SELECT * FROM " + source)
        else:
            self._exec("CREATE VIEW t AS SELECT * FROM " + source)

    def _drop_table(self) -> None:
        try:
            self._exec("DROP TABLE IF EXISTS t")
        except _duckdb_error():
            pass
        try:
            self._exec("DROP VIEW IF EXISTS t")
        except _duckdb_error():
            pass


    def _exec(self, sql: str, params: Sequence | None = None):
        cur = self.conn.execute(sql, params) if params else self.conn.execute(sql)
        return cur.fetchall()

    def _columns(self) -> List[str]:
        rows = self._exec("DESCRIBE t")
        return [row[0] for row in rows]

    def _count(self) -> int:
        rows = self._exec("SELECT count(*) FROM t")
        return int(rows[0][0])

    def clear_page_cache(self) -> None:
        """清空缓存的页。改变每页行数时必须调用。"""
        self._page_cache.clear()

    def count_rows(self) -> int:
        """数出总行数。对视图来说这是一次全表扫描。"""
        with self._lock:
            total = self._count()
        if self.info is not None:
            self.info.row_count = total
        return total

    def page(self, offset: int, limit: int) -> List[Tuple]:
        """
        一屏的行。

        流式文件要扫前面所有行，跳到末尾要两秒多，靠页缓存兜住来回翻。
        """
        key = (offset, limit, None, False, ())
        cached = self._page_cache.get(key)
        if cached is not None:
            return cached

        with self._lock:
            rows = self._exec("SELECT * FROM t LIMIT ? OFFSET ?", [limit, offset])

# 只留最近四页。
        self._page_cache[key] = rows
        while len(self._page_cache) > 4:
            self._page_cache.pop(next(iter(self._page_cache)))
        return rows

    def ordered_rows(
        self,
        offset: int,
        limit: int,
        sort_column: Optional[str] = None,
        descending: bool = False,
        filters: Optional[List[Tuple[str, str, str]]] = None,
        columns: Optional[Sequence[str]] = None,
    ) -> List[Tuple]:
        """
        某一页的行，筛选和排序都下推给 DuckDB，Python 侧只持有一页。
        """
        filters = self._valid_filters(filters)
        where_sql, params = self._build_where(filters)
        order_sql = ""
        if sort_column and self.info and sort_column in self.info.columns:
            order_sql = " ORDER BY " + _ident(sort_column)
            order_sql += " DESC" if descending else " ASC"

# 键必须带上排序和筛选，否则翻回某页会看到上一轮的结果。
        key = (offset, limit, sort_column, descending, tuple(filters or ()))
        cached = self._page_cache.get(key)
        if cached is not None:
            return cached

# 只取要渲染的列：200 列的表省掉约 93% 的数据，深偏移处快约 20%。
        select = "*"
        if columns:
            known = {c for c in self.info.columns} if self.info else set()
            keep = [c for c in columns if c in known]
            if keep and len(keep) < len(known):
                select = ", ".join(_ident(c) for c in keep)

        sql = "SELECT " + select + " FROM t" + where_sql + order_sql + " LIMIT ? OFFSET ?"
        with self._lock:
            rows = self._exec(sql, list(params) + [limit, offset])

        self._page_cache[key] = rows
        while len(self._page_cache) > 4:
            self._page_cache.pop(next(iter(self._page_cache)))
        return rows

    def _valid_filters(
        self, filters: Optional[List[Tuple[str, str, str]]]
    ) -> Optional[List[Tuple[str, str, str]]]:
        """
        丢掉指向不存在列的条件。

        切换工作表后残留条件会让 DuckDB 抛 BinderException。
        """
        if not filters or self.info is None:
            return filters
        known = set(self.info.columns)
        return [f for f in filters if f[0] in known]

    def count_filtered(self, filters: Optional[List[Tuple[str, str, str]]] = None) -> int:
        filters = self._valid_filters(filters)
        where_sql, params = self._build_where(filters)
        with self._lock:
            rows = self._exec("SELECT count(*) FROM t" + where_sql, params or None)
        return int(rows[0][0])

    @staticmethod
    def _build_where(filters: Optional[List[Tuple[str, str, str]]]) -> Tuple[str, List[str]]:
        """
        把 (列, 运算符, 值) 转成 WHERE 片段。

        运算符是封闭集合，值一律走绑定参数。
        """
        if not filters:
            return "", []
        clauses = []
        params: List[str] = []
        for column, operator, value in filters:
            if operator == "contains":
                clauses.append("CAST(" + _ident(column) + " AS VARCHAR) ILIKE ?")
                params.append("%" + value + "%")
            elif operator == "equals":
                clauses.append("CAST(" + _ident(column) + " AS VARCHAR) = ?")
                params.append(value)
            elif operator == "not_equals":
                clauses.append("CAST(" + _ident(column) + " AS VARCHAR) <> ?")
                params.append(value)
            elif operator == "gt":
                clauses.append("TRY_CAST(" + _ident(column) + " AS DOUBLE) > TRY_CAST(? AS DOUBLE)")
                params.append(value)
            elif operator == "lt":
                clauses.append("TRY_CAST(" + _ident(column) + " AS DOUBLE) < TRY_CAST(? AS DOUBLE)")
                params.append(value)
            elif operator == "not_empty":
                clauses.append(_ident(column) + " IS NOT NULL AND CAST(" + _ident(column) + " AS VARCHAR) <> ''")
            else:
                continue
        if not clauses:
            return "", []
        return " WHERE " + " AND ".join(clauses), params

    def search(self, needle: str, limit: int = 500) -> List[Tuple]:
        """任意列包含该针串的行，忽略大小写。"""
        if not needle or not self.info:
            return []
        clauses = [
            "CAST(" + _ident(c) + " AS VARCHAR) ILIKE ?" for c in self.info.columns
        ]
        where = " OR ".join(clauses)
        params = ["%" + needle + "%"] * len(clauses)
        sql = "SELECT * FROM t WHERE " + where + " LIMIT ?"
        with self._lock:
            return self._exec(sql, params + [limit])

    def close(self) -> None:
        # 通知还在跑的后台复制停下：它用的是第二个连接，否则会去碰一个已经
        # 关闭的数据库。
        self._closing = True
        # 清掉缓存的工作表 CSV。
        for cached in self._xls_sheet_cache.values():
            try:
                cached.unlink(missing_ok=True)
            except OSError:
                pass
        self._xls_sheet_cache.clear()

        if self._xls_handle is not None:
            try:
                self._xls_handle.release_resources()
            except Exception:
                pass
            self._xls_handle = None
        try:
            # 先 DROP 再 close：0.03 秒对 0.26 秒。
            self.conn.execute("DROP TABLE IF EXISTS t")
        except _duckdb_error():
            pass
        try:
            self.conn.close()
        except _duckdb_error():
            pass

        # 转码副本只服务本次会话。
        if self._transcoded is not None:
            try:
                self._transcoded.unlink(missing_ok=True)
            except OSError:
                pass
            self._transcoded = None


def _available_memory() -> Optional[int]:
    """可用物理内存字节数，取不到时返回 None。"""
    try:
        import ctypes
        import ctypes.wintypes as wt

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", wt.DWORD),
                ("dwMemoryLoad", wt.DWORD),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.ullAvailPhys)
    except Exception:
        pass
    return None


def _temp_dir() -> Path:
    """
    找一个能写的临时目录。
    """
    import tempfile

    candidates = []
    try:
        candidates.append(Path(tempfile.gettempdir()))
    except Exception:
        pass
    for env in ("TEMP", "TMP"):
        value = os.environ.get(env)
        if value:
            candidates.append(Path(value))
    candidates.append(Path.home() / ".peektable-tmp")

    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".peektable-write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return candidate
        except Exception:
            continue

    return Path(tempfile.gettempdir())


def _legacy_temp_dir() -> Path:
    """
    退回用的临时目录。
    """
    import tempfile

    try:
        return Path(tempfile.gettempdir())
    except Exception:
        return Path.cwd()


_TRANSCODE_FILES: set = set()


def _sweep_stale_transcodes() -> None:
    """删除残留的转码文件。"""
    try:
        cutoff = time.time() - 24 * 3600
        for stale in _temp_dir().glob("peektable-utf8-*.csv"):
            try:
                if stale.stat().st_mtime < cutoff:
                    stale.unlink(missing_ok=True)
            except OSError:
                continue
    except Exception:
        pass


_sweep_stale_transcodes()


def _xls_cell(value) -> str:
    """
    把 xlrd 单元格渲染成文本。

    xlrd 所有数字都返回浮点，整数要还原、浮点要裁掉噪声尾巴。
    """
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        # 15 位有效数字，刚好丢掉浮点噪声尾巴。
        text = "%.15g" % value
        return text
    return str(value)


def _ident(name: str) -> str:
    """为 SQL 引用一个列名。"""
    return '"' + name.replace('"', '""') + '"'
