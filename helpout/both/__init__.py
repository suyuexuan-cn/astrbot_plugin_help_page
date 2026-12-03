"""图片 + 文字输出。"""

from __future__ import annotations

from typing import Any

from ..base import HelpContext, HelpOutput
from ..image import ImageOutput
from ..parts import Part, TextPart
from ..text import TextOutput


class BothOutput(HelpOutput):
    """先发文本再发图，文本失败不影响图片。"""

    key = "both"
    label = "图片文字"
    description = "文本与图片一起发"
    builtin = True

    async def send(self, ctx: HelpContext) -> list[Part]:
        """文本在前、图片在后；图片失败时只剩文本。"""
        parts: list[Part] = []
        try:
            parts.extend(await TextOutput().send(ctx))
        except Exception:  # noqa: BLE001 - 文本失败不应阻断图片
            parts.append(TextPart(ctx.subtitle))
        parts.extend(await ImageOutput().send(ctx))
        return parts

    async def preview(self, ctx: HelpContext) -> dict[str, Any]:
        """同时返回图文预览数据。"""
        data: dict[str, Any] = {}
        data.update(await TextOutput().preview(ctx))
        image = await ImageOutput().preview(ctx)
        if image.get("image_bytes"):
            data["image_bytes"] = image["image_bytes"]
        return data


OUTPUT = BothOutput()
