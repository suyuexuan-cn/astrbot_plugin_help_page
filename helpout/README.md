# helpout：帮助输出模块开发指南

这个目录下的**每个子文件夹就是一种帮助输出方式**。放进去 → 重载插件 → 立刻出现在插件页左侧导航里；删掉文件夹 → 它就从导航里消失。主插件不需要任何改动。

主插件只负责三件事：**收集条目**、**挑输出模块**、**发送结果**。
输出模块负责**生成内容**，以及（可选地）**处理自己发出的按钮被点击之后的事**。

模块通过交回 `Part` 来表达「要发什么」，由主插件统一翻译成 AstrBot 原生的发送调用；模块不需要自己调平台接口。

## 最小目录结构

```text
helpout/
└─ markdown/                 # ← 你的模块，文件夹名就是默认 key
   ├─ __init__.py            # 必须：定义 HelpOutput 子类或 OUTPUT 实例
   ├─ config.json            # 可选：声明设置项，主插件自动渲染表单
   ├─ page/index.html        # 可选：给用户用的独立设置页
   └─ preview/index.html     # 可选：插件页右侧的专属预览界面
```

只有 `__init__.py` 是必须的。没有 `config.json` 就没有设置项；没有 `preview/` 就用主插件的通用预览。

## 1. 写 `__init__.py`

```python
from ..base import HelpContext, HelpOutput
from ..parts import Part, TextPart


class MarkdownOutput(HelpOutput):
    key = "markdown"            # 留空则用文件夹名
    label = "Markdown 表格"      # 导航里显示的名字
    description = "输出 Markdown 表格"

    async def send(self, ctx: HelpContext) -> list[Part]:
        lines = ["| 指令 | 说明 |", "| --- | --- |"]
        for entry in ctx.entries:
            lines.append(f"| {entry['command']} | {entry['description']} |")
        return [TextPart("\n".join(lines))]

    def available(self, ctx: HelpContext) -> bool:
        """可选：当前环境能不能用。返回 False 时主插件会跳过这个模块。"""
        return True


OUTPUT = MarkdownOutput()       # 也可以只写类，主插件会实例化
```

主插件按文件夹名排序发现模块，内置的三个（`image` / `text` / `button`）固定排在最前。

## 2. 你能拿到的数据（`HelpContext`）

| 字段 | 类型 | 含义 |
| --- | --- | --- |
| `entries` | `list[dict]` | 已过滤排序的条目，字段见下表 |
| `groups` | `list[dict]` | 分组折叠结构：`{name, description, entries}` |
| `subtitle` | `str` | 自动副标题，如「共 22 条指令」 |
| `query` | `str` | 聊天里带的筛选词 |
| `state` | `dict` | 整份页面配置快照（`appearance` / `output` / `ui` 等） |
| `settings` | `dict` | **你自己 config.json 的值** |
| `output_key` | `str` | 本次调用传入的 key |
| `theme` | `Theme` | 主题对象（图片类输出用） |
| `version_text` | `str` | 版本行文字，如 `AstrBot v4.30.3` |
| `event` | `AstrMessageEvent \| None` | 当前消息事件；**预览时为 `None`**。按钮的 `available()` 与 `handle_action()` 都靠它 |
| `assets_dir` | `Path \| None` | 你模块自己的目录，用来读自带素材 |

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
| `real` | 真实注册的指令名，**不受插件页改名影响**；只有扫描来的指令有，自定义条目为空串 |
| `source` | `auto` 扫描来的 / `custom` 用户手动加的 |

辅助方法：

```python
ctx.setting("width", 100)        # 读自己 config.json 的值，带默认值
ctx.option("ui", "tab", "")      # 读整份页面配置里其它分区
```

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

主插件会自动渲染成表单，并提供读写接口，**不用写后端**。

```json
{
  "title": "Markdown 表格",
  "description": "把条目输出成 Markdown 表格",
  "fields": [
    {"name": "columns", "type": "select", "label": "显示列", "default": "all",
     "options": [{"value": "all", "label": "指令+说明"}, {"value": "cmd", "label": "仅指令"}]},
    {"name": "width", "type": "int", "label": "宽度", "default": 0, "min": 0, "max": 200},
    {"name": "note", "type": "string", "label": "附言", "default": ""},
    {"name": "pretty", "type": "bool", "label": "美化边框", "default": true, "group": "外观"}
  ]
}
```

支持的类型：`string` / `text`（多行）/ `int` / `float` / `bool` / `select` / `multi` / `color` / `range`。

可选键：`label` `default` `hint` `min` `max` `step` `options` `placeholder` `group`。

`group` 用于分组折叠，同名字段会收进同一个分区。

