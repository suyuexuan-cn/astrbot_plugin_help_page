"""图片合成输出：本地 Pillow 渲染帮助图。"""

from __future__ import annotations

import json
from dataclasses import fields, replace
from functools import lru_cache
from pathlib import Path
from typing import Any

from astrbot.api import logger

from ...core.engine import PALETTES
from ..service import TOUCHED_KEY
from ..base import HelpContext, HelpOutput
from ..parts import ImagePart, Part, TextPart
from .render import build_text, new_image_path, render_png, render_png_bytes

APPEARANCE_FIELDS = (
    "width",
    "padding",
    "gap",
    "bg_top",
    "bg_bottom",
    "title_size",
    "title_color",
    "subtitle_size",
    "subtitle_color",
    "version_size",
    "version_color",
    "show_group_header",
    "group_size",
    "group_color",
    "group_desc_size",
    "group_desc_color",
    "group_marker",
    "group_marker_width",
    "group_gap_top",
    "group_gap_bottom",
    "columns",
    "card_gap",
    "card_pad_x",
    "card_pad_y",
    "card_radius",
    "card_bg",
    "card_border",
    "card_shadow_color",
    "card_shadow",
    "cmd_size",
    "cmd_color",
    "cmd_accent",
    "desc_size",
    "desc_color",
    "desc_max_lines",
    "line_gap",
    "footer_size",
    "footer_color",
    "footer_gap_top",
)
"""这些设置项直接对应 Theme 字段。"""


@lru_cache(maxsize=1)
def _field_defaults() -> dict[str, Any]:
    """读本模块 config.json 的字段默认值，用于判断某字段是否被用户改过。

    `load_settings()` 会把这些默认值填满整个 settings，光看 settings 分不出
    「用户填了默认值」和「系统补的默认值」，所以直接把默认值表拿出来比。
    """
    path = Path(__file__).parent / "config.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    fields = raw.get("fields") if isinstance(raw, dict) else None
    if not isinstance(fields, list):
        return {}
    return {
        str(field["name"]): field.get("default")
        for field in fields
        if isinstance(field, dict) and field.get("name")
    }


def _default_of(name: str) -> Any:
    """某个字段在 config.json 里的默认值。"""
    return _field_defaults().get(name)



def _apply_settings(ctx: HelpContext) -> Any:
    """把图片模块自己的设置叠加到主题上。"""
    theme = ctx.theme
    if theme is None:
        return None
    changes: dict[str, Any] = {}

    # 配色方案铺底；下面只让「用户显式改过」的字段覆盖它。
    palette_key = str(ctx.setting("palette") or "").strip()
    palette_colors = PALETTES[palette_key].colors if palette_key in PALETTES else {}
    changes.update(palette_colors)

    raw_touched = ctx.settings.get(TOUCHED_KEY)
    touched = (
        {str(item) for item in raw_touched}
        if isinstance(raw_touched, list)
        else None
    )

    for name in APPEARANCE_FIELDS:
        value = ctx.settings.get(name)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        # 只有「用户亲手改过」的字段才覆盖方案色。
        # 判据优先用前端记下的 _touched，而不是比较值：load_settings() 会把每个
        # 字段填成 config.json 的默认值，而用户完全可能主动挑一个恰好等于默认值
        # 的颜色，只比值会把这种选择误清掉。
        # 老配置没有 _touched 时退回按值比较，行为与之前一致。
        if name in palette_colors:
            if touched is not None:
                if name not in touched:
                    continue
            elif value == _default_of(name):
                continue
        changes[name] = value

    title = str(ctx.setting("title") or "").strip()
    if title:
        changes["title"] = title
    footer = ctx.setting("footer")
    if footer is not None and str(footer) != "":
        changes["footer"] = str(footer)
    font_path = str(ctx.setting("font_path") or "").strip()
    if font_path:
        changes["font_path"] = font_path
    if not ctx.setting("show_version", True):
        changes["show_version"] = False
        changes["version_text"] = ""

    # config.json 里多了 Theme 没有的键时忽略，避免 replace 抛错
    valid = {f.name for f in fields(theme)}
    changes = {k: v for k, v in changes.items() if k in valid}
    return replace(theme, **changes) if changes else theme


class ImageOutput(HelpOutput):
    """把条目渲染成一张帮助图。"""

    key = "image"
    label = "图片"
    description = "本地 Pillow 合成一张帮助图"
    builtin = True

    async def send(self, ctx: HelpContext) -> list[Part]:
        """渲染帮助图；合成失败时退回文本。"""
        theme = _apply_settings(ctx)
        try:
            path = await render_png(ctx.groups, theme, new_image_path(), ctx.subtitle)
        except Exception as exc:  # noqa: BLE001 - 字体/参数异常统一降级
            logger.warning(f"[help_page] 帮助图合成失败，改用文本: {exc}")
            return [
                TextPart(
                    build_text(
                        ctx.groups,
                        ctx.subtitle,
                        getattr(theme, "show_group_header", True),
                        getattr(theme, "feature_mark", ""),
                        ctx.version_text,
                        getattr(theme, "show_version", True),
                    )
                )
            ]
        return [ImagePart(str(path))]

    async def preview(self, ctx: HelpContext) -> dict[str, Any]:
        """返回预览用的 PNG 字节。"""
        theme = _apply_settings(ctx)
        try:
            data = await render_png_bytes(ctx.groups, theme, ctx.subtitle)
        except Exception as exc:  # noqa: BLE001 - 参数越界或字体缺失
            logger.error(f"[help_page] 预览合成失败: {exc}")
            return {}
        return {"image_bytes": data}


OUTPUT = ImageOutput()
