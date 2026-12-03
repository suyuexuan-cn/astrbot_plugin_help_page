"""条目整理：分组折叠与副标题（输出实现在 helpout/ 各模块内）。

这里只留所有输出模块共用的「条目 → 分组」「条目 → 副标题」两个纯函数；
具体的图片渲染、文本排版已分别搬到 helpout/image 与 helpout/text。
"""

from __future__ import annotations

from typing import Any


def build_groups(
    entries: list[dict[str, Any]],
    state: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """把已排序的条目折叠成分组结构，并附带分组说明。

    Args:
        entries: merge_entries() 的输出，已按分组与手动顺序排好。
        state: HelpStore.state，用于读取分组说明。

    Returns:
        形如 [{"name": 分组名, "description": 说明, "entries": [...]}, ...] 的列表。
    """
    group_meta = (state or {}).get("groups") or {}
    groups: list[dict[str, Any]] = []
    index: dict[str, int] = {}

    for entry in entries:
        name = entry.get("group") or "其他"
        if name not in index:
            meta = group_meta.get(name)
            description = meta.get("description") if isinstance(meta, dict) else ""
            index[name] = len(groups)
            groups.append(
                {"name": name, "description": str(description or ""), "entries": []}
            )
        groups[index[name]]["entries"].append(entry)

    return groups


def build_subtitle(keyword: str, count: int) -> str:
    """生成帮助输出的副标题。"""
    if keyword:
        return f"关键词「{keyword}」· {count} 条"
    return f"共 {count} 条指令"
