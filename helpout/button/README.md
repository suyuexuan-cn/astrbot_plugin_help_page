# button：可点击按钮输出

把帮助条目排成 QQ / Discord 等平台的原生按钮键盘，用户点一下等于替你发送那条指令。

**测试功能**，默认关闭。QQ 官方适配器的按钮支持本身就不稳定，遇到问题请先确认是不是平台侧限制。

## 目录

```text
helpout/button/
├─ __init__.py        # ButtonOutput：设置读取、平台判定、发送、点击处理
├─ build.py           # 链条构建：条目 → ActionRow，平台上限钳制
├─ config.json        # 7 个设置项，插件页自动渲染
├─ page/index.html    # 独立设置页（可选，用公共前端）
└─ preview/index.html # 插件页右侧的键盘预览
```

## 它怎么工作

```text
聊天发「帮助」
     ↓
主插件收集条目 → 按你的勾选依次调用各输出模块
     ↓
ButtonOutput.send()               ← 本模块
     ↓  available() 为真才走到这里
build_chain()  → [Plain(标题), ActionRow, ActionRow, ...]
     ↓
ChainPart → 主插件发出去
     ↓
用户点按钮
     ↓
主插件按 action_id 前缀 help_page: 找到本模块
     ↓
ButtonOutput.handle_action()      ← 本模块
     ├─ 是指令按钮 → replay() 把点击还原成用户发指令
     └─ 是翻页按钮 → 重算一页，返回新的 ActionRow
```

关键点：**主程序不认识任何按钮 id**。它只读模块的 `action_prefix`，匹配上就把点击转给该模块的 `handle_action()`。

## 设置项

全部在插件页「可点击按钮」模块页里调，存在 `data/plugin_data/astrbot_plugin_help_page/outputs/button.json`。

| 字段 | 类型 | 默认 | 说明 |
| --- | --- | --- | --- |
| `enabled` | bool | `false` | 启用按钮。关闭时 `available()` 返回 false，发送时自动跳过本模块 |
| `mode` | select | `group` | 分页方式：group 按分组 / flat 平铺 / first_char 按首字 |
| `nav` | select | `step` | 翻页按钮：step 上下页 / edges 首页末页+上下 / numbers 页码 |
| `page_size` | int | `12` | 每页指令数，范围 1–20，还会被行数上限二次钳制 |
| `per_row` | int | `3` | 每行按钮数，范围 1–5，按平台上限再压 |
| `subtitle` | string | 空 | 按钮菜单最上面那行副标题；留空用自动统计的「共 N 条指令」 |
| `hint` | string | 空 | 按钮上方那句提示，留空用「点击下方按钮直接执行指令。」 |

### 分页方式

| 值 | 效果 |
| --- | --- |
| group | 先出分组索引页，点分组进入该组指令页（多分组时默认） |
| flat | 所有指令一起翻，不分组 |
| first_char | 按指令首字分组，数字归 #，英文按大写字母，中文按首字 |

### 翻页样式

| 值 | 按钮 |
| --- | --- |
| step | 上一页 / 下一页 |
| edges | 首页 / 上一页 / 下一页 / 末页 |
| numbers | 页码，最多 5 个，当前页高亮 |

分组模式下多分组时，额外多一个「返回」按钮回到分组索引。

## 平台支持

`supports(platform)` 判断当前适配器值不值得发按钮。

**支持**：QQ 官方（qq_official / qq_official_webhook）、Discord、Telegram、Slack、飞书、KOOK、Satori、企业微信、钉钉、LINE 等。

**不支持**（`NO_BUTTON_PLATFORMS`，会自动跳过本模块）：

| 平台 | 原因 |
| --- | --- |
| aiocqhttp | OneBot v11 只会把 ActionRow 降级成一行提示文字 |
| weixin_oc | 微信个人号不支持 |
| weixin_official_account | 微信公众号不支持 |
| misskey | 不支持 |

这些平台发按钮只会得到一行「当前平台不支持按钮」的提示，不如直接发文本。所以 `available()` 返回 false，主插件会跳过本模块、继续用你勾选的其它输出。

### 各平台的行列上限

```python
PER_ROW_LIMITS = {
    "line": 4,           # LINE 一行最多 4 个
    "wecom": 6,          # 企业微信 6 个
    "wecom_ai_bot": 6,
}
DEFAULT_PER_ROW_LIMIT = 5   # 其余平台 5 个
MAX_ROWS = 5                # 总行数上限
```

内容最多占 MAX_ROWS - 1 = 4 行，导航固定占最后一行。

