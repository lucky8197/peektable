"""主窗口。

用 Tkinter 是为了体积小、启动快。
"""

from __future__ import annotations

import os
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, ttk
from typing import List, Optional, Sequence, Tuple

from . import __version__
from .encoding import detect_encoding
from .prefs import load_settings, save_settings
from .source import DataSource, TableInfo, UnsupportedFormat, prewarm_excel

try:
    from tkinterdnd2 import DND_FILES, TkinterDnD

    DND_AVAILABLE = True
except ImportError:
    DND_AVAILABLE = False
    DND_FILES = None
    TkinterDnD = None

__all__ = ["PeekTableApp", "run"]

APP_TITLE = "peektable"
PAGE_SIZE = 500

# 本模块内能取到的最早时间戳，只用于诊断。
_BOOT_TIME = time.perf_counter()

# 每页行数，在重绘开销和滚动距离之间取折中。
PAGE_SIZE_CHOICES = (100, 200, 500, 1000, 2000)

# 显示用的序号列，不参与排序和导出。
ROWNUM_COLUMN = "行号"

# 重绘开销与列数成正比，所以只挂载一屏列。
MAX_VISIBLE_COLUMNS = 14

# 双击自适应列宽的上限，防止长文本把其他列挤没。
COLUMN_FIT_MAX = 480

# 虚拟滚动挂载行数和估算行高。
VIRTUAL_ROWS = 60
ROW_HEIGHT = 25

# 文件变化检查间隔。stat 一次 0.16ms。
FILE_WATCH_MS = 1500

# 窗口尺寸变化的合并窗口。
RESIZE_MERGE_MS = 120

# 滚轮每个刻度滚多少行。
WHEEL_ROWS = 3

# 界面线程取工作线程结果的间隔。
RESULT_POLL_MS = 120

# 只接受表格格式。.txt 没有列，打开只会得到一列散文。
SUPPORTED = [
    ("表格文件", "*.csv *.tsv *.xlsx *.xlsm *.xls *.json *.ndjson *.jsonl *.parquet"),
    ("CSV / TSV", "*.csv *.tsv"),
    ("Excel", "*.xlsx *.xlsm *.xls"),
    ("JSON", "*.json *.ndjson *.jsonl"),
    ("Parquet", "*.parquet"),
]

FILTER_OPERATORS = [
    ("包含", "contains"),
    ("等于", "equals"),
    ("不等于", "not_equals"),
    ("大于", "gt"),
    ("小于", "lt"),
    ("非空", "not_empty"),
]

# 超过这个耗时就显示"还在处理"提示。
SLOW_LOAD_SECONDS = 1.5


class PeekTableApp:
    """主应用窗口。"""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.source: Optional[DataSource] = None
        self.root.title(APP_TITLE)

        self.settings = load_settings()
        if self.settings.window_geometry:
            try:
                self.root.geometry(self.settings.window_geometry)
            except tk.TclError:
                self.root.geometry("1100x680")
        else:
            self.root.geometry("1100x680")
        self.root.minsize(720, 420)

        self.page = 0
        self.total_rows = 0
        self.filtered_rows: Optional[List[Tuple]] = None
        self.current_sheet: Optional[str] = None
        self._busy = False
        self._load_seconds = 0.0
        self._sort_column: Optional[str] = None
        self._sort_descending = False
        self._col_offset = 0
        self.page_size = PAGE_SIZE
        self._drag_anchor = None
# 工作线程往这里放结果，界面线程定时取。
        self._result_queue: "queue.Queue" = queue.Queue()
        self._switching_sheet = False
        self._filters: List[Tuple[str, str, str]] = []
        self._filtered_total: Optional[int] = None
        # 文件监控状态。
        self._watch_job = None
        self._drain_job = None
        self._file_path: Optional[str] = None
        self._file_signature = None
        self._file_changed = False
        self._closing = False

        self._build_menu()
        self._build_toolbar()
        self._build_sheet_tabs()
        self._build_filter_bar()
        self._build_table()
        self._build_status()
        self._enable_drop()
        self._bind_keys()

# 当前工作表高亮，切换时只改样式名。
        style = ttk.Style(self.root)
        style.configure("Sheet.TButton", padding=(8, 2))
        style.configure(
            "ActiveSheet.TButton",
            padding=(8, 2),
            font=("Segoe UI", 9, "bold"),
        )

        self._apply_icon()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._start_warmup()
        self._drain_job = self.root.after(RESULT_POLL_MS, self._drain_results)
        self._start_watch()

# 启动耗时诊断。
        if os.environ.get("PEEKTABLE_DEBUG"):
            import sys as _sys

            print(
                "boot: window built %.3fs" % (time.perf_counter() - _BOOT_TIME),
                file=_sys.stderr,
            )

    def _apply_icon(self) -> None:
        """设置窗口图标，找不到就保持默认。"""
        candidates = []
        bundle = getattr(sys, "_MEIPASS", None)
        if bundle:
            candidates.append(Path(bundle) / "app.ico")
        candidates.append(Path(__file__).with_name("app.ico"))

        for candidate in candidates:
            try:
                if candidate.exists():
                    self.root.iconbitmap(default=str(candidate))
                    return
            except tk.TclError:
                continue

    def _start_warmup(self) -> None:
        """启动时后台预热 Excel 扩展，否则首个工作簿要现下载。"""
        def worker():
            elapsed = prewarm_excel()
            if elapsed > 1.0:
                # 同样走结果队列，不能从工作线程调 after()。
                self._result_queue.put(("warmup", None, elapsed))

        threading.Thread(target=worker, daemon=True).start()


    def _build_menu(self) -> None:
        """菜单放低频操作，工具栏只留反复要用的。"""
        menubar = tk.Menu(self.root)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="打开文件…", accelerator="Ctrl+O", command=self.open_file)
        file_menu.add_command(
            label="重新载入", accelerator="F5", command=self.refresh_from_disk
        )
        file_menu.add_command(label="导出为 CSV…", command=self.do_export)
        file_menu.add_separator()
        file_menu.add_command(label="退出", command=self._on_close)
        menubar.add_cascade(label="文件", menu=file_menu)

        edit_menu = tk.Menu(menubar, tearoff=0)
        edit_menu.add_command(
            label="全选本页",
            accelerator="Ctrl+A",
            command=self.select_all_rows,
        )
        edit_menu.add_command(label="复制选中行", accelerator="Ctrl+C", command=self.copy_selected)
        edit_menu.add_command(label="清除筛选", command=self.clear_filters)
        edit_menu.add_command(label="清除搜索", command=self.clear_search)
        menubar.add_cascade(label="编辑", menu=edit_menu)

        view_menu = tk.Menu(menubar, tearoff=0)
        pages_menu = tk.Menu(view_menu, tearoff=0)
