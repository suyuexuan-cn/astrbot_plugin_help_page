"""把输出模块返回的 Part 翻译成 AstrBot 原生消息结果。

主插件统一在这里发送，第三方模块不接触 event.send，避免平台接口用错。
"""

from __future__ import annotations

from typing import Any

from astrbot.api import logger

from .parts import ChainPart, FilePart, ImagePart, Part, TextPart, VideoPart, VoicePart


def to_result(event: Any, part: Part) -> Any:
    """把一个 Part 转成可以直接 send 的结果对象。"""
    if isinstance(part, TextPart):
        return event.plain_result(part.text)
    if isinstance(part, ImagePart):
        return event.image_result(part.file)
    if isinstance(part, ChainPart):
        return event.chain_result(part.components)
    return _media_result(event, part)


def _media_result(event: Any, part: Part) -> Any:
    """语音 / 文件 / 视频需要按组件类型分流。"""
    from astrbot.core.message.components import File, Record, Video

    if isinstance(part, VoicePart):
        return event.chain_result([Record.fromFileSystem(part.file)])
    if isinstance(part, VideoPart):
        return event.chain_result([Video.fromFileSystem(part.file)])
    if isinstance(part, FilePart):
        component = File(name=part.name or None, file=part.file)
        return event.chain_result([component])
    raise TypeError(f"未知的输出片段类型: {type(part).__name__}")


async def dispatch(event: Any, parts: list[Part]) -> int:
    """逐段发送，返回成功发送的数量。

    Args:
        event: 当前消息事件。
        parts: 输出模块返回的片段列表。

    Returns:
        成功发送的片段数量；单段失败只记日志，不影响后续片段。
    """
    sent = 0
    for part in parts:
        try:
            await event.send(to_result(event, part))
            sent += 1
        except Exception as exc:  # noqa: BLE001 - 单段失败不应中断整体
            logger.warning(f"[help_page] 发送 {type(part).__name__} 失败: {exc}")
    return sent


__all__ = ["dispatch", "to_result"]
