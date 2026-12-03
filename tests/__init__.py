"""Shared test setup.

Two things every test needs:

1. Settings IO redirected away from the real profile. The app writes
   %APPDATA%\\peektable\\settings.json on every file open, so an unisolated run
   rewrites the developer's recent-files list.
2. Background materialisation off. It costs seconds per workbook and the
   tests never page deep enough to benefit, while the extra threads make runs
   overlap and slow each other down by an order of magnitude.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

if "PEEKTABLE_SETTINGS" not in os.environ:
    _TMP_DIR = Path(tempfile.mkdtemp(prefix="peektable-tests-"))
    os.environ["PEEKTABLE_SETTINGS"] = str(_TMP_DIR / "settings.json")

# Imported lazily so this file stays importable before src is on sys.path.
def _disable_background() -> None:
    try:
        from peektable import source as _source
    except Exception:
        return
    _source.BACKGROUND_DISABLED = True


_disable_background()

# 整个测试进程共用一个 Tk 根窗口，且永不销毁。
#
# 每个用例各建一个窗口再 destroy() 的话，用例结束时那些 StringVar、
# IntVar 会被 GC 回收；回收发生在非主线程，Tk 就抛
# "main thread is not in main loop"，最后一个用例结束时进程直接崩掉。
_shared_root = None


def shared_root():
    """返回全进程唯一的 Tk 根窗口。"""
    global _shared_root
    if _shared_root is None:
        import tkinter as tk

        window = tk.Tk()
        window.withdraw()
        _shared_root = window
    return _shared_root

def test_window():
    """每次调用都新建一个独立窗口，挂在共享根窗口下。

    Toplevel 可以随时销毁，根窗口永远活着，所以不会出现
    "main thread is not in main loop"。每次新建是必须的：同一个窗口上挂
    两个 PeekTableApp，控件会互相覆盖。
    """
    import tkinter as tk

    window = tk.Toplevel(shared_root())
    # 先摆好尺寸再隐藏。隐藏窗口的高度是 1，虚拟滚动只挂一行，
    # 依赖多行数据的用例会失败；而 update_idletasks 能让尺寸真正生效。
    window.geometry("900x600")
    window.update_idletasks()
    window.withdraw()
    _open_windows.append(window)
    return window

# 记录所有开过的测试窗口，进程退出前统一销毁。
# 单个用例结束时立刻销毁的话，它上面的 Tk 变量被 GC 回收时会撞上
# "main thread is not in main loop"；攒到解释器退出前统一处理就没事。
_open_windows = []


def close_all_windows() -> None:
    """进程退出前统一销毁测试窗口。"""
    while _open_windows:
        window = _open_windows.pop()
        try:
            window.destroy()
        except Exception:
            pass


import atexit as _atexit

_atexit.register(close_all_windows)
