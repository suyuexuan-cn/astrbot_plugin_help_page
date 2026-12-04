"""按钮菜单构建：条目 → ActionRow 键盘。"""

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

NO_BUTTON_PLATFORMS = frozenset(
    {"aiocqhttp", "weixin_oc", "weixin_official_account", "misskey"}
)
"""只会把 ActionRow 降级成一行提示文字的适配器；这些平台直接发文本更清爽。"""

PER_ROW_LIMITS = {
    "line": 4,
    "wecom": 6,
    "wecom_ai_bot": 6,
}
"""单行按钮数的平台硬上限，超了平台会直接抛错；未列出的按 DEFAULT_PER_ROW_LIMIT。"""

DEFAULT_PER_ROW_LIMIT = 5
"""大多数适配器（QQ 官方 / Discord / Telegram / Slack / 飞书 / KOOK / Satori）的上限。"""

MAX_ROWS = 5
"""平台行数上限；内容占 MAX_ROWS - 1 行，导航永远单独占最后一行。"""


def supports(platform: str) -> bool:
    """当前平台是否值得发按钮；空平台（插件页预览）按支持处理。"""
    return platform not in NO_BUTTON_PLATFORMS


def per_row_limit(platform: str) -> int:
    """该平台一行的按钮数上限。"""
    return PER_ROW_LIMITS.get(platform, DEFAULT_PER_ROW_LIMIT)


def bucket(entry: dict[str, Any], mode: str) -> str:
    """分组键：group 用帮助分组，first_char 用指令首字（数字归 #）。"""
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


def options(state: dict[str, Any], platform: str = "") -> dict[str, Any]:
    """从设置里读出按钮参数，并按当前平台钳制范围。"""
    raw = state.get("button") or {}
    limit = per_row_limit(platform)
    per_row = min(DEFAULT_PER_ROW, limit)
    page_size = DEFAULT_PAGE_SIZE
    try:
        per_row = max(1, min(limit, int(raw.get("per_row") or per_row)))
    except (TypeError, ValueError):
        pass
    try:
        page_size = max(1, min(20, int(raw.get("page_size") or page_size)))
    except (TypeError, ValueError):
        pass
    page_size = min(page_size, per_row * (MAX_ROWS - 1))

    mode = str(raw.get("mode") or "")
    if mode not in {"group", "flat", "first_char"}:
        mode = "flat" if raw.get("group_first") is False else "group"
    nav = str(raw.get("nav") or "")
    if nav not in {"step", "edges", "numbers"}:
        nav = "step"
    return {
        "mode": mode,
        "nav": nav,
        "per_row": per_row,
        "page_size": page_size,
        "hint": str(raw.get("hint") or "").strip() or "点击下方按钮直接执行指令。",
    }


def group_names(entries: list[dict[str, Any]], mode: str = "group") -> list[str]:
    """按条目顺序收集分组键。"""
    names: list[str] = []
    for entry in entries:
        name = bucket(entry, mode)
        if name not in names:
            names.append(name)
    return names


