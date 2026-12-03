"""图片输出的渲染实现：条目 → Pillow 帮助图。"""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

from ...core.engine import FEATURE_MARK, Theme, entry_mark, is_feature
from ...core.engine import render_help_bytes as _render_bytes
from ...core.engine import render_help_image as _render_image

CACHE_KEEP = 20
"""帮助图缓存目录保留的文件数量。"""


def cache_dir() -> Path:
    """帮助图缓存目录。"""
    directory = Path(get_astrbot_plugin_data_path()) / "astrbot_plugin_help_page" / "cache"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def new_image_path() -> Path:
    """分配一个缓存文件路径，并顺手清理过期文件。"""
    directory = cache_dir()
    prune_cache(directory)
    return directory / f"help_{int(time.time() * 1000)}_{uuid4().hex[:6]}.png"


def prune_cache(directory: Path, keep: int = CACHE_KEEP) -> None:
    """只保留最近生成的若干张，避免目录无限增长。"""
    try:
        files = sorted(
            directory.glob("help_*.png"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
    except OSError:
        return
    for stale in files[keep:]:
        try:
            stale.unlink()
        except OSError:
            pass


def resolve_theme(appearance: Theme | dict[str, Any], subtitle: str | None = None) -> Theme:
    """把外观配置规整成 Theme，并在需要时覆盖副标题。"""
    theme = appearance if isinstance(appearance, Theme) else Theme.from_dict(appearance)
    if subtitle and not theme.subtitle:
        return replace(theme, subtitle=subtitle)
    return theme


async def render_png(
    groups: list[dict[str, Any]],
    appearance: Theme | dict[str, Any],
    out_path: str | Path,
    subtitle: str | None = None,
) -> Path:
    """合成帮助图并落盘。"""
    theme = resolve_theme(appearance, subtitle)
    return await asyncio.to_thread(_render_image, groups, theme, out_path)


async def render_png_bytes(
    groups: list[dict[str, Any]],
    appearance: Theme | dict[str, Any],
    subtitle: str | None = None,
) -> bytes:
    """合成帮助图并直接返回字节，供插件页预览。"""
    theme = resolve_theme(appearance, subtitle)
    return await asyncio.to_thread(_render_bytes, groups, theme)


def build_text(
    groups: list[dict[str, Any]],
    subtitle: str,
    show_group_header: bool = True,
    feature_mark: str = FEATURE_MARK,
    version_text: str = "",
    show_version: bool = True,
    show_description: bool = True,
    show_alias: bool = True,
) -> str:
    """图片合成失败时的文本兜底。"""
    lines = [subtitle]
    if show_version and version_text.strip():
        lines.append(version_text.strip())
    blocks = (
        [(str(g.get("name") or "其他"), g["entries"]) for g in groups]
        if show_group_header
        else [("", [e for g in groups for e in g["entries"]])]
    )
    for name, entries in blocks:
        if not entries:
            continue
        lines.append("")
        if name:
            lines.append(f"【{name}】")
        for entry in entries:
            aliases = (
                " ".join(f"[{a}]" for a in entry["aliases"]) if show_alias else ""
            )
            head = str(entry["command"]) if is_feature(entry) else f"/{entry['command']}"
            mark = entry_mark(entry, feature_mark)
            if mark:
                head = f"{head}  {mark}"
            lines.append(f"{head} {aliases}".rstrip())
            if show_description and entry["description"]:
                lines.append(f"  {entry['description']}")
    return "\n".join(lines)