# 恢复记住的每页行数，无效时退回默认值。
        restored = self.settings.page_size
        if restored in PAGE_SIZE_CHOICES:
            self.page_size = restored
        self.var_page_size = tk.IntVar(value=self.page_size)
        for size in PAGE_SIZE_CHOICES:
            pages_menu.add_radiobutton(
                label="每页 %d 行" % size,
                variable=self.var_page_size,
                value=size,
                command=self.change_page_size,
            )
        view_menu.add_cascade(label="每页行数", menu=pages_menu)
        menubar.add_cascade(label="查看", menu=view_menu)

        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="关于 peektable", command=self._show_about)
        menubar.add_cascade(label="帮助", menu=help_menu)

        self.root.config(menu=menubar)

    def _show_about(self) -> None:
        messagebox.showinfo(
            APP_TITLE,
            "peektable " + __version__ + "\n\n"
            "快速查看超大 CSV / Excel / JSON / Parquet 文件。\n"
            "支持自动识别 GBK 等中文编码。\n\n"
            "快捷键：\n"
            "  Ctrl+O 打开   Ctrl+F 搜索   Ctrl+G 跳转\n"
            "  Ctrl+C 复制   PgUp/PgDn 翻页\n"
            "  Ctrl+Home/End 首末页",
        )

    def change_page_size(self) -> None:
        """应用新的每页行数，记住它，并跳回第一页。"""
        self.page_size = int(self.var_page_size.get())
        self.settings.page_size = self.page_size
        save_settings(self.settings)
        self.page = 0
        self.filtered_rows = None
        self._page_cache_clear()
        self._show_page()
        self._set_status("每页 %d 行" % self.page_size)

    def _page_cache_clear(self) -> None:
        if self.source is not None:
            self.source.clear_page_cache()

    def _build_toolbar(self) -> None:
        bar = ttk.Frame(self.root, padding=(8, 6))
        bar.pack(side=tk.TOP, fill=tk.X)

        ttk.Button(bar, text="打开文件", command=self.open_file).pack(side=tk.LEFT)
        ttk.Separator(bar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=8)

        ttk.Label(bar, text="搜索").pack(side=tk.LEFT)
        self.var_search = tk.StringVar()
        self.entry_search = ttk.Entry(bar, textvariable=self.var_search, width=22)
        self.entry_search.pack(side=tk.LEFT, padx=(4, 4))
        self.entry_search.bind("<Return>", lambda _: self.do_search())
        ttk.Button(bar, text="查找", command=self.do_search).pack(side=tk.LEFT)
        ttk.Button(bar, text="清除", command=self.clear_search).pack(side=tk.LEFT, padx=(4, 0))

        ttk.Separator(bar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=8)

        ttk.Label(bar, text="筛选").pack(side=tk.LEFT)
        self.var_filter_col = tk.StringVar()
        self.combo_filter_col = ttk.Combobox(
            bar, textvariable=self.var_filter_col, width=12, state="readonly"
        )
        self.combo_filter_col.pack(side=tk.LEFT, padx=(4, 2))
        self.var_filter_op = tk.StringVar(value=FILTER_OPERATORS[0][0])
        self.combo_filter_op = ttk.Combobox(
            bar,
            textvariable=self.var_filter_op,
            width=6,
            state="readonly",
            values=[label for label, _ in FILTER_OPERATORS],
        )
        self.combo_filter_op.pack(side=tk.LEFT, padx=2)
        self.var_filter_val = tk.StringVar()
        self.entry_filter_val = ttk.Entry(bar, textvariable=self.var_filter_val, width=14)
        self.entry_filter_val.pack(side=tk.LEFT, padx=2)
        self.entry_filter_val.bind("<Return>", lambda _: self.add_filter())
        ttk.Button(bar, text="添加", command=self.add_filter).pack(side=tk.LEFT, padx=(2, 0))

        ttk.Separator(bar, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, padx=8)

        ttk.Label(bar, text="跳到行").pack(side=tk.LEFT)
        self.var_jump = tk.StringVar()
        self.entry_jump = ttk.Entry(bar, textvariable=self.var_jump, width=10)
        self.entry_jump.pack(side=tk.LEFT, padx=(4, 4))
        self.entry_jump.bind("<Return>", lambda _: self.do_jump())

    def _build_sheet_tabs(self) -> None:
# 放在表格下方，像电子表格的工作表标签。
        self.sheet_frame = ttk.Frame(self.root, padding=(8, 2, 8, 4))
        self._sheet_buttons: List[ttk.Button] = []

    def _build_filter_bar(self) -> None:
        """已生效筛选条件的标签条。"""
        self.filter_bar = ttk.Frame(self.root, padding=(8, 0, 8, 4))
        self._filter_chips: List[ttk.Frame] = []

    def _refresh_filter_chips(self) -> None:
# 销毁所有子控件，只清标签块会漏掉"已筛选"和清除按钮。
        for child in self.filter_bar.winfo_children():
            child.destroy()
        self._filter_chips.clear()

        if not self._filters:
            self.filter_bar.pack_forget()
            return

        self.filter_bar.pack(side=tk.TOP, fill=tk.X, before=self.tree.master)
        ttk.Label(self.filter_bar, text="已筛选：").pack(side=tk.LEFT)

        for index, (column, operator, value) in enumerate(self._filters):
            chip = ttk.Frame(self.filter_bar)
            chip.pack(side=tk.LEFT, padx=(0, 6))

            label = next(
                (lbl for lbl, op in FILTER_OPERATORS if op == operator), operator
            )
            text = column + " " + label + (" " + value if value else "")
            ttk.Label(chip, text=text).pack(side=tk.LEFT)

            remove = ttk.Button(
                chip,
                text="×",
                width=2,
                command=lambda i=index: self.remove_filter(i),
            )
            remove.pack(side=tk.LEFT)
            self._filter_chips.append(chip)

        ttk.Button(
            self.filter_bar, text="清除全部", command=self.clear_filters
        ).pack(side=tk.LEFT, padx=(8, 0))

    def _build_table(self) -> None:
        container = ttk.Frame(self.root)
        container.pack(fill=tk.BOTH, expand=True, padx=8, pady=(4, 0))

        self.tree = ttk.Treeview(container, show="headings", selectmode="extended")
# extended 模式不支持按住拖动框选，手工补上。
        self.tree.bind("<ButtonPress-1>", self._on_select_press, add="+")
        self.tree.bind("<B1-Motion>", self._on_select_drag, add="+")
# 双击列分隔线自适应宽度，只按当前页测量。
        self.tree.bind("<Double-Button-1>", self._on_header_double_click, add="+")
        vsb = ttk.Scrollbar(container, orient=tk.VERTICAL, command=self._on_tree_scroll)
        self._vbar = vsb
        hsb = ttk.Scrollbar(container, orient=tk.HORIZONTAL, command=self.tree.xview)