值存放在 `data/plugin_data/astrbot_plugin_help_page/outputs/<key>.json`，
在 `send()` 里用 `ctx.settings["字段名"]` 或 `ctx.setting("字段名", 默认值)` 读取。

模块带配色方案时，可在 JSON 顶层追加（可选）：

```json
{
  "palettes": [{"key": "sky", "name": "晴空", "colors": {"bg_top": "#e8f1ff"}}],
  "default_palette": "sky"
}
```

插件页会把它们渲染成可点选的色卡。选中值写在设置的 `palette` 字段里——
**这个字段不用在 `fields` 里声明**：只要顶层有 `palettes`，`palette` 就会随设置一起
存取（主插件在 `load_settings` / `save_settings` 里单独放行），模块里直接
`ctx.setting("palette")` 就能读到。

## 5. `page/index.html`：给用户用的独立页面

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

想完全自定义界面，就用桥接对象直接调接口：

```js
import { bridge } from "/api/plugins/extensions/astrbot_plugin_help_page/output/page/shared/page.js";
```

`bridge` 就是宿主注入的 `window.AstrBotPluginView`；页面被独立标签页打开（没有这个对象）时，
公共模块会自动退回同源 `fetch`，靠 dashboard 的登录 Cookie 鉴权。

主插件注册的**全部**接口如下，前缀 `/api/plugins/extensions/astrbot_plugin_help_page/` 由宿主自动补。

**输出模块相关的（写页面时最常用）**

| 接口 | 方法 | 说明 |
| --- | --- | --- |
| `bridge.apiGet("outputs")` | GET | 列出所有已注册输出：`{outputs: [{key,label,description,builtin,page,preview}], failures, enabled}` |
| `bridge.apiPost("output/config", {key})` | POST | 读某模块设置：返回 `{schema, values}`；`schema.palettes` 是它的配色方案 |
| `bridge.apiPost("output/config", {key, values})` | POST | 写设置：只保留 `config.json` 声明过的字段（`palette` 在声明了 `palettes` 时一并保留） |
| `bridge.apiPost("preview", {state, output})` | POST | 生成预览，返回 `{image, bytes, count, groups, subtitle, text, auto_text, ...模块自定义字段}`；`output` 传你的 key 就只跑你的 `preview()` |
| `bridge.apiPost("output/preview-html", {key})` | POST | 取回模块预览页 HTML：`{html}`（已注入 `window.HelpPreview`；模块没写 preview/ 时 `html` 为空串） |

⚠️ `preview` 的 `state` 必须是**完整配置对象**（`collectState()` 那种结构，至少含
`hidden` / `overrides` / `custom` / `appearance` / `output` 这些键）。只传 `{}` 会拿不到条目，
直接返回 400「当前没有任何条目可以预览」。

**整份配置与主插件功能（模块页面一般用不到，列出来免得重复造轮子）**

| 接口 | 方法 | 说明 |
| --- | --- | --- |
| `bridge.apiGet("state")` | GET | 读整份配置：`{scanned, state, options, outputs, output_schemas, output_failures}` |
| `bridge.apiPost("state", state)` | POST | 保存整份配置，返回 `{saved, state}` |
| `bridge.apiPost("reset", {})` | POST | 清空全部手动配置，恢复默认 |
| `bridge.apiPost("ai/polish", {mode, items})` | POST | AI 翻译（`mode:"translate"`，默认）或润色（`"polish"`）；`items` 是 `[{key, command, description}]`，`key` 必填。返回 `{items, count, model}` |
| `bridge.apiPost("ai/mine", {})` | POST | 静态挖掘未注册但可直接使用的功能。返回 `{candidates, scanned, truncated, model, reason, message}`；`reason` 非空表示没挖到（如 `no_candidates` / `all_dismissed`） |

**静态资源（直接写 URL 引，不用 bridge）**

| URL 后缀 | 说明 |
| --- | --- |
| `output/page/<key>/<文件>` | 你模块自己的 `page/` 目录，`index.html` 可省略 |
| `output/page/shared/<文件>` | 公共前端资源（`page.css` / `page.js` / `preview-kit.js`） |
| `output/preview/<key>/<文件>` | 你模块自己的 `preview/` 目录 |

⚠️ `bridge.apiGet` / `bridge.apiPost` 的参数里**只写上面表格的后半段**（如 `"output/config"`），
不要带 `/api/plugins/extensions/astrbot_plugin_help_page/` 前缀——那个前缀由宿主补。

⚠️ **不要**在页面里引 `/api/plugin/page/bridge-sdk.js`——那是宿主的旧路径，本插件不提供，引了只会 404。

## 6. 可选：实现 `preview()`

```python
async def preview(self, ctx: HelpContext) -> dict:
    return {"text": "预览用的内容"}
```

返回字典里的字段会**原样并入**主插件 `/preview` 的响应：

