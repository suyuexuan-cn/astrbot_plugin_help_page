"""输出模块的配置 schema、设置存取、页面托管。

开发者约定：
    helpout/<key>/
    ├─ __init__.py      # class Output(HelpOutput): async def send(ctx) -> list[Part]
    ├─ config.json      # {"title": "...", "fields": [...]}
    └─ page/index.html  # 用户页面（相对引用同目录 js/css 即可）
"""

from __future__ import annotations

import json
import mimetypes
from pathlib import Path
from typing import Any

from astrbot.api import logger
from astrbot.api.web import error_response, file_response
from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

from .base import HelpOutput

FIELD_TYPES = {
    "string",
    "text",
    "int",
    "float",
    "bool",
    "select",
    "multi",
    "color",
    "range",
}
"""config.json 里允许的字段类型。"""


def _output_root(output: HelpOutput) -> Path | None:
    """取输出模块自己的目录（helpout/<key>）。"""
    module = __import__(type(output).__module__, fromlist=["__file__"])
    file_path = getattr(module, "__file__", "") or ""
    return Path(file_path).parent if file_path else None


def settings_path(key: str) -> Path:
    """某个输出的设置文件路径。"""
    directory = (
        Path(get_astrbot_plugin_data_path()) / "astrbot_plugin_help_page" / "outputs"
    )
    directory.mkdir(parents=True, exist_ok=True)
    return directory / f"{key}.json"


def load_schema(output: HelpOutput) -> dict[str, Any]:
    """读取并规整输出的 config.json。"""
    fallback = {"title": output.label or output.key, "fields": []}
    root = _output_root(output)
    if root is None:
        return fallback
    path = root / "config.json"
    if not path.is_file():
        return fallback
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning(f"[help_page] 读取 {output.key}/config.json 失败: {exc}")
        return fallback
    if not isinstance(data, dict):
        return fallback

    fields: list[dict[str, Any]] = []
    for raw in data.get("fields") or []:
        if not isinstance(raw, dict) or not raw.get("name"):
            continue
        name = str(raw["name"]).strip()
        kind = str(raw.get("type") or "string").strip()
        if not name or kind not in FIELD_TYPES:
            logger.warning(f"[help_page] {output.key}/config.json 字段 {name} 类型非法")
            continue
        field: dict[str, Any] = {
            "name": name,
            "type": kind,
            "label": str(raw.get("label") or name),
            "default": raw.get("default"),
        }
        for extra in ("hint", "min", "max", "step", "placeholder", "group"):
            if raw.get(extra) is not None:
                field[extra] = raw[extra]
        if raw.get("options") is not None:
            field["options"] = raw["options"]
        fields.append(field)
    result: dict[str, Any] = {
        "title": str(data.get("title") or output.label or output.key),
        "description": str(data.get("description") or output.description or ""),
        "fields": fields,
    }
    palettes = data.get("palettes")
    if isinstance(palettes, list) and palettes:
        result["palettes"] = palettes
        result["default_palette"] = str(data.get("default_palette") or "")
    return result


def _coerce(field: dict[str, Any], value: Any) -> Any:
    """按字段类型转换取值，非法值回落到默认值。"""
    kind = field["type"]
    default = field.get("default")
    try:
        if kind == "bool":
            return bool(value)
        if kind == "int":
            number = int(value)
            low, high = field.get("min"), field.get("max")
            if isinstance(low, (int, float)):
                number = max(int(low), number)
            if isinstance(high, (int, float)):
                number = min(int(high), number)
            return number
        if kind == "float":
            number = float(value)
            low, high = field.get("min"), field.get("max")
            if isinstance(low, (int, float)):
                number = max(float(low), number)
            if isinstance(high, (int, float)):
                number = min(float(high), number)
            return number
        if kind == "multi":
            return [str(item) for item in (value or []) if str(item).strip()]
        if kind in {"select", "color", "string", "text"}:
            return str(value if value is not None else "")
    except (TypeError, ValueError):
        return default
    return value


TOUCHED_KEY = "_touched"
"""前端记录「用户亲手改过哪些字段」的键名；不是设置项本身，仅用于判定。"""


def load_settings(output: HelpOutput) -> dict[str, Any]:
    """读用户保存的值，缺省值来自 config.json。"""
    schema = load_schema(output)
    values: dict[str, Any] = {
        field["name"]: field.get("default") for field in schema["fields"]
    }
    path = settings_path(output.key)
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning(f"[help_page] 读取 {path.name} 失败: {exc}")
            raw = {}
        if isinstance(raw, dict):
            for field in schema["fields"]:
                if field["name"] in raw:
                    values[field["name"]] = _coerce(field, raw[field["name"]])
            if "palette" in raw and schema.get("palettes"):
                values["palette"] = str(raw["palette"] or "")
            if isinstance(raw.get(TOUCHED_KEY), list):
                values[TOUCHED_KEY] = [
                    str(item) for item in raw[TOUCHED_KEY] if str(item).strip()
                ]
    return values