# 纵向滚动条不接 Treeview 回调：它会用挂载行数重算滑块。
        self.tree.configure(xscrollcommand=hsb.set)

        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        container.rowconfigure(0, weight=1)
        container.columnconfigure(0, weight=1)

        self.tree.tag_configure("odd", background="#F7F8FA")
        self.tree.tag_configure("hit", background="#FFF3C4")

        # 横向滚动翻列窗口，不挂载超过一屏的列。
        self.tree.bind("<Shift-MouseWheel>", self._on_shift_wheel)

# 滚轮自己处理：Tk 默认每个事件重绘一次，一次约 65ms。
        self._wheel_accum = 0
        self._wheel_job = None
        self.tree.bind("<MouseWheel>", self._on_wheel)

# 窗口尺寸变了要重算可见行数，否则最大化后下面全是空白。
        self.tree.bind("<Configure>", self._on_tree_resize)
        self._resize_job = None

    def _build_status(self) -> None:
        bar = ttk.Frame(self.root, padding=(8, 6))
        bar.pack(side=tk.BOTTOM, fill=tk.X)

        self.var_status = tk.StringVar(value="就绪，点「打开文件」或把文件拖进窗口")
        ttk.Label(bar, textvariable=self.var_status).pack(side=tk.LEFT)

        # 从右往左 pack。
        ttk.Button(bar, text="下一页", command=self.next_page).pack(side=tk.RIGHT)
        self.var_pager = tk.StringVar(value="")
        ttk.Label(bar, textvariable=self.var_pager).pack(side=tk.RIGHT, padx=8)
        ttk.Button(bar, text="上一页", command=self.prev_page).pack(side=tk.RIGHT)

    def _bind_keys(self) -> None:
        self.root.bind("<Control-o>", lambda _: self.open_file())
        self.root.bind("<Control-f>", lambda _: self.entry_search.focus_set())
        self.root.bind("<Control-g>", lambda _: self.entry_jump.focus_set())
        self.root.bind("<Control-c>", self._on_copy_key)
        self.root.bind("<Control-a>", self._on_select_all_key)
        self.root.bind("<F5>", lambda _: self.refresh_from_disk())
        self.root.bind("<Prior>", lambda _: self.prev_page())
        self.root.bind("<Next>", lambda _: self.next_page())
        self.root.bind("<Control-Home>", lambda _: self.go_first())
        self.root.bind("<Control-End>", lambda _: self.go_last())


    def _enable_drop(self) -> None:
        """接受拖到窗口任意位置的文件。"""
        if not DND_AVAILABLE:
            return
        try:
            self.root.drop_target_register(DND_FILES)
            self.root.dnd_bind("<<Drop>>", self._on_drop)
        except Exception:
            return

    def _on_drop(self, event) -> None:
# 在解析和对话框之前打点，这是能声明的最早时刻。
        received = time.perf_counter()
        paths = self._parse_drop(event.data)
        if not paths:
            return
        if len(paths) > 1:
            messagebox.showinfo(
                APP_TITLE,
                "一次只能打开一个文件，已使用第一个：\n" + Path(paths[0]).name,
            )
        self.load_path(paths[0], started_at=received)

    @staticmethod
    def _parse_drop(data: str) -> List[str]:
        """把拖放数据拆成路径，Windows 带空格的路径会用花括号包起来。"""
        if not data:
            return []
        text = str(data)
        try:
            parts = list(_split_tcl_list(text))
        except Exception:
            parts = [text]
        return [p for p in (part.strip() for part in parts) if p]


    def open_file(self) -> None:
        initial = self.settings.last_dir or ""
        path = filedialog.askopenfilename(
            title="选择文件",
            filetypes=SUPPORTED,
            initialdir=initial if initial and os.path.isdir(initial) else None,
        )
        if path:
            self.load_path(path)

    def load_path(self, path: str, started_at: Optional[float] = None) -> None:
# 调用方知道真实开始时刻时传入，报出的才是等待时长。
        started = started_at if started_at is not None else time.perf_counter()
        file_path = Path(path)
        size_mb = file_path.stat().st_size / 1024 / 1024 if file_path.exists() else 0
# 大文件转码要十几秒，先提示再阻塞。
        if size_mb >= 200:
            self._set_status(
                "正在打开 %s（%.0f MB）… 大文件需要一些时间" % (file_path.name, size_mb)
            )
        else:
            self._set_status("正在打开 " + file_path.name + " …")
        self._begin_busy()
        self._close_source()
        self.root.update_idletasks()

        try:
            _t0 = time.perf_counter()
            source = DataSource(path)
            self._dbg_ctor = time.perf_counter() - _t0
            _t1 = time.perf_counter()
            info = source.load()
            self._dbg_load = time.perf_counter() - _t1
        except UnsupportedFormat as exc:
            self._end_busy()
            messagebox.showerror(APP_TITLE, str(exc))
            self._set_status("无法打开该文件类型")
            return
        except PermissionError as exc:
            self._end_busy()
            messagebox.showerror(APP_TITLE, str(exc))
            self._set_status("文件被其他程序占用")
            return
        except Exception as exc:
            self._end_busy()
            messagebox.showerror(APP_TITLE, "打开失败：" + str(exc))
            self._set_status("打开失败")
            return

        self.source = source
        self.total_rows = info.row_count
        self.page = 0
        self.filtered_rows = None
        self._filters = []
        self._filtered_total = None
        self._sort_column = None
        self._sort_descending = False
        self.current_sheet = info.sheets[0] if info.sheets else None
        self._refresh_filter_chips()

        # 记下签名，后台线程据此判断文件是否被改。
        self._file_signature = _file_signature(path)
        self._file_path = path
        self._file_changed = False

        self.settings.remember_file(path)
        save_settings(self.settings)

        self._refresh_filter_columns(info.columns)
        self._render_sheet_tabs(info)
        self._configure_columns(info.columns)
        self._show_page()

# 停表前先画第一帧，让数字覆盖整段等待。
        self.root.update_idletasks()
        self._end_busy()
        self._load_seconds = time.perf_counter() - started
# PEEKTABLE_DEBUG=1 时打印各阶段耗时。
        if os.environ.get("PEEKTABLE_DEBUG"):
            import sys as _sys

            t_ctor = getattr(self, "_dbg_ctor", 0.0)
            t_load = getattr(self, "_dbg_load", 0.0)
            print(
                "phases: ctor=%.3f load=%.3f render=%.3f total=%.3f"
                % (t_ctor, t_load, self._load_seconds - t_ctor - t_load, self._load_seconds),
                file=_sys.stderr,
            )
        self._report(info)

        if info.row_count < 0:
            threading.Thread(target=self._count_in_background, daemon=True).start()
