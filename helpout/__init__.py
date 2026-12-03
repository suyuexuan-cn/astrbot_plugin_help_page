"""输出模块注册表：扫描同目录下的子包，自动发现 HelpOutput 实现。

新增一种输出 = 新建 `helpout/<key>/`（__init__.py + 可选 config.json + page/），
重载插件即生效；删掉目录即消失，主程序不需要任何改动。
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

from astrbot.api import logger

from .base import HelpContext, HelpOutput, resolve_output
from .parts import (
    ChainPart,
    FilePart,
    ImagePart,
    Part,
    TextPart,
    VideoPart,
    VoicePart,
)

__all__ = [
    "ChainPart",
    "FilePart",
    "HelpContext",
    "HelpOutput",
    "ImagePart",
    "Part",
    "TextPart",
    "VideoPart",
    "VoicePart",
    "describe",
    "discover",
    "load_failures",
    "resolve_output",
]

BUILTIN_ORDER = ("image", "text", "button")
"""内置输出的展示顺序；第三方输出按目录名排在后面。"""

_load_failures: list[dict[str, str]] = []
"""上一次扫描里加载失败的模块，供插件页提示。"""


def _iter_module_names(package: Any) -> list[str]:
    """列出 helpout 下带 __init__.py 的子目录名。"""
    names: list[str] = []
    directory = getattr(package, "__path__", None)
    if not directory:
        return names
    for child in sorted(Path(directory[0]).iterdir(), key=lambda item: item.name):
        if child.name.startswith("_"):
            continue
        if child.is_dir() and (child / "__init__.py").is_file():
            names.append(child.name)
    return names


def _find_output(module: Any) -> HelpOutput | None:
    """在模块里找出第一份 HelpOutput：优先 OUTPUT 实例，其次子类。"""
    instance = getattr(module, "OUTPUT", None)
    if isinstance(instance, HelpOutput):
        return instance
    for value in vars(module).values():
        if (
            isinstance(value, type)
            and issubclass(value, HelpOutput)
            and value is not HelpOutput
        ):
            try:
                return value()
            except Exception as exc:  # noqa: BLE001 - 第三方实现可能挑构造参数
                logger.warning(f"[help_page] 输出模块 {module.__name__} 实例化失败: {exc}")
                return None
    return None


def discover(package_name: str = __name__) -> dict[str, HelpOutput]:
    """扫描并实例化全部输出模块。

    Args:
        package_name: helpout 包的完整模块名。

    Returns:
        key 到输出实例的映射，内置项按 BUILTIN_ORDER 排序在前。
    """
    _load_failures.clear()
    package = importlib.import_module(package_name)
    found: dict[str, HelpOutput] = {}

    for name in _iter_module_names(package):
        full_name = f"{package_name}.{name}"
        try:
            module = importlib.import_module(full_name)
        except Exception as exc:  # noqa: BLE001 - 单个第三方模块出错不应拖垮插件
            _load_failures.append({"module": full_name, "error": str(exc)})
            logger.warning(f"[help_page] 输出模块 {full_name} 导入失败: {exc}")
            continue

        output = _find_output(module)
        if output is None:
            _load_failures.append({"module": full_name, "error": "未找到 HelpOutput 实现"})
            logger.warning(f"[help_page] 输出模块 {full_name} 里没有 HelpOutput 实现")
            continue
        if not output.key:
            output.key = name
        if not output.label:
            output.label = name
        if output.key in found:
            logger.warning(f"[help_page] 输出 key 重复，已忽略 {full_name}: {output.key}")
            continue
        found[output.key] = output

    ordered: dict[str, HelpOutput] = {}
    for key in BUILTIN_ORDER:
        if key in found:
            ordered[key] = found.pop(key)
    ordered.update(found)
    logger.info(f"[help_page] 已加载帮助输出: {', '.join(ordered) or '无'}")
    return ordered


def describe(outputs: dict[str, HelpOutput]) -> list[dict[str, Any]]:
    """把已注册输出整理成插件页可读的列表。"""
    return [
        {
            "key": item.key,
            "label": item.label,
            "description": item.description,
            "builtin": bool(item.builtin),
            "page": item.page_url(),
            "preview": item.preview_url(),
        }
        for item in outputs.values()
    ]


def load_failures() -> list[dict[str, str]]:
    """返回上一次扫描失败的模块清单。"""
    return list(_load_failures)
