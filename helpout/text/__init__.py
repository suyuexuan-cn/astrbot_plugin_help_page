"""文字合成输出。"""

from __future__ import annotations

from typing import Any

from ..base import HelpContext, HelpOutput
from ..parts import Part, TextPart


def render(ctx: HelpContext) -> str:
    """手改文本优先，否则按模块设置自动生成。"""
    from ...core.renderer import build_text

    body = str(ctx.setting("body") or "")
    if body.strip():
        return body

    subtitle = str(ctx.setting("subtitle") or "").strip() or ctx.subtitle
    text = build_text(
        ctx.groups,
        subtitle,
        bool(ctx.setting("show_group_header", True)),
        getattr(ctx.theme, "feature_mark", ""),
        ctx.version_text,
        bool(ctx.setting("show_version", True)),
        bool(ctx.setting("show_description", True)),
        bool(ctx.setting("show_alias", True)),
    )
    title = str(ctx.setting("title") or "").strip()
    return f"{title}\n{text}" if title else text


class TextOutput(HelpOutput):
    """把条目输出成可直接复制的纯文本。"""

    key = "text"
    label = "文字"
    description = "纯文本指令列表，方便长按复制"
    builtin = True

    async def send(self, ctx: HelpContext) -> list[Part]:
        """生成整段文本。"""
        return [TextPart(render(ctx))]

    async def preview(self, ctx: HelpContext) -> dict[str, Any]:
        """预览文本自身。"""
        return {"text": render(ctx)}


OUTPUT = TextOutput()