# 趁用户看首屏时后台准备快速副本。
            self._materialize_soon()

# 按格式给出不同的慢因说明。
        if self._load_seconds > SLOW_LOAD_SECONDS:
            suffix = "  |  "
            if Path(path).suffix.lower() == ".xls":
                suffix += "旧版 .xls 格式较慢，另存为 .xlsx 可快很多"
            else:
                suffix += "首次打开此格式较慢，之后会快很多"
            self._set_status(self.var_status.get() + suffix)

    def _report(self, info: TableInfo) -> None:
        bits = []
        bits.append(Path(info.path).name)
        bits.append("%.1f MB" % (info.path.stat().st_size / 1024 / 1024))
        bits.append(
            ("%s 行" % "{:,}".format(info.row_count)) if info.row_count >= 0 else "行数统计中…"
        )
        bits.append("%d 列" % info.column_count)
        bits.append("打开 %.2fs" % self._load_seconds)
        if info.encoding:
            bits.append("编码 " + info.encoding)
        self._set_status("  |  ".join(bits))

    def _count_in_background(self) -> None:
        """
        在界面线程外统计行数，结果经队列交回。

        Tkinter 禁止从非主线程调 after()。
        """
        source = self.source
        if source is None:
            return
        try:
            total = source.count_rows()
        except Exception:
            return
        self._result_queue.put(("count", source, total))

    def _apply_count(self, source: DataSource, total: int) -> None:
        if source is not self.source:
            return
        self.total_rows = total
        if self.source and self.source.info:
            self.source.info.row_count = total
        self._report(self.source.info)
        self._update_pager()

    def _apply_materialized(self, source: DataSource, ok: bool) -> None:
        """记录翻页已经变快；当前显示的页不变。"""
        if source is not self.source or not ok:
            return
        self._set_status(self.var_status.get() + "  |  已启用快速翻页")

    def _materialize_soon(self) -> None:
        """开始为流式数据源建立一份表副本。"""
        source = self.source
        if source is None:
            return
        source.materialize_in_background(
            lambda ok: self._result_queue.put(("materialized", source, ok))
        )

    def _drain_results(self) -> None:
        """在界面线程上应用工作线程的结果，然后重新排下一次。"""
        try:
            while True:
                kind, source, payload = self._result_queue.get_nowait()
                if kind == "count":
                    self._apply_count(source, payload)
                elif kind == "materialized":
                    self._apply_materialized(source, payload)
                elif kind == "filter_count":
                    self._apply_filter_count(source, payload)
                elif kind == "file_changed":
                    self._apply_file_change(payload)
                elif kind == "warmup":
                    self._set_status(
                        self.var_status.get() + "  |  Excel 支持已就绪（%.0fs）" % payload
                    )
        except queue.Empty:
            pass
        except Exception:
            # 别让定时循环挂掉。
            pass
        if getattr(self, "_closing", False):
            return
        try:
            self._drain_job = self.root.after(RESULT_POLL_MS, self._drain_results)
        except tk.TclError:
            # 窗口已销毁。
            pass


    def _refresh_filter_columns(self, columns: Sequence[str]) -> None:
        self.combo_filter_col["values"] = list(columns)
        if columns:
            self.combo_filter_col.current(0)

    def _render_sheet_tabs(self, info: TableInfo) -> None:
# 清所有子控件，只清按钮会漏掉"工作表"标签。
        for child in self.sheet_frame.winfo_children():
            child.destroy()
        self._sheet_buttons.clear()

        if len(info.sheets) <= 1:
            self.sheet_frame.pack_forget()
            return

        self.sheet_frame.pack(side=tk.BOTTOM, fill=tk.X)
        self._sheet_names = list(info.sheets)
        if len(info.sheets) > 1:
            ttk.Label(self.sheet_frame, text="工作表：").pack(side=tk.LEFT)

        for name in info.sheets:
            active = name == self.current_sheet
            button = ttk.Button(
                self.sheet_frame,
                text=name,
                command=lambda n=name: self.switch_sheet(n),
                style="ActiveSheet.TButton" if active else "Sheet.TButton",
            )
            button.pack(side=tk.LEFT, padx=(0, 3))
            self._sheet_buttons.append(button)

    def _highlight_sheet_tabs(self) -> None:
        """记住当前工作表，切换只改样式不重建按钮。"""
        for button, name in zip(self._sheet_buttons, self._sheet_names):
            active = name == self.current_sheet
            button.configure(style="ActiveSheet.TButton" if active else "Sheet.TButton")

    def _all_columns(self) -> List[str]:
        if self.source is None or self.source.info is None:
            return []
        return list(self.source.info.columns)

    def _visible_columns(self) -> List[str]:
        """当前挂载在控件里的那一段数据列。"""
        columns = self._all_columns()
        if len(columns) <= MAX_VISIBLE_COLUMNS:
            return columns
        start = max(0, min(self._col_offset, len(columns) - MAX_VISIBLE_COLUMNS))
        return columns[start : start + MAX_VISIBLE_COLUMNS]

    def _configure_columns(self, columns: Sequence[str]) -> None:
        self.tree.delete(*self.tree.get_children())
        self._col_offset = 0
        self._mount_columns()

    def _mount_columns(self) -> None:
        """按当前横向窗口重建挂载的列集合。"""
        visible = self._visible_columns()
        total = len(self._all_columns())

# 序号列不发给数据源，也不参与排序和导出。
        mounted = [ROWNUM_COLUMN] + visible
        self.tree["columns"] = mounted
        self.tree.heading(ROWNUM_COLUMN, text=ROWNUM_COLUMN)
        self.tree.column(
            ROWNUM_COLUMN, width=64, minwidth=50, stretch=False, anchor=tk.E
        )
        for name in visible:
            self.tree.heading(name, text=name, command=lambda n=name: self.sort_by(n))
            self.tree.column(name, width=130, minwidth=60, stretch=False, anchor=tk.W)
        self._update_sort_indicator()

        if total > MAX_VISIBLE_COLUMNS:
            self._set_status(
                "显示第 %d–%d 列（共 %d 列）— 用下方横向滚动条查看更多"
                % (self._col_offset + 1, self._col_offset + len(visible), total)
            )

    def _update_sort_indicator(self) -> None:
        """只给已挂载的列标箭头，其他列会被控件拒绝。"""
        for name in self._visible_columns():
            arrow = ""
            if name == self._sort_column:
                arrow = " ▼" if self._sort_descending else " ▲"
            self.tree.heading(name, text=name + arrow)

    def _show_page_at(self, page: int) -> None:
        """
        显示某页，跨页太远时提示进度。

        流式文件跳深处要重扫，xlsx 第 500 页约十秒。
        """
        estimated_rows = page * self.page_size
        slow = estimated_rows > 200_000
        if slow:
            self._set_status(
                "正在读取第 %d 页（需要扫描 %s 行）…"
                % (page + 1, "{:,}".format(estimated_rows))
            )
            self.page = page
            self._begin_busy()
            self.root.update_idletasks()
        else:
            self.page = page

        try:
            self._show_page()
        finally:
            if slow:
                self._end_busy()

    def _show_page(self) -> None:
        if self.source is None or self.source.info is None:
            return

        all_columns = self._all_columns()
        visible = self._visible_columns()
        projecting = 0 < len(visible) < len(all_columns)

        started = time.perf_counter()
        if self.filtered_rows is not None:
            start = self.page * self.page_size
            page_rows = self.filtered_rows[start : start + self.page_size]
            indices = (
                list(range(self._col_offset, self._col_offset + len(visible)))
                if projecting
                else list(range(len(all_columns)))
            )
            rows = page_rows
        else:
