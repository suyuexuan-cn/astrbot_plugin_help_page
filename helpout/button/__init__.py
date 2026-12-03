"""可点击按钮输出（测试功能，仅 QQ 官方机器人）。"""

from __future__ import annotations

from typing import Any

from ..base import HelpContext, HelpOutput
from ..parts import ChainPart, Part, TextPart

BUTTON_PLATFORMS = frozenset({"qq_official", "qq_official_webhook"})
"""目前仅这两个适配器真正可用。"""


def _platform_name(event: Any) -> str:
    """取当前平台适配器名。"""
    if event is None:
        return ""
    try:
        return str(event.get_platform_name())
    except Exception:  # noqa: BLE001 - 预览场景不一定有事件
        return ""


def _options(ctx: HelpContext) -> dict[str, Any]:
    """把模块设置转成 core.buttons 需要的形式。"""
    state = {
        "button": {
            "mode": ctx.setting("mode", "group"),
            "nav": ctx.setting("nav", "step"),
            "page_size": ctx.setting("page_size", 12),
            "per_row": ctx.setting("per_row", 3),
            "hint": ctx.setting("hint", ""),
        }
    }
    return state


def build_chain(
    ctx: HelpContext, page: int = 0, group: str = ""
) -> list[Any] | None:
    """按模块设置生成一页按钮。"""
    from ...core.buttons import build_button_chain

    subtitle = str(ctx.setting("subtitle") or "").strip() or ctx.subtitle
    return build_button_chain(
        entries=ctx.entries,
        state=_options(ctx),
        subtitle=subtitle,
        page=page,
        group=group,
    )


class ButtonOutput(HelpOutput):
    """把指令排成 ActionRow 按钮菜单。"""

    key = "button"
    label = "可点击按钮"
    description = "按钮菜单，点击直接执行（测试功能）"
    builtin = True

    def available(self, ctx: HelpContext) -> bool:
        """只有启用且平台受支持时才可用。"""
        if not ctx.setting("enabled", False):
            return False
        return _platform_name(ctx.event) in BUTTON_PLATFORMS

    async def send(self, ctx: HelpContext) -> list[Part]:
        """生成按钮消息链；不可用时退回文本。"""
        from ..text import render

        chain = build_chain(ctx)
        if chain is None:
            return [TextPart(render(ctx))]
        return [ChainPart(chain)]

    async def preview(self, ctx: HelpContext) -> dict[str, Any]:
        """按钮没有图片预览，返回文字说明即可。"""
        rows = build_chain(ctx) or []
        return {"text": f"按钮预览：{len(rows)} 个消息段（仅实际发送时可见）"}


OUTPUT = ButtonOutput()
