"""知识库文件处理工具。"""

import hashlib
from pathlib import Path
from typing import Iterable


def get_file_md5_hex(filepath: Path) -> str:
    """计算文件 MD5,用于知识库去重。"""
    md5_obj = hashlib.md5()
    with filepath.open("rb") as f:
        while chunk := f.read(4096):
            md5_obj.update(chunk)
    return md5_obj.hexdigest()


def listdir_with_allowed_type(path: Path, allowed_types: Iterable[str]) -> list[Path]:
    """列出目录下后缀被允许的文件。

    simple RAG fallback 会用它扫描当前 provider 的知识源文件目录。
    """
    if not path.exists() or not path.is_dir():
        return []

    suffixes = tuple(f".{item.lstrip('.')}" for item in allowed_types)
    return [item for item in path.iterdir() if item.is_file() and item.suffix in suffixes]


def read_text_file(filepath: Path) -> str:
    """按 UTF-8 读取文本文件，供 simple 知识库检索使用。"""
    return filepath.read_text(encoding="utf-8")