# 只取要渲染的列，宽表能快约 20%。
            rows = self.source.ordered_rows(
                self.page * self.page_size,
                self.page_size,
                sort_column=self._sort_column,
                descending=self._sort_descending,
                filters=self._filters,
                columns=visible if projecting else None,
            )
# 投影后元组与挂载列对齐，按下标顺序取。
            indices = list(range(len(visible))) if projecting else list(range(len(all_columns)))
        elapsed = time.perf_counter() - started

# 两个分支都要设，否则会拿到残留数据。
        self._view_rows = rows
        self._view_indices = indices
        self._view_base = self.page * self.page_size
        self._rendered_from = 0
        self._rendered_to = 0

# 只挂载一屏，行数再多也不影响滚动手感。
        self._render_window(0)

        self._autosize(rows)
        self._update_pager()
        self._set_status(
            "本页 %d 行，加载 %.0f ms  |  %s"
            % (len(rows), elapsed * 1000, self._base_status())
        )

    def _render_window(self, first: int) -> None:
        """只渲染从 first 开始的一段行，其余不挂载。"""
        rows = getattr(self, "_view_rows", None)
        if rows is None:
            return
        total = len(rows)
        if total == 0:
            return

# 挂载行数等于可视行数，避免"挂载了但滚不到"。
        visible = self._visible_rows()
        self._window_rows = visible
        first = max(0, min(first, max(0, total - self._window_rows)))
        last = min(total, first + self._window_rows)

        self.tree.delete(*self.tree.get_children())
        indices = self._view_indices
        base = self._view_base
        for index in range(first, last):
            row = rows[index]
            tag = "odd" if index % 2 else ""
            values = ["{:,}".format(base + index + 1)]
            for i in indices:
                values.append(_cell(row[i]) if i < len(row) else "")
            self.tree.insert("", tk.END, values=values, tags=(tag,))

        self._rendered_from = first
        self._rendered_to = last
