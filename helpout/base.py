"""输出模块的基类与运行上下文。

开发者只需在 `helpout/<key>/` 下提供：
- `__init__.py`：继承 HelpOutput 的类（或模块级 OUTPUT 实例）
- `config.json`：声明该输出有哪些设置项（由主插件统一渲染与存取）
- `page/index.html`：给用户用的页面（由主插件托管并通过 Web API 暴露）

主插件负责条目收集、设置存取、页面服务与消息发送；模块只负责生成 Part。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .parts import Part

PLUGIN_NAME = "astrbot_plugin_help_page"
"""主插件名，页面 URL 拼装用。"""


@dataclass
class HelpContext:
    """一次帮助输出所需的全部数据与钩子。"""

    entries: list[dict[str, Any]] = field(default_factory=list)
    """标准条目数据，字段见 README「条目数据格式」。"""

    groups: list[dict[str, Any]] = field(default_factory=list)
    """按分组折叠后的结构：[{name, description, entries}]。"""

    subtitle: str = ""
    """自动统计的副标题，例如「共 22 条指令」。"""

    query: str = ""
    """聊天里带的筛选关键词，空表示未筛选。"""

    state: dict[str, Any] = field(default_factory=dict)
    """整份页面配置快照（appearance / text / button 等）。"""

    settings: dict[str, Any] = field(default_factory=dict)
    """当前输出自己的 config.json 设置值。"""

    output_key: str = ""
    """本次选用的输出模块 key，方便模块判断自己是否被选中。"""

    theme: Any = None
    """已注入版本行的 Theme；图片类输出直接使用。"""

    version_text: str = ""
    """版本行文字，文字类输出可自行拼接。"""

    event: Any = None
    """当前消息事件；预览场景为 None。"""

    assets_dir: Any = None
    """当前输出目录的 Path，用于读取自带素材。"""

    def setting(self, name: str, default: Any = None) -> Any:
        """读取本输出的一个设置项。"""
        return self.settings.get(name, default)

    def option(self, section: str, name: str, default: Any = None) -> Any:
        """读取其它分区（如 text / button）的页内设置。"""
        value = self.state.get(section) or {}
        if not isinstance(value, dict):
            return default
        return value.get(name, default)


class HelpOutput:
    """一种帮助输出方式。"""

    key: str = ""
    """唯一标识，同时是配置里 output_mode 的取值。"""

    label: str = ""
    """插件页下拉与按钮上显示的名字。"""

    description: str = ""
    """一句话说明。"""

    builtin: bool = False
    """是否为本插件内置输出。"""

    @property
    def module_dir(self) -> Path | None:
        """输出模块自己的目录（helpout/<key>）。"""
        module = __import__(type(self).__module__, fromlist=["__file__"])
        file_path = getattr(module, "__file__", "") or ""
        return Path(file_path).parent if file_path else None

    @property
    def page_dir(self) -> Path | None:
        """输出自带页面目录（helpout/<key>/page），不存在时返回 None。"""
        root = self.module_dir
        if root is None:
            return None
        page = root / "page"
        return page if (page / "index.html").is_file() else None

    @property
    def preview_page_dir(self) -> Path | None:
        """模块自带的预览页目录（helpout/<key>/preview）。"""
        root = self.module_dir
        if root is None:
            return None
        page = root / "preview"
        return page if (page / "index.html").is_file() else None

    def page_url(self) -> str:
        """给插件页用的跳转地址；没有页面时返回空串。"""
        if self.page_dir is None:
            return ""
        return (
            f"/api/plugins/extensions/{PLUGIN_NAME}/output/page/{self.key}/index.html"
        )

    def preview_url(self) -> str:
        """模块自带预览页的地址；没写预览页时返回空串。

        地址带 mtime 作为版本戳：改了预览页后浏览器不会继续用旧缓存。
        """
        page_dir = self.preview_page_dir
        if page_dir is None:
            return ""
        try:
            stamp = int((page_dir / "index.html").stat().st_mtime)
        except OSError:
            stamp = 0
        return (
            f"/api/plugins/extensions/{PLUGIN_NAME}/output/preview/{self.key}"
            f"/index.html?v={stamp}"
        )

    async def preview(self, ctx: HelpContext) -> dict[str, Any]:
        """给插件页预览用；返回的字段会并入 /preview 响应。"""
        return {}

    async def send(self, ctx: HelpContext) -> list[Part]:
        """生成要发送的内容；主插件负责实际发送。"""
        raise NotImplementedError

    def available(self, ctx: HelpContext) -> bool:
        """当前环境能否使用这种输出；默认可用。"""
        return True

    action_prefix: str = ""
    """按钮回调的 action_id 前缀；留空表示这个模块不接收按钮点击。"""

    async def handle_action(
        self, ctx: HelpContext, action_id: str, data: dict[str, Any]
    ) -> list[Part]:
        """处理一次按钮点击；返回空列表表示这次点击不需要回消息。

        Args:
            ctx: 与 send() 同源的上下文（entries 已按发送者权限过滤）。
            action_id: 完整的按钮 id。
            data: 按钮回调携带的数据。

        Returns:
            要发回给点击者的内容片段。
        """
        return []


def resolve_output(outputs: dict[str, HelpOutput], key: str) -> HelpOutput | None:
    """按 key 取输出模块，取不到时回落到第一个可用项。

    Args:
        outputs: discover() 返回的模块表。
        key: 配置里选定的输出 key。

    Returns:
        选中的输出模块；一个都没有时返回 None。
    """
    chosen = outputs.get(key)
    if chosen is not None:
        return chosen
    for item in outputs.values():
        return item
    return None
