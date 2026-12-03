"""输出模块交回给主插件的内容片段。

模块只负责「生成」，不负责「发送」：把结果包装成 Part 返回，由主插件翻译成
AstrBot 原生消息结果（plain_result / image_result / record / file / chain_result）
后统一发送，避免第三方直接调用平台接口导致消息发不出去。
"""

from __future__ import annotations

from typing import Any


class Part:
    """待发送内容片段的基类。"""

    kind = ""


class TextPart(Part):
    """纯文本片段，主插件用 event.plain_result() 发送。"""

    kind = "text"

    def __init__(self, text: str) -> None:
        self.text = str(text or "")


class ImagePart(Part):
    """图片片段，file 可以是本地路径或 URL。"""

    kind = "image"

    def __init__(self, file: str) -> None:
        self.file = str(file or "")


class VoicePart(Part):
    """语音片段，file 可以是本地路径或 URL。"""

    kind = "voice"

    def __init__(self, file: str) -> None:
        self.file = str(file or "")


class FilePart(Part):
    """文件片段；name 为接收方看到的文件名，留空则用原文件名。"""

    kind = "file"

    def __init__(self, file: str, name: str = "") -> None:
        self.file = str(file or "")
        self.name = str(name or "")


class VideoPart(Part):
    """视频片段，file 可以是本地路径或 URL。"""

    kind = "video"

    def __init__(self, file: str) -> None:
        self.file = str(file or "")


class ChainPart(Part):
    """自定义消息链，给需要按钮等原生组件的输出使用。"""

    kind = "chain"

    def __init__(self, components: list[Any]) -> None:
        self.components = list(components or [])
