from __future__ import annotations

import base64
import re
from dataclasses import asdict, replace
from typing import Any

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

from .core.ai import (
    AIUnavailableError,
    describe_candidates,
    polish_entries,
    resolve_provider_id,
)
from .core.buttons import build_button_chain
from .core.help_image import Theme, describe_font_source, theme_schema
from .core.miner import collect_candidates
from .core.renderer import (
    build_groups,
    build_subtitle,
)
from .core.scanner import merge_entries, permission_visible, scan_entries
from .core.store import HelpStore, normalize_state
from .helpout import (
    HelpContext,
    describe,
    discover,
    load_failures,
    resolve_output,
)
from .helpout.sender import dispatch
from .helpout.service import (
    save_settings,
    schema_payload,
    serve_page,
    serve_shared,
)

PLUGIN_NAME = "astrbot_plugin_help_page"

_TEXT_ONLY_TRIGGERS = {"文本", "纯文本", "txt", "text"}
"""「帮助 文本」这类查询强制走纯文本输出，方便直接复制指令。"""

_BUTTON_PLATFORMS = frozenset({"qq_official", "qq_official_webhook"})
"""目前仅 QQ 官方机器人（含 webhook）走可点击按钮，其它平台暂不支持。"""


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
        self.outputs = discover()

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
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/outputs",
            self.api_outputs,
            ["GET"],
            "列出已注册的帮助输出模块",
        )
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/output/config",
            self.api_output_config,
            ["POST"],
            "读写某个输出模块的设置",
        )
        self.context.register_web_api(
            f"/{PLUGIN_NAME}/output/page/<path:asset>",
            self.api_output_page,
            ["GET"],
            "托管输出模块自带的页面与静态资源",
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

        主插件只做三件事：收集条目、挑输出模块、发送结果；
        具体怎么生成由 helpout/ 下的模块负责。
        """
        event.stop_event()

        query = query.strip()
        key = self._output_mode(event)
        if query.lower() in _TEXT_ONLY_TRIGGERS:
            query = ""
            key = "text"

        entries = await self._collect_entries(self.store.state, query, event)
        if not entries:
            yield event.plain_result(
                f"没有找到与「{query}」相关的帮助。"
                if query
                else "当前没有可用的帮助条目。"
            )
            return

        ctx = await self._build_context(entries, query, event)
        output = resolve_output(self.outputs, key)
        if output is None:
            yield event.plain_result("没有可用的帮助输出模块，请检查 helpout/ 目录。")
            return

        try:
            parts = await output.send(ctx)
        except Exception as exc:  # noqa: BLE001 - 第三方输出出错不应让插件崩掉
            self.logger.error(f"输出模块 {output.key} 执行失败: {exc}")
            yield event.plain_result(f"帮助输出失败：{exc}")
            return
        await dispatch(event, parts)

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
                "outputs": describe(self.outputs),
                "output_failures": load_failures(),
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
        """按页面当前配置生成预览：图片与文字一起返回。"""
        payload = await request.json(default={})
        if not isinstance(payload, dict):
            return error_response("请求体必须是 JSON 对象", status_code=400)
        state = normalize_state(payload.get("state") or {})

        entries = await self._collect_entries(state)
        if not entries:
            return error_response("当前没有任何条目可以预览", status_code=400)

        ctx = await self._build_context(entries, "", None, state=state)
        image = ""
        text = ""
        auto_text = ""
        for key in ("image", "both", "text"):
            output = self.outputs.get(key)
            if output is None:
                continue
            try:
                data = await output.preview(ctx)
            except Exception as exc:  # noqa: BLE001 - 预览失败交给页面提示，不整体 500
                self.logger.error(f"预览 {key} 失败: {exc}")
                continue
            raw = data.get("image_bytes")
            if raw and not image:
                image = "data:image/png;base64," + base64.b64encode(raw).decode("ascii")
            if data.get("text") and not text:
                text = str(data["text"])
            if data.get("auto_text") and not auto_text:
                auto_text = str(data["auto_text"])

        if not image and not text:
            return error_response("预览生成失败：所有输出模块都未返回内容", status_code=500)

        return json_response(
            {
                "image": image,
                "bytes": len(image),
                "count": len(entries),
                "groups": len(ctx.groups),
                "subtitle": ctx.subtitle,
                "text": text,
                "auto_text": auto_text or text,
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

    async def _build_context(
        self,
        entries: list[dict[str, Any]],
        query: str = "",
        event: AstrMessageEvent | None = None,
        state: dict[str, Any] | None = None,
    ) -> HelpContext:
        """把条目、主题与页面设置打包成输出模块的上下文。

        Args:
            entries: 已过滤排序的条目。
            query: 聊天里的关键词。
            event: 当前消息事件，预览时为 None。
            state: 页面提交的配置，缺省用已保存的配置。

        Returns:
            交给输出模块的 HelpContext。
        """
        current = state if state is not None else self.store.state
        groups = build_groups(entries, current)
        subtitle = build_subtitle(query, len(entries))
        theme = await self._with_version(
            self.store.appearance(self._appearance_defaults())
        )
        output_state = current.get("output") or {}
        all_settings = output_state.get("settings") or {}
        selected = str(output_state.get("selected") or "").strip()
        settings = all_settings.get(selected) or {}
        return HelpContext(
            entries=entries,
            groups=groups,
            subtitle=subtitle,
            query=query,
            state=current,
            settings=settings if isinstance(settings, dict) else {},
            output_key=selected,
            theme=theme,
            version_text=theme.version_text,
        )

    async def api_outputs(self):
        """列出全部输出模块及其页面地址。"""
        return json_response(
            {
                "outputs": describe(self.outputs),
                "failures": load_failures(),
                "current": self._output_mode(None),
            }
        )

    async def api_output_config(self):
        """读写某个输出模块的 config.json 设置。"""
        payload = await request.json(default={})
        if not isinstance(payload, dict):
            return error_response("请求体必须是 JSON 对象", status_code=400)
        key = str(payload.get("key") or "").strip()
        output = self.outputs.get(key)
        if output is None:
            return error_response("没有这个输出模块", status_code=404)
        if "values" not in payload:
            return json_response(schema_payload(output))
        values = payload.get("values")
        if not isinstance(values, dict):
            return error_response("values 必须是 JSON 对象", status_code=400)
        saved = save_settings(output, values)
        return json_response({"saved": True, "key": key, "values": saved})

    async def api_output_page(self, asset: str = ""):
        """托管输出页面。

        路径形如 `<key>/<文件>`；`shared/<文件>` 指向插件自带的公共页面资源，
        供各输出页面共用同一份设置界面代码。
        """
        parts = (asset or "").split("/", 1)
        key = parts[0]
        rest = parts[1] if len(parts) > 1 else "index.html"
        if key == "shared":
            return await serve_shared(rest)
        output = self.outputs.get(key)
        if output is None:
            return error_response("没有这个输出模块", status_code=404)
        return await serve_page(output, rest)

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
        """决定本次用哪个输出模块。

        `output_mode` 可以是 helpout/ 下任意已注册模块的 key（第三方模块同样可用），
        未注册的值回落到 image。开启「使用可点击按钮」且平台受支持时改用 button。

        Args:
            event: 当前消息事件；None 表示问「配置里选了什么」。

        Returns:
            输出模块的 key。
        """
        page_choice = str(
            (self.store.state.get("output") or {}).get("selected") or ""
        ).strip().lower()
        mode = page_choice or str(
            self.config.get("output_mode") or "image"
        ).strip().lower()
        if mode not in self.outputs:
            mode = "image" if "image" in self.outputs else next(iter(self.outputs), "")
        if not _BUTTONS_SUPPORTED or event is None:
            return mode
        if (
            self.config.get("button_mode", False)
            and str(event.get_platform_name()) in _BUTTON_PLATFORMS
            and "button" in self.outputs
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

    def _build_button_chain(
        self,
        entries: list[dict[str, Any]],
        subtitle: str,
        page: int = 0,
        group: str = "",
    ) -> list[Any] | None:
        """把一页指令排成 ActionRow 键盘（实现见 core.buttons）。"""
        return build_button_chain(entries, self.store.state, subtitle, page, group)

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

def _matches(entry: dict[str, Any], keyword: str) -> bool:
    """判断条目是否命中搜索关键词。"""
    return (
        keyword in entry["command"].lower()
        or keyword in entry["group"].lower()
        or keyword in (entry["description"] or "").lower()
        or any(keyword in alias.lower() for alias in entry["aliases"])
    )
