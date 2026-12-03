"""图片合成输出。"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from astrbot.api import logger
from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

from ..base import HelpContext, HelpOutput
from ..parts import ImagePart, Part, TextPart


def _apply_settings(ctx: HelpContext) -> Any:
    """把图片模块自己的设置叠加到主题上。"""
    theme = ctx.theme
    if theme is None:
        return None
    changes: dict[str, Any] = {}
    title = str(ctx.setting("title") or "").strip()
    if title:
        changes["title"] = title
    footer = str(ctx.setting("footer") or "")
    if footer != "":
        changes["footer"] = footer
    font_path = str(ctx.setting("font_path") or "").strip()
    if font_path:
        changes["font_path"] = font_path
    if not ctx.setting("show_version", True):
        changes["show_version"] = False
        changes["version_text"] = ""
    return replace(theme, **changes) if changes else theme


def _new_path() -> Path:
    """在主插件缓存目录里分配一张图。"""
    import time
    from uuid import uuid4

    directory = Path(get_astrbot_plugin_data_path()) / "astrbot_plugin_help_page" / "cache"
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"help_{int(time.time() * 1000)}_{uuid4().hex[:6]}.png"


class ImageOutput(HelpOutput):
    """把条目渲染成一张帮助图。"""

    key = "image"
    label = "图片"
    description = "本地 Pillow 合成一张帮助图"
    builtin = True

    async def send(self, ctx: HelpContext) -> list[Part]:
        """渲染帮助图，失败时退回文本。"""
        from ...core.renderer import build_text, render_help_png

        theme = _apply_settings(ctx)
        try:
            path = await render_help_png(
                ctx.groups, theme, _new_path(), ctx.subtitle
            )
        except Exception as exc:  # noqa: BLE001 - 字体/参数异常统一降级
            logger.warning(f"[help_page] 帮助图合成失败，改用文本: {exc}")
            if theme is None:
                return [TextPart(ctx.subtitle)]
            return [
                TextPart(
                    build_text(
                        ctx.groups,
                        ctx.subtitle,
                        theme.show_group_header,
                        theme.feature_mark,
                        theme.version_text,
                        theme.show_version,
                    )
                )
            ]
        return [ImagePart(str(path))]

    async def preview(self, ctx: HelpContext) -> dict[str, Any]:
        """返回预览用的 PNG 字节。"""
        from ...core.renderer import render_help_png_bytes

        theme = _apply_settings(ctx)
        try:
            data = await render_help_png_bytes(ctx.groups, theme, ctx.subtitle)
        except Exception as exc:  # noqa: BLE001 - 参数越界或字体缺失
            logger.error(f"[help_page] 预览合成失败: {exc}")
            return {}
        return {"image_bytes": data}


OUTPUT = ImageOutput()
