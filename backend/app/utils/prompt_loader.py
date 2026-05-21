"""Prompt 加载工具。
加载 system prompt、mode prompt 和 RAG prompt。
"""

from functools import lru_cache

from .path_tool import get_abs_path


@lru_cache(maxsize=16)
def load_prompt(relative_path: str) -> str:
    """从 backend 根目录加载 prompt 文件。

    加 lru_cache 是为了避免每次规划都重复读取系统提示词和模式提示词。
    """
    return get_abs_path(relative_path).read_text(encoding="utf-8")


def load_trip_planner_prompt(mode: str = "default") -> str:
    """加载旅行规划 Agent 系统提示词。

    最终 prompt 由通用系统提示词和 planning_mode 对应的模式提示词拼接而成。
    """
    base_prompt = load_prompt("prompts/trip_planner_system.txt")
    mode_path = f"prompts/modes/{mode}.txt"

    try:
        mode_prompt = load_prompt(mode_path)
    except FileNotFoundError:
        mode_prompt = load_prompt("prompts/modes/default.txt")

    return f"{base_prompt}\n\n{mode_prompt}"


def load_rag_prompt() -> str:
    """加载 RAG 检索结果摘要提示词。
       该提示词不在我们的agent中使用，只在rag检索过程中拼接chain时使用。
    """
    return load_prompt("prompts/travel_rag_summarize.txt")
