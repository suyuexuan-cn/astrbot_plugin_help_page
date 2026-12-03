"""文字输出的渲染实现：条目 → 可复制的纯文本。"""

from __future__ import annotations

from typing import Any

from ...core.engine import FEATURE_MARK, entry_mark, is_feature


def build_text(
    groups: list[dict[str, Any]],
    subtitle: str,
    show_group_header: bool = True,
    feature_mark: str = FEATURE_MARK,
    version_text: str = "",
    show_version: bool = True,
    show_description: bool = True,
    show_alias: bool = True,
) -> str:
    """把分组条目排成纯文本。

    Args:
        groups: 分组结构。
        subtitle: 副标题。
        show_group_header: 是否打印【分组名】。
        feature_mark: 非指令条目的默认标注。
        version_text: 版本行文字。
        show_version: 是否打印版本行。
        show_description: 是否打印说明行。
        show_alias: 是否在标题后追加 [别名]。

    Returns:
        可直接发送的文本。
    """
    lines = [subtitle]

    version_line = version_text.strip()
    if show_version and version_line:
        lines.append(version_line)

    blocks = _blocks(groups, show_group_header)
    for name, entries in blocks:
        if not entries:
            continue
        lines.append("")
        if name:
            lines.append(f"【{name}】")
        for entry in entries:
            lines.append(_head(entry, feature_mark, show_alias))
            if show_description and entry["description"]:
                lines.append(f"  {entry['description']}")
    return "\n".join(lines)


def _blocks(
    groups: list[dict[str, Any]], show_group_header: bool
) -> list[tuple[str, list[dict[str, Any]]]]:
    """整理成文本块；关掉分组标题时全部合并成一块。"""
    if show_group_header:
        return [
            (str(group.get("name") or "其他"), group["entries"]) for group in groups
        ]
    merged = [entry for group in groups for entry in group["entries"]]
    return [("", merged)] if merged else []


def _head(
    entry: dict[str, Any], feature_mark: str = FEATURE_MARK, show_alias: bool = True
) -> str:
    """单条标题行：指令带斜杠，标注追加在末尾。"""
    aliases = (
        " ".join(f"[{alias}]" for alias in entry["aliases"]) if show_alias else ""
    )
    head = str(entry["command"]) if is_feature(entry) else f"/{entry['command']}"
    mark = entry_mark(entry, feature_mark)
    if mark:
        head = f"{head}  {mark}"
    return f"{head} {aliases}".rstrip()
