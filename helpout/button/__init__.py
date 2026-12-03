"""可点击按钮输出（测试功能，按平台能力自动取舍）。"""

from __future__ import annotations

from typing import Any

from ..base import HelpContext, HelpOutput
from ..parts import ChainPart, Part, TextPart
from .build import build_chain, describe_chain, supports


def _platform_name(event: Any) -> str:
    """取当前平台适配器名。"""
    if event is None:
        return ""
    try:
        return str(event.get_platform_name())
    except Exception:  # noqa: BLE001 - 预览场景不一定有事件
        return ""


def _state(ctx: HelpContext) -> dict[str, Any]:
    """把模块设置包成 build_chain 需要的 state 形状。"""
    return {
        "button": {
            "mode": ctx.setting("mode", "group"),
            "nav": ctx.setting("nav", "step"),
            "page_size": ctx.setting("page_size", 12),
            "per_row": ctx.setting("per_row", 3),
            "hint": ctx.setting("hint", ""),
        }
    }


def chain_for(ctx: HelpContext, page: int = 0, group: str = "") -> list[Any] | None:
    """按模块设置生成一页按钮。"""
    subtitle = str(ctx.setting("subtitle") or "").strip() or ctx.subtitle
    return build_chain(
        ctx.entries, _state(ctx), subtitle, page, group, _platform_name(ctx.event)
    )


class ButtonOutput(HelpOutput):
    """把指令排成 ActionRow 按钮菜单。"""

    key = "button"
    label = "可点击按钮"
    description = "按钮菜单，点击直接执行（测试功能）"
    builtin = True

    def available(self, ctx: HelpContext) -> bool:
        """只有启用且平台能真渲染按钮时才可用。"""
        if not ctx.setting("enabled", False):
            return False
        return supports(_platform_name(ctx.event))

    async def send(self, ctx: HelpContext) -> list[Part]:
        """生成按钮消息链；不可用时退回文本。"""
        from ..text import render

        chain = chain_for(ctx)
        if chain is None:
            return [TextPart(render(ctx))]
        return [ChainPart(chain)]

    async def preview(self, ctx: HelpContext) -> dict[str, Any]:
        """把 build_chain() 的结果序列化给插件页画键盘。"""
        chain = chain_for(ctx)
        described = describe_chain(chain)
        return {
            "text": described["text"] or f"共 {len(ctx.entries)} 条指令",
            "auto_text": described["text"],
            "button": described,
        }


OUTPUT = ButtonOutput()
