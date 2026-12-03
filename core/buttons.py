"""按钮菜单构建：把条目排成 ActionRow 键盘。

从 main.py 抽出，供 helpout/button 与按钮回调共用。
"""

from __future__ import annotations

from typing import Any

try:
    from astrbot.api.message_components import ActionRow, Button, Plain

    SUPPORTED = True
except ImportError:  # 旧版 AstrBot 没有可移植按钮组件
    ActionRow = Button = Plain = None  # type: ignore
    SUPPORTED = False

DEFAULT_PAGE_SIZE = 12
"""每个分组页展示的指令数（3 列 × 4 行，另留一行导航）。"""

DEFAULT_PER_ROW = 3
"""每行放几个按钮。"""

FALLBACK_TEXT = "当前平台不支持按钮，请发送「帮助 文本」查看可复制的指令列表"


def _bucket(entry: dict[str, Any], mode: str) -> str:
    """按钮分组键：group 用帮助分组，first_char 用指令首字（数字归 #）。"""
    if mode != "first_char":
        return str(entry.get("group") or "其他")
    command = str(entry.get("command") or "").strip()
    if not command:
        return "#"
    first = command[0]
    if first.isdigit():
        return "#"
    if first.isascii() and first.isalpha():
        return first.upper()
    return first


def options(state: dict[str, Any]) -> dict[str, Any]:
    """从页面配置里读出按钮设置。"""
    raw = state.get("button") or {}
    per_row = DEFAULT_PER_ROW
    page_size = DEFAULT_PAGE_SIZE
    try:
        per_row = max(1, min(5, int(raw.get("per_row") or per_row)))
    except (TypeError, ValueError):
        pass
    try:
        page_size = max(1, min(20, int(raw.get("page_size") or page_size)))
    except (TypeError, ValueError):
        pass
    page_size = min(page_size, per_row * 4)

    mode = str(raw.get("mode") or "")
    if mode not in {"group", "flat", "first_char"}:
        mode = "flat" if raw.get("group_first") is False else "group"
    nav = str(raw.get("nav") or "")
    if nav not in {"step", "edges", "numbers"}:
        nav = "step"
    return {
        "group_first": mode != "flat",
        "mode": mode,
        "nav": nav,
        "per_row": per_row,
        "page_size": page_size,
        "hint": str(raw.get("hint") or "").strip() or "点击下方按钮直接执行指令。",
    }


def groups(entries: list[dict[str, Any]], mode: str = "group") -> list[str]:
    """按条目顺序收集分组键。"""
    names: list[str] = []
    for entry in entries:
        name = _bucket(entry, mode)
        if name not in names:
            names.append(name)
    return names


def only_clickable(entries: list[dict[str, Any]], resolve_command) -> list[dict[str, Any]]:
    """筛出能真正点击执行的条目。"""
    result: list[dict[str, Any]] = []
    for entry in entries:
        if entry.get("kind") != "command" or entry.get("is_group"):
            continue
        if not str(entry.get("command") or "").strip():
            continue
        if resolve_command(str(entry.get("key") or "")):
            result.append(entry)
    return result


