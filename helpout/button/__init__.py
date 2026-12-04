"""可点击按钮输出（测试功能，按平台能力自动取舍）。"""

from __future__ import annotations

from typing import Any

from astrbot.api import logger
from astrbot.api.message_components import Plain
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


def _wake_prefix(event: Any) -> str:
    """读当前会话真实的唤醒前缀（用户可能把 "/" 改成别的）。

    读不到就回落到 AstrBot 的默认值 `/`。
    """
    default = "/"
    context = getattr(StarTools, "_context", None)
    if context is None:
        return default
    try:
        umo = str(getattr(event, "unified_msg_origin", "") or "")
    except Exception:  # noqa: BLE001 - 取不到就按默认
        umo = ""
    try:
        conf = context.get_config(umo)
        prefixes = conf.get("wake_prefix") if conf else None
    except Exception:  # noqa: BLE001 - 配置接口变动时回落
        return default
    if isinstance(prefixes, str):
        return prefixes.strip() or default
    if isinstance(prefixes, list):
        for item in prefixes:
            text = str(item or "").strip()
            if text:
                return text
    return default


def _platform_adapter(event: Any) -> Any:
    """按事件所属平台找到适配器实例，用来自己建事件。

    `StarTools.create_event()` 内部也是这么找的，但它创建后就 commit，
    中间没机会补 `is_at_or_wake_command`，所以这里自己走一遍。
    """
    context = getattr(StarTools, "_context", None)
    if context is None:
        return None
    try:
        platforms = context.platform_manager.get_insts()
    except Exception:  # noqa: BLE001 - 接口变动时回落
        return None
    platform_id = str(event.get_platform_id() or "")
    platform_name = str(event.get_platform_name() or "")
    for adapter in platforms:
        meta = adapter.meta()
        if meta.id == platform_id:
            return adapter
    for adapter in platforms:
        meta = adapter.meta()
        if meta.name == platform_name:
            return adapter
    return None


def command_text(command: str, wake_prefix: str) -> str:
    """拼出能被 AstrBot 识别为指令的消息文本。

    指令过滤器比对的是「去掉唤醒前缀后的消息文本」，所以文本必须带前缀，
    否则它只是个普通聊天内容，进不了指令解析。

    Args:
        command: 真实注册的指令名（不带前缀）。
        wake_prefix: AstrBot 的唤醒前缀，通常为 "/"。

    Returns:
        形如 "/帮助" 的完整指令文本。
    """
    name = command.strip()
    if not name:
        return ""
    prefix = (wake_prefix or "").strip()
    if not prefix or name.startswith(prefix):
        return name
    return f"{prefix}{name}"


async def replay(event: Any, command: str, wake_prefix: str = "") -> bool:
    """把按钮点击还原成「用户发送了该指令」，交回 AstrBot 管道执行。

    **不能直接用 `StarTools.create_event()`**：它只设 `is_wake`，不设
    `is_at_or_wake_command`；而 `WakingCheckStage` 看到 `is_wake` 已经是 True
    就会整段跳过唤醒前缀匹配，`is_at_or_wake_command` 永远停在 False，
    于是 `CommandFilter.filter()` 第一行就返回 False——消息进了管道却匹配不到
    任何指令，用户点了按钮像没反应。

    所以这里自己建事件，在 commit 之前把两个标记都设上。设
    `is_at_or_wake_command` 是与 At 机器人等价的「这条消息就该被当指令处理」，
    因此文本不再依赖唤醒前缀（用户改过 `wake_prefix` 也不受影响）。

    不伪造 At 消息段：注入 At 会让别的插件误以为用户在 @ 机器人，把消息
    转去它自己处理。
    """
    if event is None:
        return False
    text = command_text(command, wake_prefix or _wake_prefix(event))
    if not text:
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
            message=[Plain(text)],
            message_str=text,
            raw_message=event.message_obj.raw_message,
            group_id=event.message_obj.group_id or "",
        )
        adapter = _platform_adapter(event)
        if adapter is None:
            # 拿不到适配器时退回官方接口：至少 is_wake 是对的，
            # 但会因为没有 is_at_or_wake_command 而匹配不到指令。
            logger.warning("[help_page] 找不到平台适配器，按钮指令可能无法执行")
            await StarTools.create_event(abm, platform=event.get_platform_id())
            return False
        replay_event = adapter.create_event(abm)
        replay_event.is_wake = True
        # 关键：跳过唤醒词匹配，等价于「用户 @ 了机器人」
        replay_event.is_at_or_wake_command = True
        adapter.commit_event(replay_event)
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
