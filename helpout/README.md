# helpout：帮助输出模块开发指南

这个目录下的**每个子文件夹就是一种帮助输出方式**。放进去 → 重载插件 → 立刻出现在
插件页的「帮助输出方式」下拉里；删掉文件夹 → 它就从下拉里消失。主插件不需要任何改动。

主插件只负责三件事：**收集条目**、**挑输出模块**、**发送结果**。
输出模块只负责**生成内容**，不接触 `event`、不调平台接口，所以不会因为发错接口导致消息发不出去。

## 最小目录结构

```text
helpout/
└─ markdown/                 # ← 你的模块，名字随意（会成为 key）
   ├─ __init__.py            # 必须：定义 HelpOutput 子类
   ├─ config.json            # 可选：声明设置项，主插件自动渲染
   └─ page/index.html        # 可选：给用户用的页面
```

## 1. 写 `__init__.py`

```python
from ..base import HelpContext, HelpOutput
from ..parts import Part, TextPart


class MarkdownOutput(HelpOutput):
    key = "markdown"            # 留空则用文件夹名
    label = "Markdown 表格"      # 下拉里显示的名字
    description = "输出 Markdown 表格"

    async def send(self, ctx: HelpContext) -> list[Part]:
        lines = ["| 指令 | 说明 |", "| --- | --- |"]
        for entry in ctx.entries:
            lines.append(f"| {entry['command']} | {entry['description']} |")
        return [TextPart("\n".join(lines))]


OUTPUT = MarkdownOutput()       # 或者只定义类，主插件会自动实例化
```

## 2. 你能拿到的数据（`HelpContext`）

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `entries` | `list[dict]` | 已过滤排序的条目，字段见下表 |
| `groups` | `list[dict]` | 分组折叠结构：`{name, description, entries}` |
| `subtitle` | `str` | 自动副标题，如「共 22 条指令」 |
| `query` | `str` | 聊天里带的筛选词 |
| `state` | `dict` | 整份页面配置（`appearance` / `text` / `button`） |
| `settings` | `dict` | **你自己 config.json 的值** |
| `theme` | `Theme` | 已注入版本行的主题对象（图片类可用） |
| `version_text` | `str` | 版本行文字 |
| `event` | `AstrMessageEvent \| None` | 当前消息事件；预览时为 `None` |

条目（`entries` 的每一项）：

| 字段 | 含义 |
| --- | --- |
| `key` | 唯一 id（handler 全名或自定义 id） |
| `command` | 显示名（用户在插件页改过就是改后的） |
| `aliases` | 别名列表 |
| `description` | 说明文字 |
| `group` | 所属分组 |
| `permission` | 权限等级 |
| `kind` | `command` 真指令 / `feature` 非指令功能 |
| `mark` | 逐条标注文字 |
| `plugin` | 来源插件名 |
| `builtin` | 是否 AstrBot 内置 |
| `real` | 真实注册的指令名（点击执行要用它） |
| `source` | `auto` 扫描来的 / `custom` 用户手动加的 |

## 3. 你能交回什么（`Part`）

| 类型 | 主插件怎么发 |
| --- | --- |
| `TextPart(text)` | `event.plain_result()` |
| `ImagePart(file)` | `event.image_result()`，file 可为路径或 URL |
| `VoicePart(file)` | `event.chain_result([Record...])` |
| `VideoPart(file)` | `event.chain_result([Video...])` |
| `FilePart(file, name="")` | `event.chain_result([File...])` |
| `ChainPart([组件...])` | `event.chain_result(组件)`，需要按钮等原生组件时用 |

按顺序返回一个列表，主插件逐段发送；单段失败只记日志，不影响后面的段。

## 4. `config.json`：声明设置项

主插件会自动把它渲染成表单（在插件页里），并提供读写接口，**你不用写后端**。

```json
{
  "title": "Markdown 表格",
  "description": "把条目输出成 Markdown 表格",
  "fields": [
    {"name": "columns", "type": "select", "label": "显示列", "default": "all",
     "options": [{"value": "all", "label": "指令+说明"}, {"value": "cmd", "label": "仅指令"}]},
    {"name": "width", "type": "int", "label": "宽度", "default": 0, "min": 0, "max": 200},
    {"name": "note", "type": "string", "label": "附言", "default": ""},
    {"name": "pretty", "type": "bool", "label": "美化边框", "default": true}
  ]
}
```

支持的类型：`string` / `text`（多行）/ `int` / `float` / `bool` / `select` / `multi` / `color` / `range`。
可选键：`label` `default` `hint` `min` `max` `step` `options` `placeholder`。

值存放在 `data/plugin_data/astrbot_plugin_help_page/outputs/<key>.json`，
在 `send()` 里用 `ctx.settings["字段名"]` 或 `ctx.setting("字段名", 默认值)` 读取。

## 5. `page/index.html`：给用户用的页面

主插件会托管它，地址是
`/api/plugins/extensions/astrbot_plugin_help_page/output/page/<key>/index.html`，
页面里的相对引用（`./style.css`）自动可用。

**最省事的写法是复用公共前端**（表单渲染 + 保存 + 预览都已实现）：

```html
<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="utf-8" />
    <title>Markdown 表格</title>
    <link rel="stylesheet"
          href="/api/plugins/extensions/astrbot_plugin_help_page/output/page/shared/page.css" />
  </head>
  <body>
    <h1>Markdown 表格</h1>
    <div class="card" id="form"></div>
    <div class="card">
      <div class="toolbar">
        <button class="primary" id="save">保存</button>
        <button id="reload">重新载入</button>
        <span class="status" id="status"></span>
      </div>
    </div>
    <div class="card"><div class="preview" id="preview"></div></div>
    <script src="/api/plugin/page/bridge-sdk.js"></script>
    <script type="module">
      import { mountOutputPage } from "/api/plugins/extensions/astrbot_plugin_help_page/output/page/shared/page.js";
      const app = await mountOutputPage({
        key: "markdown",
        form: document.getElementById("form"),
        status: document.getElementById("status"),
        preview: document.getElementById("preview"),
      });
      document.getElementById("save").addEventListener("click", () => app.save());
      document.getElementById("reload").addEventListener("click", () => app.load());
    </script>
  </body>
</html>
```

想完全自定义界面，就用桥接 SDK 直接调接口：

| 接口 | 说明 |
| --- | --- |
| `POST api output/config {key}` | 读设置：返回 `{schema, values}` |
| `POST api output/config {key, values}` | 写设置 |
| `POST api preview {state}` | 生成预览，返回 `{image, text, auto_text, count, groups}` |

（实际调用是 `bridge.apiPost("output/config", {...})`，前缀由 AstrBot 自动补。）

## 6. 可选：实现 `preview()`

```python
async def preview(self, ctx: HelpContext) -> dict:
    return {"text": "预览用的内容"}
```

返回的 `text` / `image_bytes` 会并入主插件 `/preview` 的响应，页面里就能直接显示。

## 7. 注意

- 模块代码会被**直接 import 执行**，等同于装插件即执行代码；只放你信任的内容。
- 模块里抛异常不会拖垮插件：主插件会捕获并在日志里记 `输出模块 <key> 执行失败`。
- `key` 重复时后加载的会被忽略，日志里有警告。
- 预览场景 `ctx.event` 为 `None`，需要事件信息的代码要做空值判断。