# 滚动条按整页行数算，交给 Treeview 会让滑块提前到底。
        self._sync_scrollbar()

    def _sync_scrollbar(self) -> None:
        """把滚动条滑块放到"当前窗口在整页中的位置"。"""
        rows = getattr(self, "_view_rows", None)
        if rows is None:
            return
        total = len(rows)
        visible = max(1, self.tree.winfo_height() // ROW_HEIGHT)
        if total <= visible:
            self._vbar.set(0.0, 1.0)
            return
# 滑块长度按挂载窗口占整页的比例。
        window_rows = getattr(self, "_window_rows", VIRTUAL_ROWS)
        length = min(1.0, window_rows / total)
        # 起点归一化，推到最远时滑块贴住下沿。
        max_from = max(1, total - window_rows)
        first = min(1.0 - length, self._rendered_from / max_from)
        self._vbar.set(max(0.0, first), min(1.0, first + length))

    def _visible_rows(self) -> int:
        """一屏能完整显示的行数，顶部内边距会多算一行。"""
        height = self.tree.winfo_height()
        row = self._row_height()
        # 留 2px 吃掉边框舍入误差。
        return max(1, (height - 2) // row)

    def _row_height(self) -> int:
        """实测行高，硬编码会算错可见行数。"""
        cached = getattr(self, "_row_h", None)
        if cached:
            return cached
        items = self.tree.get_children()
        if len(items) >= 2:
            a = self.tree.bbox(items[0])
            b = self.tree.bbox(items[1])
            if a and b and b[1] > a[1]:
                self._row_h = b[1] - a[1]
                return self._row_h
        return ROW_HEIGHT

    def _scroll_to_row(self, target: int) -> None:
        """滚到指定行，并按需换窗口。"""
        rows = getattr(self, "_view_rows", None)
        if rows is None:
            return
        total = len(rows)
        if total == 0:
            return
        visible = max(1, self.tree.winfo_height() // ROW_HEIGHT)
# 窗口起点最靠后到 total - window_rows，否则后面露白。
        window_rows = visible + 1
        max_from = max(0, total - window_rows)
        target = max(0, min(target, max_from))

        if target != self._rendered_from:
            self._render_window(target)
        else:
            self._sync_scrollbar()

    def _on_tree_scroll(self, *args) -> None:
        """滚动条拖动 / 滚轮滚动。"""
        rows = getattr(self, "_view_rows", None)
        if rows is None or len(rows) <= VIRTUAL_ROWS:
            self.tree.yview(*args)
            return

        total = len(rows)
        if args and args[0] == "moveto":
            self._scroll_to_row(int(float(args[1]) * total))
        elif args and args[0] == "scroll":
            amount = int(args[1])
            unit = args[2] if len(args) > 2 else "units"
            step = amount * (VIRTUAL_ROWS // 3 if unit == "pages" else 1)
            self._scroll_to_row(self._rendered_from + step)
        else:
            self.tree.yview(*args)

    def _base_status(self) -> str:
        if self.source is None or self.source.info is None:
            return ""
        info = self.source.info
        if self._filters:
            count = self._filtered_total if self._filtered_total is not None else -1
            label = (
                "筛选后 %s 行" % "{:,}".format(count) if count >= 0 else "筛选计数中…"
            )
        elif self.filtered_rows is not None:
            label = "%s 行（搜索结果）" % "{:,}".format(len(self.filtered_rows))
        else:
            count = info.row_count
            label = "%s 行" % "{:,}".format(count) if count >= 0 else "行数统计中…"
        parts = [label, "%d 列" % info.column_count]
        if info.encoding:
            parts.append("编码 " + info.encoding)
        if self._sort_column:
            parts.append("按 %s %s" % (self._sort_column, "降序" if self._sort_descending else "升序"))
        if self._filters:
            parts.append("%d 个筛选条件" % len(self._filters))
        return "  |  ".join(parts)

    def _autosize(self, rows: Sequence[Sequence]) -> None:
        """按内容调整已挂载列的宽度，样本取自当前页。"""
        visible = self._visible_columns()
        if not visible:
            return
        all_columns = self._all_columns()
        start = all_columns.index(visible[0]) if visible[0] in all_columns else 0
        for offset, name in enumerate(visible):
            idx = start + offset
            width = max(60, len(str(name)) * 12)
            for row in rows[:50]:
                if idx < len(row):
                    width = max(width, min(320, len(str(row[idx])) * 8 + 24))
            self.tree.column(name, width=width)

    def _update_pager(self) -> None:
        """更新页码，总页数未知时显示占位。"""
        total = self._effective_total()
        if total < 0:
            self.var_pager.set("第 %d / ? 页" % (self.page + 1))
            return
        pages = max(1, (total + self.page_size - 1) // self.page_size)
        self.var_pager.set("第 %d / %d 页" % (self.page + 1, pages))

    def _effective_total(self) -> int:
        if self.filtered_rows is not None:
            return len(self.filtered_rows)
        if self._filters:
            return self._filtered_total if self._filtered_total is not None else -1
        return self.total_rows

    def _on_tree_resize(self, event=None):
        """窗口尺寸变了要重算可见行数，否则下面会露白。"""
        if self._resize_job is not None:
            try:
                self.root.after_cancel(self._resize_job)
            except tk.TclError:
                pass
        self._resize_job = self.root.after(RESIZE_MERGE_MS, self._apply_resize)

    def _apply_resize(self):
        self._resize_job = None
        rows = getattr(self, "_view_rows", None)
        if not rows:
            return
        self._row_h = None   # 行高可能随 DPI/主题变
        visible = self._visible_rows()
        if len(self.tree.get_children()) == visible:
            return
        # 保持首行不变，只调整窗口行数。
        self._render_window(self._rendered_from)

    def _on_wheel(self, event):
        """
        滚轮滚动。Tk 每个事件重绘一次约 65ms，所以自己处理。

        Windows 上向上滚 delta 为正，符号要反过来。
        """
        steps = (-1 if event.delta > 0 else 1) * WHEEL_ROWS
        self._scroll_to_row(self._rendered_from + steps)
        return "break"

    def _on_shift_wheel(self, event):
        """Shift+滚轮横向翻动列窗口。"""
        if len(self._all_columns()) <= MAX_VISIBLE_COLUMNS:
            return None
        self.shift_columns(-1 if event.delta > 0 else 1)
        return "break"

    def shift_columns(self, direction: int) -> None:
        """把挂载的列窗口移动一屏。"""
        columns = self._all_columns()
        max_start = max(0, len(columns) - MAX_VISIBLE_COLUMNS)
        new_offset = max(0, min(max_start, self._col_offset + direction * MAX_VISIBLE_COLUMNS))
        if new_offset == self._col_offset:
            return
        self._col_offset = new_offset
        self._mount_columns()
        self._show_page()


    def next_page(self) -> None:
        total = self._effective_total()
# 统计未完成时也允许翻页，否则按钮看起来像坏的。
        if total >= 0 and (self.page + 1) * self.page_size >= total:
            return
        self._show_page_at(self.page + 1)

    def prev_page(self) -> None:
        if self.page == 0:
            return
        self._show_page_at(self.page - 1)

    def go_first(self) -> None:
        self.page = 0
        self._show_page()

    def go_last(self) -> None:
        total = self._effective_total()
        if total <= 0:
            return
        new_page = max(0, (total - 1) // self.page_size)
        slow = abs(new_page - self.page) * self.page_size > 100_000
        if slow:
            self._set_status("正在跳到最后一页… 大文件需要几秒钟")
            self._begin_busy()
        self.page = new_page
        try:
            self._show_page()
        finally:
            if slow:
                self._end_busy()

    def do_jump(self) -> None:
        if self.source is None:
            return
        try:
            target = int(self.var_jump.get().strip().replace(",", ""))
        except ValueError:
            messagebox.showinfo(APP_TITLE, "请输入行号，例如 12000")
            return
        if target < 1:
            target = 1
        if self.filtered_rows is not None:
            self.filtered_rows = None

# 钳制到真实范围，否则打错行号会显示空表。
        total = self._effective_total()
        if total > 0 and target > total:
            self._set_status("行号超出范围，已跳到末行 %s" % "{:,}".format(total))
            target = total
        new_page = max(0, (target - 1) // self.page_size)

# 远距离跳转要扫过前面所有行，先说清楚并显示等待光标。
        distance = abs(new_page - self.page)
        slow = distance * self.page_size > 100_000
        if slow:
            self._set_status(
                "正在定位到第 %s 行… 大文件需要几秒钟"
                % "{:,}".format(target)
            )
            self._begin_busy()

        self.page = new_page
        try:
            self._show_page()
        finally:
            if slow:
                self._end_busy()


    def sort_by(self, column: str) -> None:
        if self.source is None:
            return
        if self._sort_column == column:
            self._sort_descending = not self._sort_descending
        else:
            self._sort_column = column
            self._sort_descending = False
        self.page = 0
        self.filtered_rows = None
        self._update_sort_indicator()
        self._show_page()


    def add_filter(self) -> None:
        if self.source is None:
            return
        column = self.var_filter_col.get()
        if not column:
            return
        label = self.var_filter_op.get()
        operator = next((op for lbl, op in FILTER_OPERATORS if lbl == label), "contains")
        value = self.var_filter_val.get()
        if operator != "not_empty" and not value:
            messagebox.showinfo(APP_TITLE, "请填写筛选值")
            return

        self._filters.append((column, operator, value))
        self.var_filter_val.set("")
        self.page = 0
        self.filtered_rows = None
        self._refresh_filter_chips()
        self._show_page()
        self._recount_filtered_async()

    def _recount_filtered_async(self) -> None:
        """
        后台统计筛选结果，页面先显示。

        筛选计数是次全表扫描，100 万行要 0.2 秒。
        """
        source = self.source
        if source is None:
            return
        filters = list(self._filters)
        self._filtered_total = None

        def worker():
            try:
                total = source.count_filtered(filters)
            except Exception:
                return
            self._result_queue.put(("filter_count", source, total))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_filter_count(self, source: DataSource, total: int) -> None:
        if source is not self.source:
            return
        self._filtered_total = total
        self._update_pager()
        self._set_status(
            # _base_status 自己就会报"筛选后 X 行"，这里只补本页信息。
            "本页 %d 行  |  %s" % (len(self.tree.get_children()), self._base_status())
        )

    def _recount_filtered(self) -> None:
        if self.source is None:
            return
        try:
            self._filtered_total = self.source.count_filtered(self._filters)
        except Exception:
            self._filtered_total = None

    def remove_filter(self, index: int) -> None:
        """删掉一个条件并重新应用其余的。"""
        if not (0 <= index < len(self._filters)):
            return
        del self._filters[index]
        self._filtered_total = None
        self.page = 0
        self.filtered_rows = None
        self._refresh_filter_chips()
        self._show_page()
        self._recount_filtered_async()

    def clear_filters(self) -> None:
        if not self._filters:
            return
        self._filters = []
        self._filtered_total = None
        self.page = 0
        self._refresh_filter_chips()
        self._show_page()


    def do_search(self) -> None:
        if self.source is None:
            return
        needle = self.var_search.get().strip()
        if not needle:
            self.clear_search()
            return
# 搜索替换筛选视图，否则状态栏会显示矛盾的计数。
        if self._filters:
            self._filters = []
            self._filtered_total = None
            self._refresh_filter_chips()
        started = time.perf_counter()
        rows = self.source.search(needle, limit=5000)
        elapsed = time.perf_counter() - started
        self.filtered_rows = rows
        self.page = 0
        self._show_page()
        self._set_status(
            '找到 %d 行匹配 "%s"（%.0f ms）  |  %s'
            % (len(rows), needle, elapsed * 1000, self._base_status())
        )

    def clear_search(self) -> None:
        if self.filtered_rows is None and not self.var_search.get():
            return
        self.filtered_rows = None
        self.page = 0
        self.var_search.set("")
        self._show_page()


    def switch_sheet(self, name: str) -> None:
        if self.source is None or self.source.info is None:
            return
        if name == self.current_sheet or self._switching_sheet:
            return

# 切换大工作簿要一秒多，拦住重复点击。
        self._switching_sheet = True
        self._set_sheet_tabs_enabled(False)
        self._set_status("正在切换到 «" + name + "» …")
        self.root.update_idletasks()
        try:
            info = self.source.load(sheet=name)
        except Exception as exc:
            messagebox.showerror(APP_TITLE, "切换工作表失败：" + str(exc))
            self._switching_sheet = False
            self._set_sheet_tabs_enabled(True)
            return
        self.current_sheet = name
        self._highlight_sheet_tabs()
        self.total_rows = info.row_count
        self.page = 0
        self.filtered_rows = None
        self._filters = []
        self._filtered_total = None
        self._sort_column = None
        self._sort_descending = False
        self._refresh_filter_columns(info.columns)
        self._refresh_filter_chips()
        self._configure_columns(info.columns)
        self._show_page()
        self._report(info)
        if info.row_count < 0:
            threading.Thread(target=self._count_in_background, daemon=True).start()

        self._switching_sheet = False
        self._set_sheet_tabs_enabled(True)

    def _set_sheet_tabs_enabled(self, enabled: bool) -> None:
        """切换进行中时把标签置灰。"""
        state = tk.NORMAL if enabled else tk.DISABLED
        for button in self._sheet_buttons:
            try:
                button.configure(state=state)
            except tk.TclError:
                pass
        try:
            self.root.configure(cursor="" if enabled else "watch")
        except tk.TclError:
            pass


    def _on_header_double_click(self, event):
        """双击列分隔线时让该列按内容自适应。"""
        region = self.tree.identify_region(event.x, event.y)
        if region not in ("separator", "heading"):
            return
        column = self.tree.identify_column(event.x)
        if not column:
            return
        try:
            index = int(column.lstrip("#")) - 1
        except ValueError:
            return
        fields = list(self.tree["columns"])
        if not (0 <= index < len(fields)):
            return
        self._fit_column(fields[index], index)
        return "break"

    def _fit_column(self, name: str, index: int) -> None:
        """调整某一列宽度，使之适应表头与本页的值。"""
        heading_font = tkfont.nametofont("TkHeadingFont")
        body_font = tkfont.nametofont("TkDefaultFont")

        widest = heading_font.measure(name) + 24
        for item in self.tree.get_children():
            values = self.tree.item(item, "values")
            if index < len(values):
                widest = max(widest, body_font.measure(str(values[index])) + 16)

# 上限，防止长文本挤走其他列。
        self.tree.column(name, width=max(60, min(widest, COLUMN_FIT_MAX)))

    def _on_select_press(self, event):
        """记住拖动是从哪一行开始的。"""
        self._drag_anchor = self.tree.identify_row(event.y) or None
        self._dragging = False

    def _on_select_drag(self, event):
        """把选区从按下点扩展到指针所在行。"""
        if not self._drag_anchor:
            return
        target = self.tree.identify_row(event.y)
        if not target or target == self._drag_anchor:
            return

        self._dragging = True
        items = list(self.tree.get_children())
        try:
            start = items.index(self._drag_anchor)
            end = items.index(target)
        except ValueError:
            return
        if start > end:
            start, end = end, start

# 拖动是替换选区，不是累加。
        self.tree.selection_set(items[start : end + 1])
        self.tree.see(target)

    def _on_select_all_key(self, event):
        """Ctrl+A 全选本页，焦点在输入框时不拦截。"""
        if isinstance(event.widget, (tk.Entry, ttk.Entry, tk.Text)):
            return None
        self.select_all_rows()
        return "break"

    def select_all_rows(self) -> None:
        """选中当前显示的所有行。"""
        items = self.tree.get_children()
        if not items:
            return
        self.tree.selection_set(items)
        self.tree.focus_set()
        self._set_status("已全选本页 %d 行，Ctrl+C 复制" % len(items))

    def _on_copy_key(self, _event):
        """Ctrl+C 复制选区，除非焦点在输入框里。"""
        widget = self.root.focus_get()
        if isinstance(widget, (tk.Entry, ttk.Entry, ttk.Combobox)):
            return None
        self.copy_selected()
        return "break"

    def copy_selected(self) -> None:
        """
        以 TSV 复制到剪贴板。

        没选中时复制整页；行号列会被去掉。
        """
        selection = self.tree.selection()
        items = list(selection) if selection else list(self.tree.get_children())
        if not items:
            self._set_status("没有可复制的内容")
            return

# 去掉行号列：把它粘进电子表格只是噪音，表格自己就有序号。
        columns = [c for c in self.tree["columns"] if c != ROWNUM_COLUMN]
        lines = ["\t".join(str(c) for c in columns)]
        for item in items:
            values = list(self.tree.item(item, "values"))
            if self.tree["columns"] and self.tree["columns"][0] == ROWNUM_COLUMN:
                values = values[1:]
            lines.append("\t".join(str(v) for v in values))
        text = "\n".join(lines)
        self._copied_rows = len(items)

        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update()
        except tk.TclError:
            self._set_status("复制失败")
            return
        scope = "选中" if selection else "本页全部"
        self._set_status("已复制%s %d 行（含表头）" % (scope, len(items)))


    def do_export(self) -> None:
        if self.source is None:
            messagebox.showinfo(APP_TITLE, "请先打开一个文件")
            return

        if self.filtered_rows is not None:
            rows = list(self.filtered_rows)
        elif self._filters or self._sort_column:
# 导出用户眼前看到的内容，而不是原始表。
            total = self._effective_total()
            if total < 0:
                messagebox.showinfo(
                    APP_TITLE, "行数还在统计中，请等状态栏显示行数后再导出"
                )
                return
            rows = []
            offset = 0
            chunk = 5000
            while offset < total:
                rows.extend(
                    self.source.ordered_rows(
                        offset,
                        chunk,
                        sort_column=self._sort_column,
                        descending=self._sort_descending,
                        filters=self._filters,
                    )
                )
                offset += chunk
        else:
            total = self.total_rows
            if total < 0:
                messagebox.showinfo(
                    APP_TITLE, "行数还在统计中，请等状态栏显示行数后再导出"
                )
                return
            rows = []
            offset = 0
            chunk = 5000
            while offset < total:
                rows.extend(self.source.page(offset, chunk))
                offset += chunk

        target = filedialog.asksaveasfilename(
            title="导出为 CSV",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
            initialdir=self.settings.last_dir or None,
        )
        if not target:
            return

        import csv

        try:
            with open(target, "w", newline="", encoding="utf-8-sig") as handle:
                writer = csv.writer(handle)
                writer.writerow(self.source.info.columns)
                for row in rows:
                    writer.writerow(list(row))
        except OSError as exc:
            messagebox.showerror(APP_TITLE, "写入失败：" + str(exc))
            return
        messagebox.showinfo(APP_TITLE, "已导出 %d 行到\n%s" % (len(rows), target))


    def _begin_busy(self) -> None:
        """
        显示等待光标并把状态栏刷出去。

        单靠 update_idletasks 不能稳定触发重绘。
        """
        self._busy = True
        try:
            self.root.config(cursor="watch")
        except tk.TclError:
            pass
        self.root.update_idletasks()

    def _end_busy(self) -> None:
        self._busy = False
        try:
            self.root.config(cursor="")
        except tk.TclError:
            pass

    def _set_status(self, text: str) -> None:
        self.var_status.set(text)

    def _start_watch(self) -> None:
        """后台轮询文件签名，被外部改过就提示。"""
        if self._watch_job is not None:
            return

        def poll():
            self._watch_job = None
            try:
                self._check_file_change()
            finally:
                try:
                    self._watch_job = self.root.after(
                        FILE_WATCH_MS, self._poll_watch
                    )
                except tk.TclError:
                    pass

        self._watch_job = self.root.after(FILE_WATCH_MS, poll)

    def _poll_watch(self) -> None:
        self._watch_job = None
        self._start_watch()

    def _check_file_change(self) -> None:
        """比对签名，变了就提示一次，不反复弹。"""
        path = getattr(self, "_file_path", None)
        if not path or self._file_changed:
            return
        current = _file_signature(path)
        if current is None or current == self._file_signature:
            return

        self._file_changed = True
# 只提示不自动刷新：用户可能正看到一半。
        self._apply_file_change(path)

    def _apply_file_change(self, path) -> None:
        """在界面线程提示文件已变化，并给出刷新入口。"""
        if not path:
            return
        self._set_status(
            "文件已被外部修改 — 点「刷新」或按 F5 重新载入  |  "
            + Path(path).name
        )

    def refresh_from_disk(self) -> None:
        """重新读取当前文件，尽量保留翻页位置和筛选条件。"""
        path = getattr(self, "_file_path", None)
        if not path:
            return
        page, filters, sort_col, desc = (
            self.page,
            list(self._filters),
            self._sort_column,
            self._sort_descending,
        )
        self._file_changed = False
        # 先清掉"已修改"提示，避免 load_path 里的状态被旧提示覆盖。
        self._set_status("正在重新载入…")
        self.root.update_idletasks()
        self.load_path(path)
        # load_path 会重置这些状态，恢复回来用户才不会失去上下文。
        self._filters = [f for f in filters if f[0] in set(self._all_columns())]
        self._sort_column = sort_col if sort_col in set(self._all_columns()) else None
        self._sort_descending = desc
        self.page = min(page, max(0, (max(1, self._effective_total()) - 1) // self.page_size))
        self._refresh_filter_chips()
        self._show_page()
        self._set_status("已重新载入  |  " + self._base_status())

    def _close_source(self) -> None:
        if self.source is not None:
            self.source.close()
            self.source = None

    def _on_close(self) -> None:
        try:
            self.settings.window_geometry = self.root.geometry()
            save_settings(self.settings)
        except tk.TclError:
            pass
# 先取消定时器再销毁窗口，否则 Tk 会报 invalid command name。
        for attr in ("_watch_job", "_resize_job", "_wheel_job", "_drain_job"):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except tk.TclError:
                    pass
                setattr(self, attr, None)
        self._closing = True
        self._close_source()
        try:
            self.root.destroy()
        except tk.TclError:
            pass


def _split_tcl_list(text: str):
    """
    最小的 Tcl 列表拆分器，处理花括号和引号。

    tkinterdnd2 暴露了 Tk 解释器，但测试调用时根窗口可能还不存在。
    """
    items = []
    buf = []
    depth = 0
    quote = None
    for ch in text:
        if quote:
            if ch == quote:
                quote = None
            else:
                buf.append(ch)
            continue
        if ch in '"':
            quote = ch
            continue
        if ch == "{":
            depth += 1
            continue
        if ch == "}":
            depth -= 1
            continue
        if ch.isspace() and depth == 0:
            if buf:
                items.append("".join(buf))
                buf = []
            continue
        buf.append(ch)
    if buf:
        items.append("".join(buf))
    return items


def _file_signature(path) -> Optional[tuple]:
    """文件身份：修改时间 + 大小。取不到返回 None。"""
    try:
        stat = os.stat(path)
    except OSError:
        return None
    return (stat.st_mtime_ns, stat.st_size)


def _cell(value) -> str:
    """把一个值渲染成表格能显示的样子。"""
    if value is None:
        return ""
# xlrd 把整数报成浮点，裁掉尾数让数字列可读。
    text = str(value)
    if text.endswith(".0") and text[:-2].lstrip("-").isdigit():
        return text[:-2]
    return text


def _make_root() -> tk.Tk:
    """创建根窗口，优先用支持拖放的那个。"""
    if DND_AVAILABLE:
        try:
            return TkinterDnD.Tk()
        except Exception:
            pass
    return tk.Tk()


def run(path: Optional[str] = None) -> int:
    root = _make_root()
    app = PeekTableApp(root)
    if path and os.path.exists(path):
        root.after(50, lambda: app.load_path(path))
    root.mainloop()
    return 0