- `image_bytes` → 主插件转成 `image`（data URL）
- `text` / `auto_text` → 直接给出
- 其它自定义键 → 原样带给你的预览页

插件页切到你这个模块时，`/preview` 会带着 `output: <你的 key>` 调用你的 `preview()`，
返回的自定义字段原样推到 `preview/index.html`（经 `HelpPreview` 接收）。

## 7. 可选：处理按钮点击

模块想发可点击按钮，就在类上声明 `action_prefix`，并实现 `handle_action()`。
主插件**不认识任何具体按钮 id**：它拿到点击事件后遍历所有输出，谁的
`action_prefix` 匹配就交给谁的 `handle_action()`，再把返回的 `Part` 发出去。

```python
class MyOutput(HelpOutput):
    action_prefix = "myplugin:"            # 你的按钮 id 都以它开头

    async def handle_action(self, ctx, action_id, data):
        # ctx.entries 已按点击者权限过滤；ctx.event 是这次点击的事件
        await replay(ctx.event, data["real"])   # 想执行指令就自己重放
        return []                               # 空列表 = 不回消息
```

`action_id` 是完整按钮 id（如 `myplugin:run:1`），`data` 是按钮回调里带的数据。
返回 `[TextPart(...)]` 会作为回复发给点击者；返回 `[ChainPart([...])]` 可以换一页按钮。

`helpout/button` 就是这么做的：它声明 `action_prefix = "help_page:"`，
在 `handle_action()` 里判断是指令按钮（带 `real`）还是翻页按钮（带 `p` / `g`）。

⚠️ **handler 必须留在主插件里。** 插件重载时 AstrBot 只会把 `main.py` 自身注册的
handler 重新绑定到新实例，子模块里用装饰器注册的 handler 会遗留成指向旧模块的
悬空引用。所以 `helpout/` 里的模块只提供逻辑，由主插件那一行通用分发调过来。

## 8. 可选：自带预览页

默认情况下，插件页右侧显示主插件的通用预览（有图显示图、有文本显示文本）。
想让自己的输出有专属预览（按钮排版、图表、任意 HTML），在模块目录下建：

```
helpout/<key>/preview/index.html
```

**主插件会自动注入 `window.HelpPreview`**，你只管画界面，不用处理 postMessage 协议：

```html
<script>
  HelpPreview.onData(function (data) {
    // data 就是 preview() 返回的完整字段
    // 例如图片：data.image（data URL）
    // 例如文本：data.text
  });
</script>
```

就这一句话。参考内置实现：

| 模块 | 文件 | 行数 |
| --- | --- | --- |
| 图片 | `helpout/image/preview/index.html` | 59 |
| 文字 | `helpout/text/preview/index.html` | 57 |
| 按钮 | `helpout/button/preview/index.html` | 129 |

按钮输出的完整说明（平台支持、按钮数据格式、点击处理、排障）见 [button/README.md](button/README.md)。

### 约束

- 预览页通过 `srcdoc` 注入，**不能** `import` 外部脚本或用 `<link>` 引外部样式，脚本和样式都要内联
- `HelpPreview.onData` 可以注册多次，也可以晚注册（会自动补发最新数据）
- 预览页**没有任何请求能力**，需要的数据请在 `preview()` 里返回

### 不写预览页会怎样

| `preview()` 返回 | 插件页显示 |
| --- | --- |
| `image_bytes` | 渲染图片 |
| `text` | 显示文本 |
| 只有自定义字段 | 提示「这个输出返回了自定义数据（xxx），可以写 preview/index.html」 |
| 什么都不返回 | 通用空状态 |

## 9. 注意

- 模块代码会被**直接 import 执行**，等同于装插件即执行代码；只放你信任的内容。
- 模块里抛异常不会拖垮插件：主插件捕获后记日志 `输出模块 <key> 执行失败`，并跳过这个模块。
- `key` 重复时后加载的会被忽略，日志里有警告。
- 预览场景 `ctx.event` 为 `None`，需要事件信息的代码要做空值判断（例如判断平台是否支持按钮）。
- 同一个模块可以同时用于发送和预览：发送走 `send()`，预览走 `preview()`，按钮点击走 `handle_action()`，三者互不影响。
- **不要在 `helpout/` 里用 `@filter.command` / `@filter.button_action` 注册 handler。**
  插件重载时 AstrBot 只把主模块自身注册的 handler 重新绑定到新实例，子模块注册的
  会留下指向旧模块的悬空引用。需要接收事件就用 `handle_action()` 这个钩子。
- 模块设置**不**存在 `help_canvas.json` 里，而在 `outputs/<key>.json`；
  但页面里「改了还没保存」的实时值会随 `ctx.state.output.settings.<key>` 传进预览，
  主插件已把它们合并进 `ctx.settings`，模块侧不用区分。
