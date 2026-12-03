"""文字合成输出。"""

from __future__ import annotations

from typing import Any

from ..base import HelpContext, HelpOutput
from ..parts import Part, TextPart


def render(ctx: HelpContext) -> str:
    """手改文本优先，否则按条目自动生成（含可选的标题行）。"""
    from ...core.renderer import build_text

    options = ctx.state.get("text") or {}
    body = str(options.get("body") or "")
    if body.strip():
        return body

    subtitle = str(options.get("subtitle") or "").strip() or ctx.subtitle
    text = build_text(
        ctx.groups,
        subtitle,
        options.get("show_group_header", True),
        ctx.theme.feature_mark,
        ctx.theme.version_text,
        options.get("show_version", True),
        options.get("show_description", True),
        options.get("show_alias", True),
    )
    title = str(options.get("title") or "").strip()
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
