"""把 PCL 的 WPF XAML 变成可渲染的安全节点树。

这里不做 WPF 的完整实现：只解析 PCL 主页实际用到的标签/属性，并且
绝不执行 XAML 里的代码。渲染层拿到的是纯数据节点。
"""
from __future__ import annotations

import html
import random
import re
from dataclasses import dataclass, field
from typing import Any, Iterable
from urllib.parse import quote

try:
    from defusedxml import ElementTree as ET
except Exception:  # pragma: no cover - 运行环境没有 defusedxml 时退化为标准库
    import xml.etree.ElementTree as ET


_XMLNS_RE = re.compile(r"\s+xmlns(?::[A-Za-z0-9_]+)?\s*=\s*(?:\"[^\"]*\"|'[^']*')")
_PREFIX_RE = re.compile(r"(?<=[<\s/])([A-Za-z_][A-Za-z0-9_]*):([A-Za-z_][A-Za-z0-9_.]*)")
_ATTR_PREFIX_RE = re.compile(r"\s([A-Za-z_][A-Za-z0-9_]*):([A-Za-z_][A-Za-z0-9_.]*)\s*=")

# PCL 会把这些前缀都声明成 clr-namespace；Qt 侧只需要保留“是谁的控件”。
_KNOWN_PREFIXES = {
    "local", "core", "corewpf", "x", "sys", "d", "mc", "behaviors",
}
MAX_NODES = 20000


@dataclass
class XNode:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    text: str = ""
    children: list["XNode"] = field(default_factory=list)

    @property
    def name(self) -> str:
        """去掉 local/core 等前缀后的标签名。"""
        for prefix in ("local_", "core_", "corewpf_", "sys_", "x_"):
            if self.tag.startswith(prefix):
                return self.tag[len(prefix):]
        return self.tag

    def attr(self, name: str, default: str = "") -> str:
        return self.attrs.get(name, default)

    def bool_attr(self, name: str, default: bool = False) -> bool:
        value = self.attr(name, "").strip().lower()
        if not value:
            return default
        return value in {"true", "1", "yes", "on"}

    def children_named(self, *names: str) -> list["XNode"]:
        wanted = set(names)
        return [c for c in self.children if c.name in wanted]

    def content_children(self) -> list["XNode"]:
        """排除 Resources / ColumnDefinitions / Events 等属性元素。"""
        return [c for c in self.children if "." not in c.tag]

    def property_children(self, suffix: str) -> list["XNode"]:
        return [c for c in self.children if c.tag.endswith("." + suffix)]


def sanitize_xaml(text: str) -> str:
    """PCL 加载前的清洗步骤的 Python 版。

    - 去掉所有 xmlns 声明，避免命名空间绑定问题
    - 把 local:MyCard 变成 local_MyCard，让标准 XML 解析器可读
    - 外面包一层 root，兼容“根节点是 Resources 属性元素”的页面
    """
    if not text:
        return "<root />"
    # BOM / 前后空白 / XML 声明
    text = text.lstrip("\ufeff").strip()
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text, flags=re.I)
    # 注释里的 & 等不处理；只处理标签/属性中的前缀
    text = _XMLNS_RE.sub("", text)
    text = _PREFIX_RE.sub(lambda m: f"{m.group(1)}_{m.group(2)}", text)
    text = _ATTR_PREFIX_RE.sub(lambda m: f" {m.group(1)}_{m.group(2)}=", text)
    # 没有根节点时包一层；有多个根节点时也包一层，渲染层会按顺序排列。
    if not re.search(r"<[A-Za-z_]", text):
        return "<root />"
    # 已经是单根且不是 XML 声明时，仍然包 root 更安全：PCL 页面经常以
    # StackPanel.Resources 开头，单独解析会没有内容根。
    return f"<root>{text}</root>"


def parse_xaml(text: str) -> XNode:
    """解析 PCL 主页 XAML，失败抛出 ValueError（由 UI 捕获并降级）。"""
    wrapped = sanitize_xaml(text)
    try:
        root = ET.fromstring(wrapped)
    except Exception as exc:
        raise ValueError(f"主页 XAML 解析失败：{exc}") from exc
    if sum(1 for _ in root.iter()) > MAX_NODES:
        raise ValueError("主页 XAML 节点数量超过 20000，已拒绝加载")
    return _convert(root)


def _convert(elem: Any) -> XNode:
    # ElementTree 的 tag 可能是 {namespace}name；sanitize 已去掉命名空间，
    # 这里仍保留兜底处理。
    tag = str(elem.tag)
    if "}" in tag:
        tag = tag.rsplit("}", 1)[-1]
    node = XNode(tag=tag, attrs={str(k): str(v) for k, v in elem.attrib.items()})
    node.text = (elem.text or "").strip()
    for child in list(elem):
        if isinstance(child.tag, str):
            node.children.append(_convert(child))
    return node