def nav_buttons(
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
    room = opts["per_row"]
    if style == "numbers":
        capacity = room - (1 if back else 0)
        start = max(0, min(page - capacity // 2, pages - capacity))
        for index in range(start, min(pages, start + capacity)):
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


def _fit(rows: list[Any], nav: list[Any], per_row: int) -> list[Any]:
    """把导航按钮收紧到一行：放不下就先并进上一行的空位，再放不下就截断。

    LINE 那种一行只有 4 个的上限下，edges 的「首页/上一页/下一页/末页」加「返回」
    会超出单行；直接拼成一行平台会静默丢按钮，所以先找上一行的空位。
    """
    if len(nav) > per_row and rows:
        last = getattr(rows[-1], "buttons", None) or []
        room = per_row - len(last)
        if room > 0:
            rows[-1] = ActionRow(
                buttons=[*last, *nav[:room]], fallback_text=FALLBACK_TEXT
            )
            nav = nav[room:]
    if len(nav) > per_row:
        # 放不下就先牺牲首末页，返回与上下页才是必须的
        nav = [b for b in nav if b.label not in {"首页", "末页"}] or nav
    if nav:
        rows.append(ActionRow(buttons=nav[:per_row]))
    return rows


def build_chain(
    entries: list[dict[str, Any]],
    state: dict[str, Any],
    subtitle: str = "",
    page: int = 0,
    group: str = "",
    platform: str = "",
) -> list[Any] | None:
    """把一页指令排成 ActionRow 键盘。"""
    if not SUPPORTED or not entries:
        return None
    opts = options(state, platform)
    mode = opts["mode"]
    names = group_names(entries, mode)

    if mode != "flat":
        if not group:
            if len(names) > 1:
                return _group_chain(names, subtitle, page, opts)
            group = names[0]
        group_entries = [e for e in entries if bucket(e, mode) == group]
    else:
        group = ""
        group_entries = entries

    page_size = opts["page_size"]
    pages = max(1, (len(group_entries) + page_size - 1) // page_size)
    page = max(0, min(page, pages - 1))
    start = page * page_size
    chunk = group_entries[start : start + page_size]

    rows: list[Any] = []
    for offset in range(0, len(chunk), opts["per_row"]):
        buttons = []
        for index, entry in enumerate(
            chunk[offset : offset + opts["per_row"]], start + offset
        ):
            command = str(entry.get("command") or "").strip()
            if not command:
                continue
            # command 是显示名，real 才是真正注册的指令；回调必须用 real
            real = str(entry.get("real") or "").strip() or command
            buttons.append(
                Button(
                    id=f"help_page:run:{index}",
                    label=command,
                    action=Button.CallbackAction(
                        data={
                            "key": str(entry.get("key") or ""),
                            "command": command,
                            "real": real,
                        }
                    ),
                )
            )
        if buttons:
            rows.append(ActionRow(buttons=buttons, fallback_text=FALLBACK_TEXT))
    if not rows:
        return None

    back = mode != "flat" and len(names) > 1
    nav = nav_buttons(opts, page, pages, group, back)
    if nav:
        rows = _fit(rows, nav, opts["per_row"])

    header = str(subtitle or "").strip()
    if group:
        header = f"{header} · {group}"
    if pages > 1:
        header = f"{header}（第 {page + 1}/{pages} 页）"
    return [Plain(f"{header}\n{opts['hint']}"), *rows]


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

    nav = nav_buttons(opts, page, pages, "", False)
    if nav:
        rows = _fit(rows, nav, opts["per_row"])

    header = str(subtitle or "").strip()
    header = (
        f"{header} · 选择分组（第 {page + 1}/{pages} 页）"
        if pages > 1
        else f"{header} · 选择分组"
    )
    return [Plain(f"{header}\n{opts['hint']}"), *rows]


def describe_chain(chain: list[Any] | None) -> dict[str, Any]:
    """把 build_chain() 的结果转成可序列化的结构，供插件页画键盘预览。

    返回 {"text": 头部文字, "rows": [[{label, style, data}, ...], ...]}。
    ActionRow 的按钮在旧版 AstrBot 里可能取不到 label，这里统一用 getattr 兜底。
    """
    if not chain:
        return {"text": "", "rows": []}

    text = ""
    rows: list[list[dict[str, Any]]] = []
    for item in chain:
        buttons = getattr(item, "buttons", None)
        if buttons is None:
            # Plain 之类的文本段：取它的 text 作为头部说明
            content = getattr(item, "text", None)
            if content and not text:
                text = str(content)
            continue
        row: list[dict[str, Any]] = []
        for btn in buttons:
            action = getattr(btn, "action", None)
            data = getattr(action, "data", None)
            style = getattr(btn, "style", None)
            row.append(
                {
                    "label": str(getattr(btn, "label", "") or ""),
                    "style": str(getattr(style, "value", style) or "default"),
                    "data": dict(data) if isinstance(data, dict) else {},
                }
            )
        if row:
            rows.append(row)
    return {"text": text, "rows": rows}
