from __future__ import annotations

import base64
import re
import time
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from astrbot.api import AstrBotConfig
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools
from astrbot.api.web import error_response, json_response, request

try:
    from astrbot.api.message_components import ActionRow, At, Button, Plain

    _BUTTONS_SUPPORTED = True
except ImportError:  # 旧版 AstrBot 没有可移植按钮组件，按钮模式自动降级为纯文本
    ActionRow = At = Button = Plain = None  # type: ignore
    _BUTTONS_SUPPORTED = False

from astrbot.core.config.default import VERSION
from astrbot.core.dashboard_assets import get_dashboard_version
from astrbot.core.star.filter.command import CommandFilter
from astrbot.core.star.star_handler import star_handlers_registry
from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

from .core.ai import (
    AIUnavailableError,
    describe_candidates,
    polish_entries,
    resolve_provider_id,
)
from .core.help_image import Theme, describe_font_source, theme_schema
from .core.miner import collect_candidates
from .core.renderer import (
    build_groups,
    build_subtitle,
    build_text,
    render_help_png,
    render_help_png_bytes,
)
from .core.scanner import merge_entries, permission_visible, scan_entries
from .core.store import HelpStore, merge_appearance, normalize_state

PLUGIN_NAME = "astrbot_plugin_help_page"

CACHE_KEEP = 20
"""帮助图缓存目录保留的文件数量。"""

_TEXT_ONLY_TRIGGERS = {"文本", "纯文本", "txt", "text"}
"""「帮助 文本」这类查询强制走纯文本输出，方便直接复制指令。"""

BUTTON_PAGE_SIZE = 12
"""按钮模式每个分组页展示的指令数（3 列 × 4 行，另留一行放导航）。"""

BUTTON_PER_ROW = 3
"""按钮模式每行放几个按钮；3 列比 5 列更不容易挤掉标签。"""

_BUTTON_PLATFORMS = frozenset({
    "qq_official",
    "qq_official_webhook",
    "telegram",
    "lark",
    "dingtalk",
    "discord",
    "slack",
    "line",
    "kook",
    "satori",
    "wecom",
    "wecom_ai_bot",
    "webchat",
    "mattermost",
})
"""支持可移植按钮的平台适配器名（AstrBot 原生 ActionRow/Button 实现）。"""


def _button_handler(func):
    """AstrBot 支持按钮回调时才注册处理器；旧版本直接返回原方法。"""
    register = getattr(filter, "button_action", None)
    if register is None or not _BUTTONS_SUPPORTED:
        return func
    return register()(func)

BUILTIN_HELP_MODULE = "astrbot.builtin_stars.builtin_commands.main"
"""AstrBot 自带 `/help` 所在的模块路径（内置插件 builtin_commands）。"""

BUILTIN_HELP_HANDLER = f"{BUILTIN_HELP_MODULE}_help"
"""AstrBot 自带 `/help` 的 handler 全名。"""

_LEADING_VERSION_MARK = re.compile(r"^[vV]\s*")
"""版本号前面可能自带的 `v`。

AstrBot 本体 VERSION 是 `4.29.1` 这种纯数字，而 `get_dashboard_version()`
读到的前端版本形如 `v4.29.1`。两处都把前缀去掉，拼装时统一只加一个 `v`，
否则会出现 `WebUI vv4.29.1`。
"""


def version_label(raw: Any) -> str:
    """把版本号规整成不带前缀的纯版本号。

    Args:
        raw: 原始版本号，可能是字符串、数字或 None。

    Returns:
        去掉首尾空白与开头 `v` 的版本号；原值为空时返回空串。
    """
    text = str(raw or "").strip()
    return _LEADING_VERSION_MARK.sub("", text).strip()


