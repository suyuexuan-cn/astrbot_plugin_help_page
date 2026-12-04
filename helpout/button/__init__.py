"""可点击按钮输出（测试功能，按平台能力自动取舍）。"""

from __future__ import annotations

from typing import Any

from astrbot.api import logger
from astrbot.api.message_components import At, Plain
from astrbot.api.star import StarTools

from ..base import HelpContext, HelpOutput
from ..parts import ChainPart, Part, TextPart
from .build import build_chain, describe_chain, supports

ACTION_PREFIX = "help_page:"
"""本模块认领的按钮 id 前缀；主插件按它把点击转回来。"""

ENTRY_MISSING = "这条指令已经不存在了，请重新发送「帮助」。"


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


def clickable_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """筛出能点着执行的条目：真实注册、不带子指令的普通命令。

    `real` 由扫描端写入（插件页改显示名不会动它），拿不到就说明这条不是
    真正注册的指令，点了也执行不了。
    """
    return [
        entry
        for entry in entries
        if entry.get("kind") == "command"
        and not entry.get("is_group")
        and str(entry.get("command") or "").strip()
        and str(entry.get("real") or "").strip()
    ]


def chain_for(
    ctx: HelpContext,
    entries: list[dict[str, Any]] | None = None,
    page: int = 0,
    group: str = "",
) -> list[Any] | None:
    """按模块设置生成一页按钮；entries 省略时用当前上下文里的可点击条目。"""
    target = clickable_entries(ctx.entries) if entries is None else entries
    subtitle = str(ctx.setting("subtitle") or "").strip() or ctx.subtitle
    return build_chain(
        target, _state(ctx), subtitle, page, group, _platform_name(ctx.event)
    )


async def replay(event: Any, command: str) -> bool:
    """把按钮点击还原成「用户发送了该指令」，交回 AstrBot 管道执行。"""
    if event is None or not command:
        return False
    try:
        raw_type = event.message_obj.type
        message_type = getattr(raw_type, "value", raw_type)
        # QQ 官方适配器按 raw_message 判断发送场景；留空会报
        # “不支持的消息源类型 <class 'NoneType'>”，消息直接丢失。
        abm = await StarTools.create_message(
            type=message_type,
            self_id=event.get_self_id(),
            session_id=event.get_session_id(),
            sender=event.message_obj.sender,
            message=[At(qq=event.get_self_id()), Plain(command)],
            message_str=command,
            raw_message=event.message_obj.raw_message,
            group_id=event.message_obj.group_id or "",
        )
        await StarTools.create_event(abm, platform=event.get_platform_id())
    except Exception as e:  # noqa: BLE001 - 平台/版本差异不应让插件崩掉
        logger.warning(f"[help_page] 按钮指令重放失败: {e}")
        return False
    return True


class ButtonOutput(HelpOutput):
    """把指令排成 ActionRow 按钮菜单。"""

    key = "button"
    label = "可点击按钮"
    description = "按钮菜单，点击直接执行（测试功能）"
    builtin = True
    action_prefix = ACTION_PREFIX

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

    async def handle_action(
        self, ctx: HelpContext, action_id: str, data: dict[str, Any]
    ) -> list[Part]:
        """处理点击：指令按钮直接执行，翻页按钮重发新一页。"""
        command = str(data.get("real") or "").strip()
        if command:
            if not await replay(ctx.event, command):
                return [TextPart(ENTRY_MISSING)]
            return []

        try:
            page = int(data.get("p") or 0)
        except (TypeError, ValueError):
            page = 0
        entries = clickable_entries(ctx.entries)
        chain = chain_for(ctx, entries, page, str(data.get("g") or ""))
        return [ChainPart(chain)] if chain is not None else []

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