def _nav_buttons(
    opts: dict[str, Any], page: int, pages: int, group: str, back: bool
) -> list[Any]:
    """翻页按钮：step=上/下页，edges=首页末页+上下，numbers=页码。"""
    nav: list[Any] = []
    if back:
        nav.append(
            Button(
                id="help_page:nav:back",
                label="返回",
                action=Button.CallbackAction(data={"g": ""}),
            )
        )
    style = opts["nav"]
    if style == "numbers":
        capacity = 5 - (1 if back else 0)
        start = max(0, min(page - capacity // 2, pages - capacity))
        end = min(pages, start + capacity)
        for index in range(start, end):
            nav.append(
                Button(
                    id=f"help_page:page:{index}",
                    label=str(index + 1),
                    action=Button.CallbackAction(data={"g": group, "p": index}),
                    style=(
                        Button.Style.PRIMARY if index == page else Button.Style.DEFAULT
                    ),
                )
            )
        return nav
    if style == "edges":
        if page > 0:
            nav.append(
                Button(
                    id="help_page:nav:first",
                    label="首页",
                    action=Button.CallbackAction(data={"g": group, "p": 0}),
                )
            )
            nav.append(
                Button(
                    id="help_page:nav:prev",
                    label="上一页",
                    action=Button.CallbackAction(data={"g": group, "p": page - 1}),
                    style=Button.Style.PRIMARY,
                )
            )
        if page < pages - 1:
            nav.append(
                Button(
                    id="help_page:nav:next",
                    label="下一页",
                    action=Button.CallbackAction(data={"g": group, "p": page + 1}),
                    style=Button.Style.PRIMARY,
                )
            )
            nav.append(
                Button(
                    id="help_page:nav:last",
                    label="末页",
                    action=Button.CallbackAction(data={"g": group, "p": pages - 1}),
                )
            )
        return nav
    if page > 0:
        nav.append(
            Button(
                id="help_page:nav:prev",
                label="上一页",
                action=Button.CallbackAction(data={"g": group, "p": page - 1}),
                style=Button.Style.PRIMARY,
            )
        )
    if page < pages - 1:
        nav.append(
            Button(
                id="help_page:nav:next",
                label="下一页",
                action=Button.CallbackAction(data={"g": group, "p": page + 1}),
                style=Button.Style.PRIMARY,
            )
        )
    return nav


def _group_chain(
    names: list[str], subtitle: str, page: int, opts: dict[str, Any]
) -> list[Any] | None:
    """分组索引页：每个分组一个按钮。"""
    if not names:
        return None
    page_size = opts["page_size"]
    pages = max(1, (len(names) + page_size - 1) // page_size)
    page = max(0, min(page, pages - 1))
    start = page * page_size
    chunk = names[start : start + page_size]

    rows: list[Any] = []
    for offset in range(0, len(chunk), opts["per_row"]):
        buttons = [
            Button(
                id=f"help_page:group:{start + offset + i}",
                label=name,
                action=Button.CallbackAction(data={"g": name}),
            )
            for i, name in enumerate(chunk[offset : offset + opts["per_row"]])
        ]
        if buttons:
            rows.append(ActionRow(buttons=buttons, fallback_text=FALLBACK_TEXT))
    if not rows:
        return None

    nav = _nav_buttons(opts, page, pages, "", False)
    if nav:
        rows.append(ActionRow(buttons=nav))

    header = str(subtitle or "").strip()
    header = (
        f"{header} · 选择分组（第 {page + 1}/{pages} 页）"
        if pages > 1
        else f"{header} · 选择分组"
    )
    return [Plain(f"{header}\n{opts['hint']}"), *rows]


def build_button_chain(
    entries: list[dict[str, Any]],
    state: dict[str, Any],
    subtitle: str = "",
    page: int = 0,
    group: str = "",
) -> list[Any] | None:
    """把一页指令排成 ActionRow 键盘；只有一个分组时直接进指令页。"""
    if not SUPPORTED or not entries:
        return None
    opts = options(state)
    mode = opts["mode"]
    names = groups(entries, mode)
    page_size = opts["page_size"]
    per_row = opts["per_row"]

    if mode != "flat":
        if not group:
            if len(names) > 1:
                return _group_chain(names, subtitle, page, opts)
            group = names[0]
        group_entries = [entry for entry in entries if _bucket(entry, mode) == group]
    else:
        group = ""
        group_entries = entries

    pages = max(1, (len(group_entries) + page_size - 1) // page_size)
    page = max(0, min(page, pages - 1))
    start = page * page_size
    chunk = group_entries[start : start + page_size]

    rows: list[Any] = []
    for offset in range(0, len(chunk), per_row):
        buttons = []
        for index, entry in enumerate(chunk[offset : offset + per_row], start + offset):
            command = str(entry.get("command") or "").strip()
            if not command:
                continue
            buttons.append(
                Button(
                    id=f"help_page:run:{index}",
                    label=command,
                    action=Button.CallbackAction(
                        data={
                            "key": str(entry.get("key") or ""),
                            "command": command,
                        }
                    ),
                )
            )
        if buttons:
            rows.append(ActionRow(buttons=buttons, fallback_text=FALLBACK_TEXT))
    if not rows:
        return None

    back = mode != "flat" and len(names) > 1
    nav = _nav_buttons(opts, page, pages, group, back)
    if nav:
        rows.append(ActionRow(buttons=nav))

    header = str(subtitle or "").strip()
    if group:
        header = f"{header} · {group}"
    if pages > 1:
        header = f"{header}（第 {page + 1}/{pages} 页）"
    return [Plain(f"{header}\n{opts['hint']}"), *rows]