class HelpPagePlugin(Star):
    """自动扫描插件指令生成帮助页，支持 WebUI 页面编辑与聊天图片输出。"""

    def __init__(self, context: Context, config: AstrBotConfig | None = None):
        super().__init__(context)
        self.config = config or {}
        self.store = HelpStore()
        self._apply_command_names(self.config.get("commands") or [])
        self._version_cache: str | None = None
        self._builtin_help_original: bool | None = None
        self._apply_builtin_help_block()

        self.context.register_web_api(
            f"/{PLUGIN_NAME}/state",
            self.api_get_state,
            ["GET"],
            "获取帮助页数据",
        )
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/state",
            self.api_save_state,
            ["POST"],
            "保存帮助页配置",
        )
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/reset",
            self.api_reset_state,
            ["POST"],
            "重置帮助页配置",
        )
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/preview",
            self.api_preview,
            ["POST"],
            "按当前配置实时合成帮助图预览",
        )
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/ai/polish",
            self.api_ai_polish,
            ["POST"],
            "AI 翻译或润色指令说明",
        )
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/ai/mine",
            self.api_ai_mine,
            ["POST"],
            "AI 挖掘未注册但可直接使用的功能",
        )

    def _apply_command_names(self, names: list) -> None:
        """按配置覆盖本插件指令的主名与别名。

        Args:
            names: 配置中的触发词列表，第一项为主指令名，其余为别名。
        """
        cleaned = [str(name).strip() for name in names if str(name).strip()]
        if not cleaned:
            return
        for handler in star_handlers_registry:
            if handler.handler_module_path != __name__:
                continue
            for filter_ref in handler.event_filters:
                if not isinstance(filter_ref, CommandFilter):
                    continue
                filter_ref.command_name = cleaned[0]
                filter_ref.alias = set(cleaned[1:])
                filter_ref._cmpl_cmd_names = None

    def _apply_builtin_help_block(self) -> None:
        """屏蔽 AstrBot 自带的 `/help`。

        本插件以 priority=1 抢先处理 `/help` 并 stop_event，正常情况已经轮不到
        内置 `/help`；但用户改了 `commands` 配置、或别名没有包含 help 时，
        内置 `/help` 就会露出来。这里直接把内置 handler 的 `enabled` 置为 False，
        与「优先级抢占」形成双保险，并在 terminate() 时恢复原状。

        只处理 `builtin_commands` 里名为 `help` 的那一条，不影响其他内置指令。
        """
        if not self.config.get("block_builtin_help", True):
            return
        for handler in star_handlers_registry:
            if handler.handler_module_path != BUILTIN_HELP_MODULE:
                continue
            if handler.handler_name != "help":
                continue
            self._builtin_help_original = bool(handler.enabled)
            handler.enabled = False
            self.logger.info("已屏蔽 AstrBot 自带 /help，改由本插件接管")
            return

    def _restore_builtin_help(self) -> None:
        """把 `terminate()` 之前屏蔽掉的内置 `/help` 恢复回原状态。"""
        if self._builtin_help_original is None:
            return
        for handler in star_handlers_registry:
            if handler.handler_full_name != BUILTIN_HELP_HANDLER:
                continue
            handler.enabled = self._builtin_help_original
            break
        self._builtin_help_original = None

    async def initialize(self) -> None:
        """插件全部加载完成后再确认一次内置 `/help` 已被屏蔽。

        插件加载顺序并不保证 `builtin_commands` 一定在本插件之前完成注册，
        所以 `__init__` 里没命中时，这里补一次，避免 /help 漏回内置指令。
        """
        if self._builtin_help_original is None:
            self._apply_builtin_help_block()

    async def terminate(self) -> None:
        """插件卸载时恢复被屏蔽的内置 `/help`，避免插件移除后指令永久失效。"""
        self._restore_builtin_help()

    async def _version_text(self) -> str:
        """生成帮助页的版本行文字：`AstrBot v本体版本 · WebUI v前端版本`。

        WebUI 版本可能读不到（未下载前端资源时返回 None），读不到就只显示本体版本；
        结果在插件生命周期内缓存，避免每次出图都去读一次磁盘。

        Returns:
            版本行文字；配置里关掉版本行时返回空串。
        """
        if not self.config.get("show_version", True):
            return ""
        if self._version_cache is not None:
            return self._version_cache

        core = version_label(VERSION)
        text = f"AstrBot v{core}" if core else "AstrBot"
        try:
            dashboard = await get_dashboard_version()
        except Exception as e:  # noqa: BLE001 - 前端资源读取失败不应影响帮助输出
            self.logger.warning(f"读取 WebUI 版本失败，版本行只显示本体版本: {e}")
            dashboard = None
        webui = version_label(dashboard)
        if webui:
            text = f"{text} · WebUI v{webui}"
        self._version_cache = text
        return text

    async def _with_version(self, theme: Theme) -> Theme:
        """给主题注入版本行文字。

        版本号是运行时信息，不写进配置文件，只在出图/预览前临时替换到 Theme 上。

        Args:
            theme: 已合并外观配置的主题。

        Returns:
            带版本行文字的主题副本。
        """
        return replace(theme, version_text=await self._version_text())

    # ------------------------------------------------------------------ 聊天指令

    @filter.command("帮助", alias={"help", "菜单"}, priority=1)
    async def help_command(self, event: AstrMessageEvent, query: str = ""):
        """查看插件功能帮助，发送「帮助 关键词」可按插件名或指令筛选。

        输出形式由配置项 `output_mode` 决定：图片、纯文本或两者都发；
        发送「帮助 文本」可临时只看纯文本，方便直接复制指令。
        """
        event.stop_event()

        query = query.strip()
        mode = self._output_mode(event)
        if query.lower() in _TEXT_ONLY_TRIGGERS:
            query = ""
            mode = "text"

        entries = await self._collect_entries(self.store.state, query, event)
        if not entries:
            yield event.plain_result(
                f"没有找到与「{query}」相关的帮助。"
                if query
                else "当前没有可用的帮助条目。"
            )
            return

        groups = build_groups(entries, self.store.state)
        subtitle = build_subtitle(query, len(entries))
        theme = await self._with_version(
            self.store.appearance(self._appearance_defaults())
        )
        text_options = self.store.state.get("text") or {}
        text_subtitle = str(text_options.get("subtitle") or "").strip() or subtitle
        text_output = self._render_text(
            groups,
            text_subtitle,
            text_options,
            theme.feature_mark,
            theme.version_text,
        )

        if mode == "text":
            yield event.plain_result(text_output)
            return
        if mode == "button":
            chain = self._build_button_chain(
                self._button_entries(entries), text_subtitle, 0
            )
            if chain is None:
                yield event.plain_result(text_output)
            else:
                yield event.chain_result(chain)
            return
        if mode == "both":
            # 文本先直发：两次 yield 会被其它插件的 stop_event 截断，图片就发不出去
            try:
                await event.send(event.plain_result(text_output))
            except Exception as e:  # noqa: BLE001 - 文本发送失败不应阻断帮助图
                self.logger.warning(f"帮助文本发送失败: {e}")

        try:
            path = await render_help_png(
                groups,
                theme,
                self._new_image_path(),
                subtitle,
            )
        except Exception as e:  # noqa: BLE001 - 合成可能因字体/参数异常失败，统一降级为文本
            self.logger.warning(f"帮助图合成失败，改用文本输出: {e}")
            if mode != "both":
                yield event.plain_result(text_output)
            return
        yield event.image_result(str(path))

    # ------------------------------------------------------------------ 按钮回调

    @_button_handler
    async def help_button(self, event: AstrMessageEvent):
        """帮助按钮回调：点击指令直接执行，点击翻页则重发新一页按钮。"""
        interaction = event.get_button_interaction()
        if interaction is None:
            return
        action_id = str(interaction.action_id or "")
        if not action_id.startswith("help_page:"):
            return
        data = interaction.data if isinstance(interaction.data, dict) else {}
        command = str(data.get("command") or "").strip()
        if command:
            if not await self._dispatch_button_command(
                event, str(data.get("key") or ""), command
            ):
                yield event.plain_result("这条指令已经不存在了，请重新发送「帮助」。")
            return

        try:
            page = int(data.get("p") or 0)
        except (TypeError, ValueError):
            page = 0
        entries = self._button_entries(
            await self._collect_entries(self.store.state, "", event)
        )
        text_options = self.store.state.get("text") or {}
        text_subtitle = (
            str(text_options.get("subtitle") or "").strip()
            or build_subtitle("", len(entries))
        )
        chain = self._build_button_chain(
            entries, text_subtitle, page, str(data.get("g") or "")
        )
        if chain is not None:
            yield event.chain_result(chain)

    # ------------------------------------------------------------------ 插件页 API

    async def api_get_state(self):
        """返回插件页所需的扫描结果、手动配置与外观面板描述。"""
        defaults = self._appearance_defaults()
        ignored = self._ignored_plugins()
        return json_response(
            {
                "scanned": await scan_entries(ignored, self._include_builtin()),
                "state": self.store.state,
                "schema": theme_schema(),
                "appearance": asdict(self.store.appearance(defaults)),
                "appearance_base": defaults,
                "font": describe_font_source(str(self.config.get("font_path") or "")),
                "options": {
                    "ignored_plugins": sorted(ignored),
                    "filter_by_permission": bool(
                        self.config.get("filter_by_permission", True)
                    ),
                    "ai_provider": str(self.config.get("ai_provider") or ""),
                    "show_builtin_commands": self._include_builtin(),
                    "block_builtin_help": bool(
                        self.config.get("block_builtin_help", True)
                    ),
                    "show_version": bool(self.config.get("show_version", True)),
                    "version": await self._version_text(),
                },
            }
        )

    async def api_save_state(self):
        """保存插件页提交的完整手动配置。"""
        payload = await request.json(default={})
        if not isinstance(payload, dict):
            return error_response("请求体必须是 JSON 对象", status_code=400)
        self.store.save(payload)
        return json_response({"saved": True, "state": self.store.state})

    async def api_reset_state(self):
        """清空全部手动配置，恢复为自动扫描结果。"""
        self.store.reset()
        return json_response({"saved": True, "state": self.store.state})

    async def api_preview(self):
        """按页面当前（可能未保存的）配置实时合成一张帮助图。"""
        payload = await request.json(default={})
        if not isinstance(payload, dict):
            return error_response("请求体必须是 JSON 对象", status_code=400)
        state = normalize_state(payload.get("state") or {})

        entries = await self._collect_entries(state)
        if not entries:
            return error_response("当前没有任何条目可以预览", status_code=400)

        groups = build_groups(entries, state)
        subtitle = build_subtitle("", len(entries))
        appearance = await self._with_version(
            merge_appearance(self._appearance_defaults(), state.get("appearance"))
        )
        try:
            data = await render_help_png_bytes(groups, appearance, subtitle)
        except Exception as e:  # noqa: BLE001 - 参数越界或字体缺失都可能抛错，统一回给页面
            self.logger.error(f"预览合成失败: {e}")
            return error_response(f"预览合成失败：{e}", status_code=500)

        text_options = state.get("text") or {}
        text_subtitle = str(text_options.get("subtitle") or "").strip() or subtitle
        auto_text = self._render_text(
            groups,
            text_subtitle,
            {key: value for key, value in text_options.items() if key != "body"},
            appearance.feature_mark,
            appearance.version_text,
        )
        body = str(text_options.get("body") or "")
        text = body if body.strip() else auto_text
        return json_response(
            {
                "image": "data:image/png;base64,"
                + base64.b64encode(data).decode("ascii"),
                "bytes": len(data),
                "count": len(entries),
                "groups": len(groups),
                "subtitle": subtitle,
                "text": text,
                "auto_text": auto_text,
            }
        )

    async def api_ai_polish(self):
        """把选中条目的说明翻译成中文或润色。"""
        payload = await request.json(default={})
        if not isinstance(payload, dict):
            return error_response("请求体必须是 JSON 对象", status_code=400)

        mode = str(payload.get("mode") or "translate").strip()
        if mode not in {"translate", "polish"}:
            return error_response("mode 只能是 translate 或 polish", status_code=400)

        items: list[dict[str, str]] = []
        for raw in payload.get("items") or []:
            if not isinstance(raw, dict):
                continue
            key = str(raw.get("key") or "").strip()
            if not key:
                continue
            items.append(
                {
                    "key": key,
                    "command": str(raw.get("command") or ""),
                    "description": str(raw.get("description") or ""),
                }
            )
        if not items:
            return error_response("没有需要处理的条目", status_code=400)

        try:
            provider_id = await resolve_provider_id(self.context, self._ai_provider())
            result = await polish_entries(self.context, provider_id, items, mode)
        except AIUnavailableError as e:
            return error_response(str(e), status_code=503)
        except Exception as e:  # noqa: BLE001 - 模型调用失败原因多样，回给页面提示即可
            self.logger.error(f"AI 文案处理失败: {e}")
            return error_response(f"AI 处理失败：{e}", status_code=502)

        return json_response(
            {"items": result, "count": len(result), "model": provider_id}
        )

    async def api_ai_mine(self):
        """挖掘未注册成指令、但能直接响应用户消息的功能。"""
        payload = await request.json(default={})
        if not isinstance(payload, dict):
            return error_response("请求体必须是 JSON 对象", status_code=400)

        ignored = self._ignored_plugins()
        registered = {
            entry["key"]
            for entry in await scan_entries(ignored, self._include_builtin())
        }
        candidates, truncated = collect_candidates(registered, ignored)
        if not candidates:
            return json_response(
                {
                    "candidates": [],
                    "scanned": 0,
                    "truncated": False,
                    "reason": "no_candidates",
                    "message": "没有扫到未注册的消息处理函数，已装插件里可能确实没有这类功能",
                }
            )

        # 已否决过的候选不再重复推给用户，避免每次挖掘都被同一批噪声淹没
        dismissed = {
            str(item.get("id") or "")
            for item in self.store.state.get("dismissed") or []
            if isinstance(item, dict)
        }
        candidates = [item for item in candidates if item["id"] not in dismissed]
        if not candidates:
            return json_response(
                {
                    "candidates": [],
                    "scanned": 0,
                    "truncated": truncated,
                    "reason": "all_dismissed",
                    "message": "本次扫到的候选都在废弃堆里；想重新确认请到废弃堆逐条恢复",
                }
            )

        try:
            provider_id = await resolve_provider_id(self.context, self._ai_provider())
            results = await describe_candidates(self.context, provider_id, candidates)
        except AIUnavailableError as e:
            return error_response(str(e), status_code=503)
        except Exception as e:  # noqa: BLE001 - 模型调用失败原因多样，回给页面提示即可
            self.logger.error(f"AI 挖掘失败: {e}")
            return error_response(f"AI 挖掘失败：{e}", status_code=502)

        # 结果为空说明模型完全没给出可用内容。这里必须报错而不是回空列表，
        # 否则页面会把上一次辛苦挖到的结果覆盖成空。
        if not results:
            return error_response(
                "AI 没有返回可用的挖掘结果，请检查模型是否可用后重试；上次的结果已保留",
                status_code=502,
            )

        return json_response(
            {
                "candidates": results,
                "scanned": len(candidates),
                "truncated": truncated,
                "model": provider_id,
                "reason": "",
                "message": "",
            }
        )

    # ------------------------------------------------------------------ 内部工具

    def _ignored_plugins(self) -> set[str]:
        """插件黑名单：名单内的插件不参与帮助图扫描，也不参与 AI 挖掘。

        本插件始终排除，避免扫描到自己的帮助指令。
        """
        names = {
            str(name).strip()
            for name in (self.config.get("ignored_plugins") or [])
            if str(name).strip()
        }
        names.add(PLUGIN_NAME)
        return names

    def _ai_provider(self) -> str:
        """插件配置中指定的文案处理模型 ID，空表示使用默认模型。"""
        return str(self.config.get("ai_provider") or "").strip()

    def _include_builtin(self) -> bool:
        """是否把 AstrBot 自带指令纳入帮助图。

        为 True 时内置插件 `builtin_commands` 会覆盖 `ignored_plugins` 里的同名项，
        否则现网配置里默认就带着它，内置指令永远进不了帮助。
        """
        return bool(self.config.get("show_builtin_commands", True))

    def _output_mode(self, event: AstrMessageEvent | None = None) -> str:
        """帮助输出方式：image / both / text；按钮由「使用可点击按钮」单独控制。

        开关打开且当前平台在支持名单里时走按钮模式；旧配置里的
        button_for_qq_official 仍按 QQ 官方平台兼容处理。
        """
        mode = str(self.config.get("output_mode") or "image").strip().lower()
        if mode not in {"image", "both", "text"}:
            mode = "image"
        if not _BUTTONS_SUPPORTED or event is None:
            return mode
        platform_name = str(event.get_platform_name())
        if self.config.get("button_mode", False) and platform_name in _BUTTON_PLATFORMS:
            return "button"
        if (
            self.config.get("button_for_qq_official", False)
            and platform_name.startswith("qq_official")
        ):
            return "button"
        return mode

    def _appearance_defaults(self) -> dict[str, Any]:
        """插件配置项提供的兜底外观，插件页未覆盖时生效。"""
        defaults: dict[str, Any] = {}
        for key, value in (
            ("title", self.config.get("image_title")),
            ("footer", self.config.get("image_footer")),
            ("font_path", self.config.get("font_path")),
        ):
            text = str(value or "").strip()
            if text:
                defaults[key] = text
        return defaults

    async def _collect_entries(
        self,
        state: dict[str, Any],
        keyword: str = "",
        event: AstrMessageEvent | None = None,
    ) -> list[dict[str, Any]]:
        """把扫描结果与手动配置合并成最终条目，并按需过滤。

        Args:
            state: 手动配置。
            keyword: 聊天指令里的关键词，空表示不过滤。
            event: 传入时按发送者权限过滤；插件页预览不传，始终看到全部条目。

        Returns:
            最终条目列表。
        """
        entries = merge_entries(
            await scan_entries(self._ignored_plugins(), self._include_builtin()),
            state,
        )
        if event is not None and self.config.get("filter_by_permission", True):
            entries = [e for e in entries if permission_visible(e["permission"], event)]

        keyword = keyword.strip().lower()
        if keyword:
            entries = [e for e in entries if _matches(e, keyword)]
        return entries

    def _button_entries(self, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """筛出可点击执行的条目：必须是真实注册、不带子指令的普通命令。"""
        result: list[dict[str, Any]] = []
        for entry in entries:
            if entry.get("kind") != "command" or entry.get("is_group"):
                continue
            if not str(entry.get("command") or "").strip():
                continue
            if self._command_for_handler(str(entry.get("key") or "")):
                result.append(entry)
        return result

    @staticmethod
    def _command_for_handler(handler_full_name: str) -> str:
        """取出某个 handler 真正注册的指令名；找不到返回空串。"""
        handler = star_handlers_registry.get_handler_by_full_name(handler_full_name)
        if handler is None or handler.handler_module_path == __name__:
            return ""
        for filter_ref in handler.event_filters:
            if isinstance(filter_ref, CommandFilter):
                return str(filter_ref.command_name or "").strip()
        return ""

    @staticmethod
    def _command_by_display_name(command: str) -> str:
        """按帮助里显示的指令名反查真实指令名（用户可能改过显示名）。"""
        for handler in star_handlers_registry:
            if handler.handler_module_path == __name__:
                continue
            for filter_ref in handler.event_filters:
                if not isinstance(filter_ref, CommandFilter):
                    continue
                if command in {filter_ref.command_name, *filter_ref.alias}:
                    return str(filter_ref.command_name or "")
        return ""

    @staticmethod
    def _render_text(
        groups: list[dict[str, Any]],
        subtitle: str,
        options: dict[str, Any],
        feature_mark: str,
        version_text: str,
    ) -> str:
        """文字输出：页内自由编辑过就直接用它，否则按条目自动生成。"""
        body = str(options.get("body") or "")
        if body.strip():
            return body
        text = build_text(
            groups,
            subtitle,
            options.get("show_group_header", True),
            feature_mark,
            version_text,
            options.get("show_version", True),
            options.get("show_description", True),
            options.get("show_alias", True),
        )
        title = str(options.get("title") or "").strip()
        return f"{title}\n{text}" if title else text

    def _button_options(self) -> dict[str, Any]:
        """按钮菜单的页内设置：分组首页、每页条数、每行按钮数、提示文字。"""
        raw = self.store.state.get("button") or {}
        per_row = 3
        page_size = BUTTON_PAGE_SIZE
        try:
            per_row = max(1, min(5, int(raw.get("per_row") or per_row)))
        except (TypeError, ValueError):
            pass
        try:
            page_size = max(1, min(20, int(raw.get("page_size") or page_size)))
        except (TypeError, ValueError):
            pass
        page_size = min(page_size, per_row * 4)
        mode = str(raw.get("mode") or "")
        if mode not in {"group", "flat", "first_char"}:
            mode = "flat" if raw.get("group_first") is False else "group"
        nav = str(raw.get("nav") or "")
        if nav not in {"step", "edges", "numbers"}:
            nav = "step"
        return {
            "group_first": mode != "flat",
            "mode": mode,
            "nav": nav,
            "per_row": per_row,
            "page_size": page_size,
            "hint": str(raw.get("hint") or "").strip()
            or "点击下方按钮直接执行指令。",
        }

    @staticmethod
    def _button_label(entry: dict[str, Any]) -> str:
        """按钮文字直接用插件页「指令」里设置的显示名；太长请在页内改短。"""
        return str(entry.get("command") or "").strip()

    @staticmethod
    def _button_groups(
        entries: list[dict[str, Any]], mode: str = "group"
    ) -> list[str]:
        """按条目顺序收集分组键：group=帮助分组，first_char=指令首字。"""
        names: list[str] = []
        for entry in entries:
            name = _button_bucket(entry, mode)
            if name not in names:
                names.append(name)
        return names

    def _nav_buttons(
        self,
        options: dict[str, Any],
        page: int,
        pages: int,
        group: str,
        back: bool,
    ) -> list[Any]:
        """翻页按钮：step=上/下页，edges=首页末页+上下，numbers=页码。"""
        nav: list[Any] = []
        if back:
            nav.append(
                Button(
                    id="help_page:nav:back",
                    label="返回",
                    action=Button.CallbackAction(data={"g": ""}),
                )
            )
        nav_style = options["nav"]
        if nav_style == "numbers":
            capacity = 5 - (1 if back else 0)
            start = max(0, min(page - capacity // 2, pages - capacity))
            end = min(pages, start + capacity)
            for index in range(start, end):
                nav.append(
                    Button(
                        id=f"help_page:page:{index}",
                        label=str(index + 1),
                        action=Button.CallbackAction(data={"g": group, "p": index}),
                        style=(
                            Button.Style.PRIMARY
                            if index == page
                            else Button.Style.DEFAULT
                        ),
                    )
                )
            return nav
        if nav_style == "edges":
            if page > 0:
                nav.append(
                    Button(
                        id="help_page:nav:first",
                        label="首页",
                        action=Button.CallbackAction(data={"g": group, "p": 0}),
                    )
                )
                nav.append(
                    Button(
                        id="help_page:nav:prev",
                        label="上一页",
                        action=Button.CallbackAction(data={"g": group, "p": page - 1}),
                        style=Button.Style.PRIMARY,
                    )
                )
            if page < pages - 1:
                nav.append(
                    Button(
                        id="help_page:nav:next",
                        label="下一页",
                        action=Button.CallbackAction(data={"g": group, "p": page + 1}),
                        style=Button.Style.PRIMARY,
                    )
                )
                nav.append(
                    Button(
                        id="help_page:nav:last",
                        label="末页",
                        action=Button.CallbackAction(data={"g": group, "p": pages - 1}),
                    )
                )
            return nav
        if page > 0:
            nav.append(
                Button(
                    id="help_page:nav:prev",
                    label="上一页",
                    action=Button.CallbackAction(data={"g": group, "p": page - 1}),
                    style=Button.Style.PRIMARY,
                )
            )
        if page < pages - 1:
            nav.append(
                Button(
                    id="help_page:nav:next",
                    label="下一页",
                    action=Button.CallbackAction(data={"g": group, "p": page + 1}),
                    style=Button.Style.PRIMARY,
                )
            )
        return nav

    def _build_group_chain(
        self,
        names: list[str],
        subtitle: str,
        page: int,
    ) -> list[Any] | None:
        """分组索引页：每个分组一个按钮，点进去看该组指令。"""
        if not _BUTTONS_SUPPORTED or not names:
            return None
        options = self._button_options()
        page_size = options["page_size"]
        pages = max(1, (len(names) + page_size - 1) // page_size)
        page = max(0, min(page, pages - 1))
        start = page * page_size
        chunk = names[start : start + page_size]

        rows: list[Any] = []
        for offset in range(0, len(chunk), options["per_row"]):
            buttons = [
                Button(
                    id=f"help_page:group:{start + offset + i}",
                    label=name,
                    action=Button.CallbackAction(data={"g": name}),
                )
                for i, name in enumerate(chunk[offset : offset + options["per_row"]])
            ]
            if buttons:
                rows.append(
                    ActionRow(
                        buttons=buttons,
                        fallback_text="当前平台不支持按钮，请发送「帮助 文本」查看可复制的指令列表",
                    )
                )
        if not rows:
            return None

        nav = self._nav_buttons(options, page, pages, "", False)
        if nav:
            rows.append(ActionRow(buttons=nav))

        header = str(subtitle or "").strip()
        if pages > 1:
            header = f"{header} · 选择分组（第 {page + 1}/{pages} 页）"
        else:
            header = f"{header} · 选择分组"
        return [Plain(f"{header}\n{options['hint']}"), *rows]

    def _build_button_chain(
        self,
        entries: list[dict[str, Any]],
        subtitle: str,
        page: int = 0,
        group: str = "",
    ) -> list[Any] | None:
        """把一页指令排成 ActionRow 键盘；只有一个分组时直接进指令页。"""
        if not _BUTTONS_SUPPORTED or not entries:
            return None
        options = self._button_options()
        mode = options["mode"]
        names = self._button_groups(entries, mode)
        page_size = options["page_size"]
        per_row = options["per_row"]

        if mode != "flat":
            if not group:
                if len(names) > 1:
                    return self._build_group_chain(names, subtitle, page)
                group = names[0]
            group_entries = [
                entry for entry in entries if _button_bucket(entry, mode) == group
            ]
        else:
            group = ""
            group_entries = entries

        pages = max(1, (len(group_entries) + page_size - 1) // page_size)
        page = max(0, min(page, pages - 1))
        start = page * page_size
        chunk = group_entries[start : start + page_size]

        rows: list[Any] = []
        for offset in range(0, len(chunk), per_row):
            buttons = []
            for index, entry in enumerate(chunk[offset : offset + per_row], start + offset):
                command = str(entry.get("command") or "").strip()
                if not command:
                    continue
                buttons.append(
                    Button(
                        id=f"help_page:run:{index}",
                        label=self._button_label(entry),
                        action=Button.CallbackAction(
                            data={
                                "key": str(entry.get("key") or ""),
                                "command": command,
                            }
                        ),
                    )
                )
            if buttons:
                rows.append(
                    ActionRow(
                        buttons=buttons,
                        fallback_text="当前平台不支持按钮，请发送「帮助 文本」查看可复制的指令列表",
                    )
                )
        if not rows:
            return None

        back = mode != "flat" and len(names) > 1
        nav = self._nav_buttons(options, page, pages, group, back)
        if nav:
            rows.append(ActionRow(buttons=nav))

        header = str(subtitle or "").strip()
        if group:
            header = f"{header} · {group}"
        if pages > 1:
            header = f"{header}（第 {page + 1}/{pages} 页）"
        return [Plain(f"{header}\n{options['hint']}"), *rows]

    async def _dispatch_button_command(
        self, event: AstrMessageEvent, key: str, command: str
    ) -> bool:
        """把按钮点击还原成「用户发送了该指令」，交回 AstrBot 管道执行。"""
        target = self._command_for_handler(key)
        if not target:
            target = self._command_by_display_name(command)
        if not target:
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
                message=[At(qq=event.get_self_id()), Plain(target)],
                message_str=target,
                raw_message=event.message_obj.raw_message,
                group_id=event.message_obj.group_id or "",
            )
            await StarTools.create_event(abm, platform=event.get_platform_id())
        except Exception as e:  # noqa: BLE001 - 平台/版本差异不应让插件崩掉
            self.logger.warning(f"按钮指令重放失败: {e}")
            return False
        return True

    def _new_image_path(self) -> Path:
        """为本次帮助图分配一个缓存文件路径，并清理过期文件。"""
        directory = Path(get_astrbot_plugin_data_path()) / PLUGIN_NAME / "cache"
        directory.mkdir(parents=True, exist_ok=True)
        self._prune_cache(directory)
        return directory / f"help_{int(time.time() * 1000)}_{uuid4().hex[:6]}.png"

    @staticmethod
    def _prune_cache(directory: Path, keep: int = CACHE_KEEP) -> None:
        """只保留最近生成的若干张帮助图，避免缓存目录无限增长。"""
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


def _button_bucket(entry: dict[str, Any], mode: str) -> str:
    """按钮分组键：group 用帮助分组，first_char 用指令首字（数字归 #）。"""
    if mode != "first_char":
        return str(entry.get("group") or "其他")
    command = str(entry.get("command") or "").strip()
    if not command:
        return "#"
    first = command[0]
    if first.isdigit():
        return "#"
    if first.isascii() and first.isalpha():
        return first.upper()
    return first


def _matches(entry: dict[str, Any], keyword: str) -> bool:
    """判断条目是否命中搜索关键词。"""
    return (
        keyword in entry["command"].lower()
        or keyword in entry["group"].lower()
        or keyword in (entry["description"] or "").lower()
        or any(keyword in alias.lower() for alias in entry["aliases"])
    )
