"""项目路径工具。"""

from pathlib import Path


def get_backend_root() -> Path:
    """获取 backend 根目录。

    统一以 backend 为路径基准，避免从不同工作目录启动服务时相对路径漂移。
    """
    return Path(__file__).resolve().parents[2]


def get_abs_path(relative_path: str) -> Path:
    """将 backend 下的相对路径转换为绝对路径。"""
    return get_backend_root() / relative_path
