"""可点击按钮输出（测试功能，仅 QQ 官方机器人）。"""

from __future__ import annotations

from typing import Any

from ..base import HelpContext, HelpOutput
from ..parts import ChainPart, Part, TextPart

BUTTON_PLATFORMS = frozenset({"qq_official", "qq_official_webhook"})
"""目前仅这两个适配器真正可用。"""


class ButtonOutput(HelpOutput):
    """把指令排成 ActionRow 按钮菜单。"""

    key = "button"
    label = "可点击按钮"
    description = "按钮菜单，点击直接执行（测试功能）"
    builtin = True

    async def send(self, ctx: HelpContext) -> list[Part]:
        """生成按钮消息链；无可用条目时退回文本。"""
        chain = build_chain(ctx, platform_name=_platform_name(ctx.event))
        if chain is None:
            from ..text import render

            return [TextPart(render(ctx))]
        return [ChainPart(chain)]


def _platform_name(event: Any) -> str:
    """取当前平台适配器名。"""
    if event is None:
        return ""
    try:
        return str(event.get_platform_name())
    except Exception:  # noqa: BLE001 - 预览场景不一定有事件
        return ""


def build_chain(ctx: HelpContext, platform_name: str = "", page: int = 0, group: str = "") -> list[Any] | None:
    """把条目排成 ActionRow 列表；不可用时返回 None。"""
    from ...core.buttons import build_button_chain

    return build_button_chain(
        entries=ctx.entries,
        state=ctx.state,
        subtitle=str((ctx.state.get("text") or {}).get("subtitle") or "").strip()
        or ctx.subtitle,
        page=page,
        group=group,
    )


OUTPUT = ButtonOutput()