`page_size` 会被压到 `per_row × 4`，超了自动截断——**你设 20、每行 3，实际每页只有 12**。

## 按钮数据格式

每个按钮的 `data` 分三种：

| 用途 | action_id | data |
| --- | --- | --- |
| 执行指令 | `help_page:run:<序号>` | `{"key": 条目key, "command": 显示名, "real": 真实指令名}` |
| 进入分组 | `help_page:group:<序号>` | `{"g": 分组名}` |
| 翻页 | `help_page:nav:prev` 等 | `{"g": 分组名, "p": 页码}` |

**real 是关键**：`command` 只是你在插件页看到的显示名（QQ 键盘限 10 字符，常被改短），`real` 才是插件真正注册的指令名。点击时执行的是 `real`。

## 写自己的按钮输出

想做另一种按钮形态（比如带图标、不同分组逻辑），复制本目录改名即可。要点：

### 1. 实现 send()

```python
from ..base import HelpContext, HelpOutput
from ..parts import ChainPart, Part

class MyButtonOutput(HelpOutput):
    key = "my_button"
    label = "我的按钮"
    action_prefix = "my_page:"      # 认领这个前缀的点击

    def available(self, ctx: HelpContext) -> bool:
        return bool(ctx.setting("enabled", False))

    async def send(self, ctx: HelpContext) -> list[Part]:
        rows = build_my_rows(ctx.entries)
        return [ChainPart(rows)]
```

### 2. 实现 handle_action()

```python
async def handle_action(
    self, ctx: HelpContext, action_id: str, data: dict
) -> list[Part]:
    command = str(data.get("real") or "").strip()
    if command:
        await replay(ctx.event, command)   # 复用本模块的 replay()
        return []
    # 翻页逻辑
    return [ChainPart(build_my_rows(ctx.entries, page=...))]
```

返回空列表表示「这次点击不需要回消息」。

### 3. 复用 replay()

`replay(event, command)` 把点击还原成「用户发了这条指令」，交回 AstrBot 消息管道——权限、唤醒规则、其它插件的处理全都照旧。

⚠️ **raw_message 必须传**。QQ 官方适配器靠它判断发送场景，留空会报：

```text
[QQOfficial] 不支持的消息源类型: <class 'NoneType'>
```

消息直接丢失，用户点了没反应。

## 预览

`preview()` 把链条序列化成插件页能画的形状：

```python
{"text": "共 22 条指令（第 1/3 页）",
 "rows": [[{"label": "签到", "style": "default", "data": {...}}, ...], ...]}
```

`preview/index.html` 用 `HelpPreview.onData()` 接收，画成模拟手机键盘：普通键白底、主色键（翻页）浅蓝、分组键灰字。

## 已知限制

- **按钮发出去就固定了**。改了设置或修了 bug，旧消息里的按钮仍按旧逻辑走，必须重新发「帮助」生成新按钮。
- **图片类回复在按钮交互场景会被 QQ 官方适配器忽略**。想在按钮消息里带图做不到，需要图片请直接发指令。
- **按钮文字上限 10 字符**（QQ）。超长显示名会被平台截断，建议在插件页把条目的「指令」改短——只影响展示，点击仍执行 real。
- **同一个群里每个用户看到的是各自过滤后的菜单**，权限过滤发生在生成按钮时。

## 排障

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| 发「帮助」没出按钮 | enabled 没开 | 插件页打开「启用按钮」 |
| 同上 | 平台在 NO_BUTTON_PLATFORMS 里 | 换「文字」或「图片」输出 |
| 点了报「这条指令已经不存在了」 | real 查不到对应 handler | 该指令可能已被卸载；重新发「帮助」 |
| 点了没反应 | replay() 失败 | 看日志「按钮指令重放失败」 |
| 按钮被截断 / 报错 | 超了平台行列上限 | 调小 per_row 或 page_size |
| 翻页后回到分组索引 | mode 被回落成 group | 确认模块设置读到的是 outputs/button.json |

## 往期坑（改这块前先看）

1. **按钮 data 必须存 real**，只存显示名的话，用户改过显示名就点不动了。
2. **按钮参数从模块设置读**（outputs/button.json），不是 store.state["button"]——后者在输出模块化时已废弃，读它永远拿到空值。
3. **ActionRow 要带 fallback_text**，不支持按钮的客户端至少能看到一句提示。
4. **平台 import 要 try/except**。旧版 AstrBot 没有 ActionRow，直接 import 会让整个插件加载失败。