def save_settings(output: HelpOutput, values: dict[str, Any]) -> dict[str, Any]:
    """保存设置。

    config.json 声明过的字段按类型校验；页面里点选的配色（palette）虽然不进表单，
    但它由模板顶层的 palettes 声明、模块再读 ctx.setting('palette') 使用，
    所以这里额外放行，否则点色卡等于白点。
    """
    schema = load_schema(output)
    cleaned: dict[str, Any] = {}
    provided = values or {}
    for field in schema["fields"]:
        if field["name"] in provided:
            cleaned[field["name"]] = _coerce(field, provided[field["name"]])
    if "palette" in provided and schema.get("palettes"):
        cleaned["palette"] = str(provided["palette"] or "")
    # 「用户改过哪些字段」的名单也要存，否则重启后无法区分「主动选了默认色」
    # 与系统补的默认值，那类手动颜色又会被方案色盖掉。
    touched = provided.get(TOUCHED_KEY)
    if isinstance(touched, list):
        cleaned[TOUCHED_KEY] = [str(item) for item in touched if str(item).strip()]
    settings_path(output.key).write_text(
        json.dumps(cleaned, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return load_settings(output)


def schema_payload(output: HelpOutput) -> dict[str, Any]:
    """给开发者页面用的 schema + 当前值。"""
    schema = load_schema(output)
    return {
        "key": output.key,
        "label": output.label,
        "description": output.description or schema.get("description", ""),
        "schema": schema,
        "values": load_settings(output),
    }


def all_schemas(outputs: dict[str, HelpOutput]) -> dict[str, Any]:
    """一次返回所有输出的配置，供主页面渲染。"""
    return {key: schema_payload(output) for key, output in outputs.items()}


async def _serve_file(base_dir: Path, asset: str) -> Any:
    """在 base_dir 内安全地返回一个文件。"""
    if not base_dir.is_dir():
        return error_response("目录不存在", status_code=404)
    name = (asset or "").replace(chr(92), "/").strip("/")
    if not name:
        return error_response("缺少文件路径", status_code=400)
    target = (base_dir / name).resolve()
    try:
        target.relative_to(base_dir.resolve())
    except ValueError:
        return error_response("非法路径", status_code=400)
    if not target.is_file():
        return error_response("文件不存在", status_code=404)
    media_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    return file_response(str(target), content_type=media_type)


async def serve_page(output: HelpOutput, asset: str) -> Any:
    """托管某个输出自己的页面资源。"""
    page_dir = output.page_dir
    if page_dir is None:
        return error_response("该输出没有提供页面", status_code=404)
    return await _serve_file(page_dir, asset or "index.html")


_PREVIEW_SDK = """
<script>
/* 主插件注入的预览 SDK：预览页不用自己处理 postMessage 协议。
 *
 *   HelpPreview.onData(function (data) {
 *     // data 就是模块 preview() 返回的完整字段
 *   });
 */
(function () {
  var listeners = [];
  var latest = null;
  var moduleKey = "__KEY__";

  window.HelpPreview = {
    module: moduleKey,
    onData: function (callback) {
      if (typeof callback !== "function") return;
      listeners.push(callback);
      if (latest) callback(latest);
    },
  };

  window.addEventListener("message", function (event) {
    var payload = event.data;
    if (!payload || payload.type !== "help-page:preview-data") return;
    if (payload.module && payload.module !== moduleKey) return;
    latest = payload.data || {};
    for (var i = 0; i < listeners.length; i += 1) {
      try {
        listeners[i](latest);
      } catch (error) {
        console.error("HelpPreview onData 回调出错", error);
      }
    }
  });

  // 通知父窗口我已就绪
  window.parent.postMessage(
    { type: "help-page:preview-ready", module: moduleKey },
    "*",
  );
})();
</script>
"""
"""注入到每个预览页前面的 SDK。"""


def inject_preview_sdk(html: str, key: str) -> str:
    """把预览 SDK 插到页面的 </head> 前（没有 head 就插在最前）。

    Args:
        html: 模块预览页的原始 HTML。
        key: 模块 key，用于过滤只属于自己的预览消息。

    Returns:
        注入了 HelpPreview 的 HTML。
    """
    script = _PREVIEW_SDK.replace("__KEY__", key)
    lowered = html.lower()
    index = lowered.find("</head>")
    if index >= 0:
        return html[:index] + script + html[index:]
    return script + html


def read_preview_html(output: HelpOutput) -> str:
    """读模块预览页的 HTML 文本。

    浏览器直接导航到扩展接口会因缺少鉴权头被拒，所以插件页通过桥接接口
    取回 HTML，再用 srcdoc 写进 iframe；预览页因此必须自包含，不能 import 外部脚本。
    """
    page_dir = output.preview_page_dir
    if page_dir is None:
        return ""
    target = page_dir / "index.html"
    try:
        html = target.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning(f"[help_page] 读取 {output.key} 预览页失败: {exc}")
        return ""
    return inject_preview_sdk(html, output.key)


async def serve_preview(output: HelpOutput, asset: str) -> Any:
    """托管模块自带的预览页资源。"""
    page_dir = output.preview_page_dir
    if page_dir is None:
        return error_response("该输出没有提供预览页", status_code=404)
    return await _serve_file(page_dir, asset or "index.html")


def shared_dir() -> Path:
    """插件公共页面资源目录（helpout/shared）。"""
    return Path(__file__).parent / "shared"


async def serve_shared(asset: str) -> Any:
    """托管插件自带的公共前端资源。

    各输出页面通过 /output/page/shared/<file> 引入同一份设置界面代码，
    避免每个页面重复实现表单与保存逻辑。

    Args:
        asset: 相对 shared 目录的路径。

    Returns:
        文件响应；路径越界或文件不存在时返回错误响应。
    """
    return await _serve_file(shared_dir(), asset)


__all__ = [
    "FIELD_TYPES",
    "all_schemas",
    "inject_preview_sdk",
    "load_schema",
    "load_settings",
    "read_preview_html",
    "save_settings",
    "schema_payload",
    "serve_page",
    "serve_preview",
    "serve_shared",
    "settings_path",
    "shared_dir",
]
