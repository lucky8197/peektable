"""小型持久化配置。

记住上次打开文件所在的目录、窗口尺寸，以及用户选择的每页行数。
写在用户目录下而不是安装目录，因为打包后的程序可能被放在只读位置。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

__all__ = ["Settings", "load_settings", "save_settings"]


def _settings_path() -> Path:
    """配置文件的位置。

    PEEKTABLE_SETTINGS 可以覆盖这个位置，测试套件用它把自己的写入挡在
    真实配置之外。没有这个开关时，每跑一次测试就会用临时路径覆盖掉开发者
    的最近文件列表。
    """
    override = os.environ.get("PEEKTABLE_SETTINGS")
    if override:
        return Path(override)
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return Path(base) / "peektable" / "settings.json"


def reset_settings_path_cache() -> None:
    """空操作，保留是为了接口清晰；路径每次都重新解析。"""
    return None


class Settings:
    """配置文件的内存视图。"""

    def __init__(self, data: Optional[dict] = None):
        data = data or {}
        self.last_dir: str = str(data.get("last_dir") or "")
        self.window_geometry: str = str(data.get("window_geometry") or "")
        self.recent: list = list(data.get("recent") or [])[:10]
        # 每页行数属于单机的工作习惯：翻宽表的人和逐条读记录的人需要的行数
        # 不一样，每次启动都重新选一遍是种负担。
        try:
            self.page_size: int = int(data.get("page_size") or 0)
        except (TypeError, ValueError):
            self.page_size = 0

    def as_dict(self) -> dict:
        return {
            "last_dir": self.last_dir,
            "window_geometry": self.window_geometry,
            "recent": self.recent,
            "page_size": self.page_size,
        }

    def remember_file(self, path: str | Path) -> None:
        """记录文件本身和它所在的目录。"""
        file_path = Path(path)
        self.last_dir = str(file_path.parent)
        entry = str(file_path)
        self.recent = [entry] + [p for p in self.recent if p != entry]
        self.recent = self.recent[:10]


def load_settings() -> Settings:
    try:
        with open(_settings_path(), encoding="utf-8") as handle:
            return Settings(json.load(handle))
    except (OSError, ValueError):
        # 配置损坏或不存在不值得报错，用默认值启动即可。
        return Settings()


def save_settings(settings: Settings) -> None:
    try:
        target = _settings_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8") as handle:
            json.dump(settings.as_dict(), handle, ensure_ascii=False, indent=2)
    except OSError:
        # 存配置失败绝不能打断用户正在做的事。
        pass
