"""图片合成输出。"""

from __future__ import annotations

from typing import Any

from astrbot.api import logger

from ..base import HelpContext, HelpOutput
from ..parts import ImagePart, Part, TextPart

_RENDERER: Any = None


def _renderer():
    """延迟导入渲染器，避免第三方模块导入时就吃掉 Pillow。"""
    global _RENDERER
    if _RENDERER is None:
        from ...core.renderer import render_help_png

        _RENDERER = render_help_png
    return _RENDERER


def _new_path() -> Any:
    """在主插件缓存目录里分配一张图。"""
    import time
    from pathlib import Path
    from uuid import uuid4

    from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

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
        subtitle = ctx.subtitle
        try:
            path = await _renderer()(ctx.groups, ctx.theme, _new_path(), subtitle)
        except Exception as exc:  # noqa: BLE001 - 字体/参数异常统一降级
            logger.warning(f"[help_page] 帮助图合成失败，改用文本: {exc}")
            from ...core.renderer import build_text

            return [
                TextPart(
                    build_text(
                        ctx.groups,
                        subtitle,
                        ctx.theme.show_group_header,
                        ctx.theme.feature_mark,
                        ctx.theme.version_text,
                        ctx.theme.show_version,
                    )
                )
            ]
        return [ImagePart(str(path))]

    async def preview(self, ctx: HelpContext) -> dict[str, Any]:
        """返回预览用的 PNG 字节（base64 由主插件拼装）。"""
        from ...core.renderer import render_help_png_bytes

        try:
            data = await render_help_png_bytes(ctx.groups, ctx.theme, ctx.subtitle)
        except Exception as exc:  # noqa: BLE001 - 参数越界或字体缺失
            logger.error(f"[help_page] 预览合成失败: {exc}")
            return {}
        return {"image_bytes": data}


OUTPUT = ImageOutput()
