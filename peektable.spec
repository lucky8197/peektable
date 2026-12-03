# PyInstaller spec: onedir build.
#
# The onefile build unpacks itself into %TEMP% on every launch, which fails
# outright when the system drive is full -- a real support case, not a
# hypothetical. onedir keeps the modules beside the executable so startup
# needs no writable temp space at all. It also launches faster, because there
# is nothing to unpack.

from PyInstaller.utils.hooks import collect_all

block_cipher = None

# xlrd and openpyxl are imported inside functions (so a missing optional
# reader does not break every startup), which means PyInstaller's static
# analysis never sees them. collect_all pulls in the package plus its data.
_xlrd_datas, _xlrd_bins, _xlrd_hidden = collect_all("xlrd")
# calamine 是 Rust 编译扩展，运行时按需导入，静态分析看不到它。
_cal_datas, _cal_bins, _cal_hidden = collect_all("python_calamine")
_openpyxl_datas, _openpyxl_bins, _openpyxl_hidden = collect_all("openpyxl")

# tkinterdnd2 ships a compiled Tcl extension (tkdnd) as package data, so the
# whole package has to be collected rather than just its Python modules.
_dnd_datas, _dnd_bins, _dnd_hidden = collect_all("tkinterdnd2")

# pyarrow is excluded: the .xls reader now goes through a temporary CSV, which
# measured faster than Arrow registration (0.33 s vs 0.61 s on 10k rows) and
# removes an 80 MB dependency.
# lxml/cryptography/zstandard arrive through duckdb's optional extras and are
# never imported by this code.
EXCLUDES = [
    "numpy",
    "pandas",
    "matplotlib",
    "scipy",
    "pyarrow",
    "lxml",
    "cryptography",
    "zstandard",
    "brotli",
    "snappy",
    "IPython",
    "pytest",
    "setuptools",
    "pip",
    "tkinter.test",
    "test",
]

a = Analysis(
    ["entry.py"],
    pathex=["src"],
    binaries=_xlrd_bins + _openpyxl_bins + _dnd_bins + _cal_bins,
    datas=_xlrd_datas + _openpyxl_datas + _dnd_datas + _cal_datas
    + [("src/peektable/app.ico", ".")],
    hiddenimports=[
        "tkinter",
        "tkinter.ttk",
        "tkinter.filedialog",
        "tkinter.messagebox",
        # Imported lazily inside the .xls reader, so PyInstaller's static
        # analysis cannot see them.
        "xlrd",
    ] + _xlrd_hidden + _openpyxl_hidden + _cal_hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=EXCLUDES,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="peektable",
    # 窗口标题栏和任务栏的图标。不指定的话 Windows 会显示默认的 Python
    # 图标，和 exe 的任务栏图标对不上。
    icon="src/peektable/app.ico",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    # Embeds publisher, product name and version into the PE resource table.
    # An unsigned binary with no metadata shows "未知发布者" and a blank
    # property sheet, which reads as more suspicious than the signing status
    # alone warrants.
    version="version_info.txt",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    name="peektable",
)