# ---------------------------------------------------------------------------
# PCL 的替换标记
# ---------------------------------------------------------------------------

DEFAULT_HINTS = [
    "按 F5 刷新一下，说不定会有新发现。",
    "PCL 的很多功能都可以在设置里找到。",
    "遇到问题可以先看看帮助文档。",
    "整合包和模组不要随便从陌生来源下载。",
    "记得给游戏分配足够的内存。",
]
DEFAULT_CAVES = [
    "你发现了隐藏的回声。",
    "这里什么都没有，除了这句话。",
    "回声洞会记住每一个来过的人。",
    "再按一次刷新，也许会有不同的回声。",
]


def _pick(items: list[str]) -> str:
    return random.choice(items) if items else ""


def replace_variables(text: str, context: dict[str, Any] | None = None,
                      url_mode: bool = False, escape: bool = True) -> str:
    """替换 PCL 的 {hint}/{cave}/{variable:...} 等标记。

    context 可提供：
      hint, cave, date, time, path, pcl_version, version, user, minecraft,
      variables: dict[str, str], setup: dict[str, str]
    """
    if not text or "{" not in text:
        return text

    ctx: dict[str, Any] = context or {}
    variables = ctx.get("variables") or {}
    setup = ctx.get("setup") or {}

    def esc(value: Any) -> str:
        value = "" if value is None else str(value)
        if url_mode:
            return quote(value, safe="")
        if not escape:
            return value
        return html.escape(value, quote=False)

    values = {
        "hint": ctx.get("hint") or _pick(DEFAULT_HINTS),
        "cave": ctx.get("cave") or _pick(DEFAULT_CAVES),
        "date": ctx.get("date", ""),
        "time": ctx.get("time", ""),
        "path": ctx.get("path", ""),
        "pcl_version": ctx.get("pcl_version", ""),
        "pcl_version_code": ctx.get("pcl_version_code", ""),
        "pcl_version_branch": ctx.get("pcl_version_branch", ""),
        "pcl_build_type": ctx.get("pcl_build_type", ""),
        "pcl_branch": ctx.get("pcl_branch", ""),
        "identify": ctx.get("identify", ""),
        "path_with_name": ctx.get("path_with_name", ""),
        "path_temp": ctx.get("path_temp", ""),
        "pcl_md5": ctx.get("pcl_md5", ""),
        "pcl_sha1": ctx.get("pcl_sha1", ""),
        "java": ctx.get("java", ""),
        "minecraft": ctx.get("minecraft", ""),
        "version_path": ctx.get("version_path", ""),
        "verpath": ctx.get("version_path", ""),
        "version_indie": ctx.get("version_indie", ""),
        "verindie": ctx.get("version_indie", ""),
        "name": ctx.get("name", ""),
        "version": ctx.get("version", ""),
        "forge": ctx.get("forge", ""),
        "fabric": ctx.get("fabric", ""),
        "neoforge": ctx.get("neoforge", ""),
        "liteloader": ctx.get("liteloader", ""),
        "user": ctx.get("user", ""),
        "uuid": ctx.get("uuid", ""),
        "login": ctx.get("login", ""),
    }

    # 先处理带参数的标记，避免普通标记把 { 吃掉。
    def repl_var(match: re.Match[str]) -> str:
        name = match.group(1)
        default = match.group(2) if match.group(2) is not None else ""
        return esc(variables.get(name, default))

    text = re.sub(r"\{varible:([^:\}]+)(?::([^\}]+))?\}", repl_var, text)
    text = re.sub(r"\{variable:([^:\}]+)(?::([^\}]+))?\}", repl_var, text)

    def repl_setup(match: re.Match[str]) -> str:
        return esc(setup.get(match.group(1), ""))

    text = re.sub(r"\{setup:([a-zA-Z0-9_]+)\}", repl_setup, text)

    def repl_plain(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in values:
            return esc(values[name])
        return match.group(0)

    text = re.sub(r"\{([a-zA-Z0-9_]+)\}", repl_plain, text)
    return text


def xaml_text(node: XNode | None) -> str:
    """取 TextBlock/按钮等节点的文本，包含 Run/Bold 子节点。"""
    if node is None:
        return ""
    parts: list[str] = []
    # PCL 页面绝大多数把文本写在 Text="..." 属性里，而不是节点正文。
    if node.attr("Text"):
        parts.append(node.attr("Text"))
    elif node.text:
        parts.append(node.text)
    for child in node.children:
        if "." in child.tag:
            continue
        if child.name in {"Run", "Bold", "Underline", "LineBreak"}:
            if child.name == "LineBreak":
                parts.append("\n")
            else:
                parts.append(xaml_text(child))
        elif child.text:
            parts.append(child.text)
    return "".join(parts).strip()
