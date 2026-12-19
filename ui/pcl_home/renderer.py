"""PCL 主页 XAML 的 Qt 渲染器（安全子集）。

渲染器的目标不是复刻 WPF，而是让 PCL 主页里的卡片、文本、图片、按钮、
列表和常见布局在 SCL 的 PySide6 界面里保持可读、可点击、可滚动。

安全边界：
* 不执行 XAML 中的任何代码；
* 事件只走白名单，外部命令默认拒绝；
* 网络只允许 http/https，本地文件只允许 PCL 目录/临时目录。
"""
from __future__ import annotations

import base64
import html
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QFontMetrics,
                           QPainter, QPainterPath, QPalette, QPen, QPixmap,
                           QTextCharFormat, QTextCursor)
from PySide6.QtWidgets import (
    QApplication, QFrame, QGraphicsDropShadowEffect, QGraphicsOpacityEffect,
    QGraphicsScene, QGraphicsView, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
    QLayout,
    QLineEdit, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QTabWidget,
    QTextBrowser, QTextEdit, QVBoxLayout, QWidget,
)

from .images import ImageLoader
from .xaml import XNode, replace_variables, xaml_text


# ---------------------------------------------------------------------------
# 主题和上下文
# ---------------------------------------------------------------------------

@dataclass
class HomeTheme:
    # SCL 的版式和颜色令牌。PCL 页面只提供结构，主题不跟随 PCL 的
    # 5px 小圆角/25px 版心，否则在 SCL 中会显得又挤又旧。
    light: bool = False
    page_margin: tuple[int, int, int, int] = (32, 26, 32, 28)
    card_radius: int = 12
    card_header_height: int = 34
    title_size: int = 14
    body_size: int = 13
    button_radius: int = 8
    hint_radius: int = 8
    list_radius: int = 8
    image_radius: int = 10
    background: str = "#121717"
    card_bg: str = "#1E2929"
    card_border: str = "rgba(136, 221, 221, 0.14)"
    text: str = "#EAF7F7"
    muted: str = "#9DB8B8"
    accent: str = "#88DDDD"
    hint_blue: str = "rgba(45, 125, 145, 0.24)"
    hint_yellow: str = "rgba(240, 160, 48, 0.22)"
    hint_red: str = "rgba(220, 80, 80, 0.22)"
    button_bg: str = "rgba(255, 255, 255, 0.07)"
    button_hover: str = "rgba(136, 221, 221, 0.18)"
    button_text: str = "#EAF7F7"
    highlight_text: str = "#102B2B"
    list_hover: str = "rgba(136, 221, 221, 0.12)"
    # PCL 的 ColorBrush7 是浅色面板、ColorBrush8 是浅色标题/罩层。
    # 深色主题必须把 Brush7 反过来做成深色表面，否则白字落在近白
    # 背景上（壁纸页日期标签）几乎不可读。
    brush6: str = "rgba(16, 58, 58, 0.78)"
    brush7: str = "#1E2929"
    brush8: str = "#EAF7F7"
    brush8_bg: str = "rgba(15, 32, 32, 0.58)"

    @classmethod
    def for_light(cls, light: bool) -> "HomeTheme":
        if not light:
            return cls()
        return cls(
            light=True,
            page_margin=(32, 26, 32, 28),
            background="#F4F8F8",
            card_bg="#FFFFFF",
            card_border="#E4EEEE",
            text="#1C3333",
            muted="#6B8585",
            accent="#3F9999",
            hint_blue="rgba(45, 125, 145, 0.12)",
            hint_yellow="rgba(240, 160, 48, 0.16)",
            hint_red="rgba(220, 80, 80, 0.14)",
            button_bg="rgba(63, 153, 153, 0.09)",
            button_hover="rgba(63, 153, 153, 0.16)",
            button_text="#1C3333",
            highlight_text="#FFFFFF",
            list_hover="rgba(63, 153, 153, 0.10)",
            brush6="#DDF1F1",
            brush7="#F4F8F8",
            brush8="#FFFFFF",
            brush8_bg="#F4F8F8",
        )

    def brush(self, n: int) -> str:
        palette = {
            1: self.text,
            2: self.accent,
            3: self.muted,
            4: "rgba(136, 221, 221, 0.78)",
            5: self.accent,
            6: self.brush6,
            7: self.brush7,
            8: self.brush8,
        }
        return palette.get(n, self.text)


@dataclass
class RenderContext:
    theme: HomeTheme
    image_loader: ImageLoader
    base_dir: Path
    cache_dir: Path
    variables: dict[str, str] = field(default_factory=dict)
    setup: dict[str, str] = field(default_factory=dict)
    document_context: dict[str, Any] = field(default_factory=dict)
    event_handler: Callable[[str, str, QWidget | None], None] | None = None
    reload_callback: Callable[[], None] | None = None
    page_callback: Callable[[str, str], None] | None = None
    launch_callback: Callable[[str, str], None] | None = None
    variable_changed: Callable[[str, str], None] | None = None
    styles: dict[str, dict[str, str]] = field(default_factory=dict)
    keyed_styles: dict[str, dict[str, str]] = field(default_factory=dict)
    resources: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    tick_callback: Callable[[], None] | None = None
    wrap_depth: int = 0

    def tick(self) -> None:
        """渲染大量控件时由视图插入事件循环，让加载动画保持响应。"""

        if self.tick_callback is not None:
            self.tick_callback()

    def resolve_text(self, text: str) -> str:
        return replace_variables(text, {**self.document_context,
                                       "variables": self.variables,
                                       "setup": self.setup})

    def resolve_attr(self, text: str) -> str:
        """解析属性里的 {variable:...}，不做 HTML 转义，避免 URL 出现 &amp;。"""
        return replace_variables(
            text, {**self.document_context,
                   "variables": self.variables,
                   "setup": self.setup},
            escape=False,
        )

    def resolve_url(self, text: str) -> str:
        return replace_variables(text, {**self.document_context,
                                       "variables": self.variables,
                                       "setup": self.setup}, url_mode=True)

    def style_for(self, name: str, key: str = "") -> dict[str, str]:
        """默认样式 + `Style="{StaticResource X}"` 的具名样式。"""
        result = dict(self.styles.get(name, {}))
        if key:
            result.update(self.keyed_styles.get(key, {}))
        return result

    def emit(self, event_type: str, data: str, source: QWidget | None = None) -> None:
        if not event_type or event_type == "None":
            return
        if self.event_handler:
            self.event_handler(event_type, data, source)
            return
        default_event_handler(self, event_type, data, source)


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------

def _num(value: str | None, default: float | None = None) -> float | None:
    if value is None:
        return default
    value = str(value).strip()
    if not value or value.lower() in {"auto", "nan", "none"}:
        return default
    try:
        return float(value.rstrip("px"))
    except ValueError:
        return default


def _thickness(raw: str) -> tuple[int, int, int, int]:
    """WPF Thickness：1 值=四边，2 值=水平,垂直，4 值=左,上,右,下。"""
    if not raw:
        return 0, 0, 0, 0
    parts = [p.strip() for p in raw.replace(" ", ",").split(",") if p.strip()]
    vals = []
    for p in parts:
        try:
            vals.append(max(0, int(round(float(p)))))
        except ValueError:
            vals.append(0)
    if len(vals) == 1:
        return vals[0], vals[0], vals[0], vals[0]
    if len(vals) == 2:
        return vals[0], vals[1], vals[0], vals[1]
    if len(vals) == 4:
        return vals[0], vals[1], vals[2], vals[3]
    return 0, 0, 0, 0


def _negative_side(raw: str, side: str) -> bool:
    """判断原始 Thickness 的某一边是否为负值。"""
    parts = [p.strip() for p in (raw or "").replace(" ", ",").split(",") if p.strip()]
    vals: list[float] = []
    for p in parts:
        try:
            vals.append(float(p))
        except ValueError:
            vals.append(0.0)
    if len(vals) == 1:
        return vals[0] < 0
    if len(vals) == 2:
        index = {"left": 0, "right": 0, "top": 1, "bottom": 1}.get(side)
    elif len(vals) == 4:
        index = {"left": 0, "top": 1, "right": 2, "bottom": 3}.get(side)
    else:
        index = None
    return bool(index is not None and vals[index] < 0)


def _margin_parts(node: XNode) -> tuple[int, int, int, int]:
    return _thickness(node.attr("Margin"))


def _signed_thickness(raw: str) -> tuple[int, int, int, int]:
    """和 _thickness 相同，但保留负值，供 MyCard 的绝对叠层使用。

    PCL 的皮肤/杂志卡片大量用 ``Margin="0,-175,0,0"`` 把横幅拉出卡片，
    以及 ``Margin="0,0,0,-436"`` 把渐变条压到底部。把这些负值裁成 0
    会让所有元素叠在顶部，正是图片/文字互相覆盖的根因。
    """

    if not raw:
        return 0, 0, 0, 0
    parts = [p.strip() for p in raw.replace(" ", ",").split(",") if p.strip()]
    vals: list[int] = []
    for p in parts:
        try:
            vals.append(int(round(float(p))))
        except ValueError:
            vals.append(0)
    if len(vals) == 1:
        return vals[0], vals[0], vals[0], vals[0]
    if len(vals) == 2:
        return vals[0], vals[1], vals[0], vals[1]
    if len(vals) == 4:
        return vals[0], vals[1], vals[2], vals[3]
    return 0, 0, 0, 0


def _child_alignment(
    node: XNode, ctx: RenderContext | None = None,
) -> Qt.Alignment:
    """Grid/MyCard 子元素的 WPF 对齐，负 Margin 用方向对齐近似。"""
    def resolved(name: str) -> str:
        value = node.attr(name)
        return ctx.resolve_attr(value) if ctx is not None and value else value

    horizontal = resolved("HorizontalAlignment")
    vertical = resolved("VerticalAlignment")
    halign = _alignment(horizontal) if horizontal else Qt.Alignment()
    valign = _v_alignment(vertical) if vertical else Qt.Alignment()
    raw_margin = node.attr("Margin")
    if not valign and _negative_side(raw_margin, "bottom"):
        valign = Qt.AlignBottom
    if not halign and _negative_side(raw_margin, "right"):
        halign = Qt.AlignRight
    return halign | valign


def _padding_parts(node: XNode) -> tuple[int, int, int, int]:
    return _thickness(node.attr("Padding"))


def _alignment(value: str) -> Qt.Alignment:
    key = (value or "").strip().lower()
    if key in {"", "stretch"}:
        return Qt.Alignment()
    return {
        "center": Qt.AlignHCenter,
        "right": Qt.AlignRight,
        "left": Qt.AlignLeft,
    }.get(key, Qt.AlignLeft)


def _v_alignment(value: str) -> Qt.Alignment:
    key = (value or "").strip().lower()
    if key in {"", "stretch"}:
        return Qt.Alignment()
    return {
        "center": Qt.AlignVCenter,
        "bottom": Qt.AlignBottom,
        "top": Qt.AlignTop,
    }.get(key, Qt.AlignTop)


def _color(value: str, ctx: RenderContext, default: str = "") -> str:
    value = (value or "").strip()
    if not value:
        return default
    m = re.match(r"\{DynamicResource\s+ColorBrush(\d)\}", value)
    if m:
        return ctx.theme.brush(int(m.group(1)))
    named = {
        "white": "#ffffff", "black": "#000000", "red": "#e05a5a",
        "green": "#5ac07a", "blue": "#62a8e8", "yellow": "#e8c45a",
        "transparent": "transparent", "gray": "#999999", "grey": "#999999",
    }
    if value.lower() in named:
        return named[value.lower()]
    if value.startswith("#"):
        return value
    if value.startswith("rgba") or value.startswith("rgb"):
        return value
    return default


def _text_color(value: str, ctx: RenderContext, default: str = "") -> str:
    """把硬编码的黑色/深灰文字在深色主题中提升为可读文本色。

    PCL 主页默认假设 MyCard 是白底，很多页面直接写 ``Foreground="#FF000000"``
    （例如“访问验证”页），在 SCL 深色卡片上就是黑字黑底。这里只处理
    近黑/深灰，不改变白字、彩色文字或图片上的渐变标题。
    """

    color = _color(value, ctx, default)
    if not color or color == "transparent":
        return color
    q = QColor(color)
    if not q.isValid():
        return color
    if not ctx.theme.light and q.lightness() < 110:
        return ctx.theme.brush(1)
    return color


def _to_qcolor(value: str, fallback: QColor | None = None) -> QColor:
    """把 QSS 颜色（含 rgba()）转成 QColor，供自绘文本使用。"""
    text = str(value or '').strip()
    if text.startswith('rgba') or text.startswith('rgb'):
        m = re.match(r'rgba?\(([^)]+)\)', text, re.I)
        if m:
            parts = [p.strip() for p in m.group(1).split(',')]
            try:
                r, g, b = (int(float(parts[i])) for i in range(3))
                alpha = 255
                if len(parts) > 3:
                    a = float(parts[3])
                    alpha = int(round(a * 255)) if a <= 1.0 else int(round(a))
                return QColor(
                    max(0, min(255, r)), max(0, min(255, g)),
                    max(0, min(255, b)), max(0, min(255, alpha)),
                )
            except (ValueError, IndexError):
                pass
    color = QColor(text)
    if color.isValid():
        return color
    return fallback or QColor('#f0f1f3')


def _style_key(value: str) -> str:
    """从 `{StaticResource H3}` 里取出 H3。"""
    m = re.match(r"\{StaticResource\s+([^}]+)\}", (value or "").strip())
    return m.group(1).strip() if m else ""


def _font(node: XNode, ctx: RenderContext, base_size: int = 14) -> QFont:
    style = ctx.style_for(node.name, _style_key(node.attr("Style")))
    size = _num(node.attr("FontSize"), None)
    if size is None:
        size = _num(style.get("FontSize"), base_size) or base_size
    f = QFont()
    f.setPixelSize(max(9, int(round(size))))
    weight = (node.attr("FontWeight") or style.get("FontWeight") or "").lower()
    if weight in {"bold", "600", "700", "800", "900"}:
        f.setBold(True)
    if "italic" in weight:
        f.setItalic(True)
    return f


def _inherit_fill_row(container: QWidget, child: QWidget) -> None:
    """标记包含长简介的容器，让 WrapPanel 给它整行宽度并随窗口收缩。"""

    if child is None:
        return
    try:
        if child.property('_wrap_fill_row'):
            container.setProperty('_wrap_fill_row', True)
    except (AttributeError, RuntimeError):
        pass


def _wrap_margin(widget: QWidget, node: XNode) -> QWidget:
    m = _margin_parts(node)
    if not any(m):
        return widget
    wrapper = QWidget()
    wrapper.setAttribute(Qt.WA_TranslucentBackground, True)
    lay = QVBoxLayout(wrapper)
    lay.setContentsMargins(*m)
    lay.setSpacing(0)
    lay.addWidget(widget)
    _inherit_fill_row(wrapper, widget)
    return wrapper


def _apply_size(widget: QWidget, node: XNode) -> None:
    w = _num(node.attr("Width"))
    h = _num(node.attr("Height"))
    min_w = _num(node.attr("MinWidth"))
    max_w = _num(node.attr("MaxWidth"))
    min_h = _num(node.attr("MinHeight"))
    max_h = _num(node.attr("MaxHeight"))
    if w is not None:
        # PCL 常用 Width=2000 的横幅/渐变条来铺满窗口；在 Qt 中直接把父布局
        # 撑到 2000 会破坏响应式，超过上限时改为“最大宽度”而不是固定宽度。
        if w > 1280:
            widget.setMaximumWidth(1280)
            widget.setMinimumWidth(0)
        else:
            widget.setFixedWidth(max(1, int(w)))
    elif min_w is not None:
        widget.setMinimumWidth(max(1, int(min_w)))
    if max_w is not None:
        widget.setMaximumWidth(max(1, int(max_w)))
    if h is not None:
        widget.setFixedHeight(max(1, int(h)))
    elif min_h is not None:
        widget.setMinimumHeight(max(1, int(min_h)))
    if max_h is not None:
        widget.setMaximumHeight(max(1, int(max_h)))


def _apply_common(widget: QWidget, node: XNode, ctx: RenderContext) -> None:
    _apply_size(widget, node)
    if node.attr("ToolTip"):
        widget.setToolTip(ctx.resolve_text(node.attr("ToolTip")))
    if node.attr("IsHitTestVisible").lower() == "false":
        widget.setAttribute(Qt.WA_TransparentForMouseEvents, True)
    if node.attr("Opacity") and widget.isWindow():
        # 子控件的 Opacity 由具体控件处理（例如 Border 背景），不要调用
        # setWindowOpacity，否则可能误改整个启动器窗口的透明度。
        try:
            widget.setWindowOpacity(float(node.attr("Opacity")))
        except ValueError:
            pass
    if node.attr("Visibility").lower() == "collapsed":
        widget.hide()
    elif node.attr("Visibility").lower() == "hidden":
        widget.hide()


def _add_to_layout(layout: QLayout, widget: QWidget, node: XNode) -> None:
    halign = _alignment(node.attr("HorizontalAlignment"))
    valign = _v_alignment(node.attr("VerticalAlignment"))
    # Qt layout alignment only has one flag; horizontal is the important one
    # for PCL pages, vertical is left to the container's default.
    layout.addWidget(widget, 0, halign)


def _text_html(node: XNode, ctx: RenderContext) -> str:
    """把 TextBlock/Run/Bold 转成 QLabel 能吃的简单 HTML。"""
    def render(n: XNode) -> str:
        if n.name in {"Bold"}:
            return "<b>" + html.escape(ctx.resolve_text(xaml_text(n))) + "</b>"
        if n.name in {"Underline"}:
            return "<u>" + html.escape(ctx.resolve_text(xaml_text(n))) + "</u>"
        if n.name in {"LineBreak"}:
            return "<br/>"
        out = html.escape(ctx.resolve_text(n.attr("Text") or n.text or ""))
        for c in n.content_children():
            if c.name in {"Run", "Bold", "Underline", "LineBreak", "Line"}:
                out += render(c)
            elif c.text:
                out += html.escape(ctx.resolve_text(c.text))
        return out

    text = render(node)
    # PCL 用 \n / &#xA;；QLabel 的 RichText 需要 <br/>
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br/>")
    return text


# ---------------------------------------------------------------------------
# 基础控件
# ---------------------------------------------------------------------------

class PclLabel(QLabel):
    """TextBlock 的 QLabel：不换行时允许收窄并在绘制时省略。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._elide_source = ''
        self._elide_color = ''
        self._clamp_source = ''
        self._clamp_lines = 3
        self._clamp_expanded = False
        self._clamped = False

    def minimumSizeHint(self) -> QSize:
        hint = super().minimumSizeHint()
        if not self.wordWrap():
            # WPF TextBlock 的 NoWrap 不会把整行文字宽度变成父级最小宽度。
            return QSize(0, hint.height())
        return hint

    def set_elide_text(self, text: str) -> None:
        # 保留完整文本作为 sizeHint，避免“先省略 → sizeHint 变小 →
        # 父布局不再给空间 → 一直省略”的反馈循环。
        self._elide_source = str(text or '')
        self.setTextFormat(Qt.PlainText)
        super().setText(self._elide_source)

    def set_elide_color(self, color: str) -> None:
        self._elide_color = str(color or '')

    def set_clamped_text(
        self, text: str, max_lines: int = 3, *, expanded: bool = False,
    ) -> None:
        self._clamp_source = str(text or '')
        self._clamp_lines = max(1, int(max_lines))
        self._clamp_expanded = bool(expanded)
        self.setTextFormat(Qt.PlainText)
        self.setWordWrap(True)
        super().setText(self._clamp_source)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip('点击展开全文')
        QTimer.singleShot(0, self._safe_update_clamp)

    def _safe_update_clamp(self) -> None:
        try:
            self._update_clamp()
        except RuntimeError:
            pass

    def _update_clamp(self) -> None:
        if not self._clamp_source:
            return
        width = max(1, self.width())
        metrics = self.fontMetrics()
        line_height = max(1, metrics.lineSpacing())
        full_height = max(
            line_height,
            metrics.boundingRect(
                QRect(0, 0, width, 100000),
                Qt.TextWordWrap,
                self._clamp_source,
            ).height(),
        )
        limit = line_height * self._clamp_lines
        if self._clamp_expanded or full_height <= limit:
            self._clamped = False
            target = full_height
        else:
            self._clamped = True
            target = limit
        if self.height() != target:
            self.setFixedHeight(target)
            self.updateGeometry()
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._clamp_source:
            self._update_clamp()
        elif self._elide_source:
            self.update()

    def mousePressEvent(self, event) -> None:
        if self._clamp_source:
            self._clamp_expanded = not self._clamp_expanded
            self.setToolTip(
                '点击收起' if self._clamp_expanded else '点击展开全文'
            )
            self._update_clamp()
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        if self._clamp_source:
            super().paintEvent(event)
            if self._clamped:
                painter = QPainter(self)
                painter.setFont(self.font())
                painter.setPen(_to_qcolor(
                    self._elide_color,
                    self.palette().color(QPalette.WindowText),
                ))
                painter.drawText(
                    self.rect().adjusted(0, 0, -2, 0),
                    Qt.AlignRight | Qt.AlignBottom,
                    '…',
                )
                painter.end()
            return
        source = self._elide_source
        if not source or self.wordWrap():
            super().paintEvent(event)
            return
        available = max(1, self.width())
        elided = self.fontMetrics().elidedText(
            source, Qt.ElideRight, available
        )
        painter = QPainter(self)
        painter.setFont(self.font())
        painter.setPen(_to_qcolor(
            self._elide_color,
            self.palette().color(QPalette.WindowText),
        ))
        painter.drawText(self.rect(), int(self.alignment()), elided)
        painter.end()


class AsyncImageLabel(QWidget):
    """PCL Image / MyImage 的响应式图片控件。

    不能直接用 QLabel 的 pixmap 尺寸作为 sizeHint：图片第一次按父容器
    宽度缩放后，QLabel 会把缩放后的宽度当成“最小宽度”反馈给 QGridLayout，
    两列卡片会越撑越宽、右侧被裁掉（皮肤页/游戏推荐页最明显）。这里
    让 sizeHint 只给一个稳定的首选宽度，高度由 heightForWidth 计算。
    """

    def __init__(self, ctx: RenderContext, node: XNode):
        super().__init__()
        self.ctx = ctx
        self.node = node
        self._pixmap = QPixmap()
        self._failed = False
        self._external_fixed_size = False
        self._explicit_height = _num(node.attr("Height"), None)
        self._explicit_width = _num(node.attr("Width"), None)
        self._preferred_width = 0
        self._updating_height = False
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setMinimumWidth(1)
        self.setMinimumHeight(24)
        self._load()

    def setFixedSize(self, *args) -> None:
        self._external_fixed_size = True
        super().setFixedSize(*args)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        width = max(1, int(width))
        if self._explicit_height:
            return max(1, int(self._explicit_height))
        if self._pixmap.isNull() or self._pixmap.width() <= 0:
            # 图片还没回来时也预留一个 16:9 的位置，避免卡片先塌成一条，
            # 图片加载完再突然把页面撑开。
            return max(48, int(round(width * 9 / 16)))
        return max(24, int(round(width * self._pixmap.height() / self._pixmap.width())))

    def _preferred_size(self) -> QSize:
        if self._explicit_width and self._explicit_height:
            return QSize(int(self._explicit_width), int(self._explicit_height))
        if self._explicit_height:
            h = int(self._explicit_height)
            if self._pixmap.isNull() or self._pixmap.height() <= 0:
                return QSize(24, h)
            return QSize(max(1, int(round(h * self._pixmap.width() / self._pixmap.height()))), h)
        if self._explicit_width:
            return QSize(int(self._explicit_width), self.heightForWidth(int(self._explicit_width)))
        if self._pixmap.isNull() or self._pixmap.width() <= 0:
            return QSize(320, 180)
        # 只给 360px 的首选宽度，实际宽度交给 Expanding policy；卡片
        # 宽度由 1*/Auto 决定，而不是被图片原始像素反过来撑大。
        w = min(360, max(24, self._pixmap.width()))
        return QSize(w, self.heightForWidth(w))

    def sizeHint(self) -> QSize:
        return self._preferred_size()

    def minimumSizeHint(self) -> QSize:
        if self._explicit_height:
            return QSize(1, max(1, int(self._explicit_height)))
        return QSize(1, 24)

    def _load(self) -> None:
        src = self.node.attr("Source") or self.node.attr("ImageSource")
        fallback = self.node.attr("FallbackSource")
        if not src:
            self.hide()
            return
        self.ctx.image_loader.load(
            self.ctx.resolve_url(src), self._on_image, fallback=fallback,
            base_dir=self.ctx.base_dir,
        )

    def _on_image(self, pm: QPixmap) -> None:
        try:
            self._pixmap = pm
            self._failed = pm.isNull()
            self.updateGeometry()
            if self.width() > 10:
                self._sync_height()
            self.update()
            self._notify_card()
        except RuntimeError:
            pass

    def _sync_height(self) -> None:
        if self._updating_height or self._explicit_height or self.width() <= 1:
            return
        if getattr(self, '_external_fixed_size', False):
            # 列表图标由 ListItemWidget 固定成 40×40，不能被图片比例改掉。
            return
        h = self.heightForWidth(self.width())
        if h != self.height():
            self._updating_height = True
            try:
                self.setFixedHeight(h)
            finally:
                self._updating_height = False

    def _notify_card(self) -> None:
        """图片加载后通知 MyCard 重算高度，避免正文压到图片上。"""

        parent = self.parentWidget()
        while parent is not None:
            callback = getattr(parent, "_sync_min_height", None)
            if callable(callback):
                QTimer.singleShot(0, callback)
                return
            parent = parent.parentWidget()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_height()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        rect = self.rect().adjusted(0, 0, -1, -1)
        if rect.width() <= 1 or rect.height() <= 1:
            p.end()
            return

        if self._pixmap.isNull():
            # 图片未加载完成时始终显示占位块，避免卡片出现空白洞。
            radius = max(4, int(self.ctx.theme.image_radius))
            accent = QColor(self.ctx.theme.accent)
            fill = QColor(255, 255, 255, 22)
            border = QColor(accent)
            border.setAlpha(70)
            p.setPen(QPen(border, 1))
            p.setBrush(fill)
            p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius, radius)
            if rect.width() >= 88 and rect.height() >= 40:
                p.setPen(QColor(self.ctx.theme.muted))
                f = QFont()
                f.setPixelSize(12)
                p.setFont(f)
                p.drawText(
                    rect, Qt.AlignCenter,
                    '图片加载失败' if self._failed else '图片加载中…',
                )
            else:
                # 小图标：画一个简洁的图片符号，占位但不抢眼。
                icon = min(rect.width(), rect.height()) * 0.42
                cx, cy = rect.center().x(), rect.center().y()
                pen = QPen(QColor(self.ctx.theme.muted), 1.2)
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(
                    QRect(int(cx - icon / 2), int(cy - icon / 2),
                          int(icon), int(icon * 0.78)),
                    2, 2,
                )
                p.drawLine(
                    int(cx - icon * 0.42), int(cy + icon * 0.22),
                    int(cx - icon * 0.12), int(cy - icon * 0.10),
                )
                p.drawLine(
                    int(cx - icon * 0.12), int(cy - icon * 0.10),
                    int(cx + icon * 0.06), int(cy + icon * 0.10),
                )
            p.end()
            return

        stretch = (self.node.attr("Stretch") or "Uniform").lower()
        pm = self._pixmap
        if stretch in {"fill", "none"} and stretch == "fill":
            pm = pm.scaled(rect.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        elif stretch in {"uniformtofill", "uniform_to_fill"}:
            pm = pm.scaled(rect.size(), Qt.KeepAspectRatioByExpanding,
                           Qt.SmoothTransformation)
        else:
            pm = pm.scaled(rect.size(), Qt.KeepAspectRatio,
                           Qt.SmoothTransformation)

        halign = _alignment(self.node.attr("HorizontalAlignment"))
        if halign & Qt.AlignRight:
            x = rect.right() - pm.width() + 1
        elif halign & Qt.AlignHCenter:
            x = rect.x() + (rect.width() - pm.width()) // 2
        else:
            x = rect.x()
        valign = _v_alignment(self.node.attr("VerticalAlignment"))
        if valign & Qt.AlignBottom:
            y = rect.bottom() - pm.height() + 1
        elif valign & Qt.AlignVCenter:
            y = rect.y() + (rect.height() - pm.height()) // 2
        else:
            y = rect.y()
        # 统一裁到圆角矩形：PCL 热点榜单的序号图自带白底方角，
        # 不裁会在深色卡片上留下四个白角。普通图片也保持同样的圆角。
        radius = max(0, min(
            int(self.ctx.theme.image_radius),
            min(rect.width(), rect.height()) // 2,
        ))
        if radius > 0:
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(rect.adjusted(0, 0, 1, 1)), radius, radius)
            p.setClipPath(clip)
        p.drawPixmap(x, y, pm)
        if stretch in {"uniformtofill", "uniform_to_fill"}:
            p.setClipping(False)
        p.end()


class FlowLayout(QLayout):
    """WrapPanel 的最小实现。"""

    def __init__(self, parent: QWidget | None = None, spacing: int = 6,
                 preferred_row: bool = False):
        super().__init__(parent)
        self._items: list[Any] = []
        self._preferred_row = bool(preferred_row)
        self.setSpacing(spacing)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self) -> QSize:
        if not self._preferred_row or not self._items:
            return self.minimumSize()
        spacing = self.spacing()
        width = spacing * max(0, len(self._items) - 1)
        height = 0
        for item in self._items:
            hint = item.sizeHint()
            width += hint.width()
            height = max(height, hint.height())
        margins = self.contentsMargins()
        return QSize(
            width + margins.left() + margins.right(),
            height + margins.top() + margins.bottom(),
        )

    def minimumSize(self) -> QSize:
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        margins = self.contentsMargins()
        if len(self._items) == 1:
            # 只有一个子项的 WrapPanel 通常是整块说明/覆盖层，应铺满
            # 可用宽度，否则长文本会被压成很窄的一条竖排。
            item = self._items[0]
            available = max(
                1,
                rect.width() - margins.left() - margins.right(),
            )
            maximum = item.maximumSize().width()
            if maximum < 16777215:
                available = min(available, maximum)
            height = (
                item.heightForWidth(available)
                if item.hasHeightForWidth()
                else item.sizeHint().height()
            )
            if not test_only:
                item.setGeometry(
                    QRect(
                        rect.x() + margins.left(),
                        rect.y() + margins.top(),
                        available,
                        height,
                    )
                )
            return margins.top() + height + margins.bottom()
        left = rect.x() + margins.left()
        top = rect.y() + margins.top()
        available_width = max(
            1, rect.width() - margins.left() - margins.right()
        )
        right_edge = left + available_width
        x, y, line_height = left, top, 0
        last_bottom = top
        spacing = self.spacing()
        for item in self._items:
            widget = item.widget()
            fill_row = False
            try:
                fill_row = bool(
                    widget is not None
                    and widget.property('_wrap_fill_row')
                )
            except (AttributeError, RuntimeError):
                fill_row = False
            hint = item.sizeHint()
            if fill_row:
                if line_height > 0:
                    y += line_height + spacing
                    line_height = 0
                width = available_width
                maximum = item.maximumSize().width()
                if maximum < 16777215:
                    width = min(width, maximum)
                height = (
                    item.heightForWidth(width)
                    if item.hasHeightForWidth() else hint.height()
                )
                if not test_only:
                    item.setGeometry(QRect(left, y, width, height))
                last_bottom = y + height
                y = last_bottom + spacing
                x = left
                continue
            width = max(0, min(hint.width(), available_width))
            height = (
                item.heightForWidth(width)
                if item.hasHeightForWidth() else hint.height()
            )
            if x > left and x + width > right_edge:
                x = left
                y += line_height + spacing
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(x, y, width, height))
            x += width + spacing
            line_height = max(line_height, height)
            last_bottom = y + line_height
        return last_bottom - rect.y() + margins.bottom()


class PclViewbox(QGraphicsView):
    """按可用宽度等比缩放内部固定布局。

    PCL 主页常用 Viewbox 把一行固定宽度（例如 4×449px）的卡片整体缩放
    到窗口宽度；只把它当成普通容器会把卡片横向压扁、纵向却撑得极高。
    """

    def __init__(self, inner: QWidget):
        super().__init__()
        self._inner = inner
        self._last_width = -1
        self._last_scale = 0.0
        self.setFrameShape(QFrame.NoFrame)
        self.setBackgroundBrush(Qt.transparent)
        self.setStyleSheet(
            "QGraphicsView { background: transparent; border: none; }"
        )
        self.viewport().setAttribute(Qt.WA_TranslucentBackground, True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.setRenderHints(
            QPainter.Antialiasing | QPainter.SmoothPixmapTransform
            | QPainter.TextAntialiasing
        )
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        # QGraphicsView 的默认 sizeHint 会等于 sceneRect，sceneRect 又被
        # 我们设成缩放后的宽度，形成“视图把自己的宽度撑大”的正反馈；
        # 皮肤页的 4 列卡片因此只显示 3 列半并向右溢出。
        self.setMinimumWidth(0)
        self.setMaximumWidth(16777215)
        scene = QGraphicsScene(self)
        self.setScene(scene)
        self._proxy = scene.addWidget(inner)
        QTimer.singleShot(0, self._fit)
        QTimer.singleShot(120, self._fit)

    def sizeHint(self) -> QSize:
        return QSize(320, max(80, self.height()))

    def minimumSizeHint(self) -> QSize:
        return QSize(0, 60)

    def _fit(self) -> None:
        try:
            hint = self._inner.sizeHint()
            available = self.viewport().width()
            if available <= 10:
                available = max(1, self.width())
            if hint.width() <= 0 or available <= 10:
                return
            scale = min(1.0, available / hint.width())
            # QWidget.sizeHint 会漏掉 MyCard 内部的 Overlay/Margin（皮肤
            # 卡片顶部会留 115px 的标题区），只按 hint 算会让 Viewbox
            # 高度比卡片实际底部少 100px，下一行正好盖住皮肤名字。
            content_height = hint.height()
            try:
                for child in self._inner.findChildren(QWidget):
                    if child is self._inner or child.isWindow():
                        continue
                    top = child.mapTo(self._inner, QPoint(0, 0)).y()
                    content_height = max(content_height, top + child.height() + 8)
            except (RuntimeError, TypeError):
                pass
            height = max(1, int(math.ceil(content_height * scale)))
            if (
                abs(scale - self._last_scale) < 0.001
                and available == self._last_width
                and self.height() == height
            ):
                return
            self._last_width = available
            self._last_scale = scale
            self._proxy.setScale(scale)
            self._proxy.setPos(0, 0)
            self.setSceneRect(0, 0, available, height)
            self.setFixedHeight(height)
        except RuntimeError:
            pass

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # 延迟到布局稳定后再算，避免拿到旧的 viewport 宽度。
        QTimer.singleShot(0, self._fit)


class PclCard(QFrame):
    """PCL MyCard：标题覆盖在内容上方，支持 CanSwap/IsSwapped。"""

    def __init__(self, ctx: RenderContext, node: XNode):
        super().__init__()
        self.ctx = ctx
        self.node = node
        self._collapsed = node.bool_attr("IsSwapped") or node.bool_attr("IsSwaped")
        self._can_swap = node.bool_attr("CanSwap")
        self._content: QWidget | None = None
        self.setObjectName("PclHomeCard")
        radius = int(_num(node.attr("CornerRadius"), ctx.theme.card_radius)
                     or ctx.theme.card_radius)
        border = (f"1px solid {ctx.theme.card_border}"
                  if ctx.theme.card_border not in {"", "transparent", "none"} else "none")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(
            f"QFrame#PclHomeCard {{ background: {ctx.theme.card_bg};"
            f" border: {border}; border-radius: {radius}px; }}"
        )
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(0)

        # 内容
        content = QWidget()
        content.setAttribute(Qt.WA_TranslucentBackground, True)
        children = node.content_children()
        # PCL 的 MyCard 继承 Grid：多个直接子元素默认都在同一格里，用
        # Margin/ZIndex 定位（modpack、skin 等页面正是这样叠放图标、标题和
        # 按钮）。只有单个子元素时才顺序排版。
        overlay = len(children) > 1
        if overlay:
            content_layout = QGridLayout(content)
            content_layout.setContentsMargins(0, 0, 0, 0)
            content_layout.setSpacing(0)
            for child in children:
                widget = build_widget(child, ctx)
                row = int(_num(child.attr("Grid.Row"), 0) or 0)
                col = int(_num(child.attr("Grid.Column"), 0) or 0)
                rowspan = int(_num(child.attr("Grid.RowSpan"), 1) or 1)
                colspan = int(_num(child.attr("Grid.ColumnSpan"), 1) or 1)
                content_layout.addWidget(
                    widget, row, col, max(1, rowspan), max(1, colspan),
                    _child_alignment(child, ctx),
                )
        else:
            content_layout = QVBoxLayout(content)
            content_layout.setContentsMargins(0, 0, 0, 0)
            content_layout.setSpacing(0)
            for child in children:
                content_layout.addWidget(build_widget(child, ctx))
            content_layout.addStretch(0)
        self._content = content
        self._grid.addWidget(content, 0, 0)

        # 标题只保留轻量的一行，不再画 PCL 的整条灰色标题栏；内容仍从
        # 标题下方开始，避免标题压住正文。
        title = ctx.resolve_text(node.attr("Title"))
        header_h = int(ctx.theme.card_header_height)
        if title and children:
            tops = [_margin_parts(child)[1] for child in children]
            if tops and all(top >= 0 for top in tops) and min(tops) < header_h:
                content_layout.setContentsMargins(0, header_h, 0, 0)
        header = QWidget()
        header.setAttribute(Qt.WA_TranslucentBackground, True)
        header.setFixedHeight(header_h)
        hl = QHBoxLayout(header)
        hl.setContentsMargins(18, 0, 18, 0)
        hl.setSpacing(6)
        if title:
            lab = QLabel(title)
            f = _font(node, ctx, ctx.theme.title_size)
            f.setBold(True)
            lab.setFont(f)
            lab.setStyleSheet(f"color: {ctx.theme.brush(1)}; background: transparent;")
            lab.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            hl.addWidget(lab, 0, Qt.AlignVCenter)
        hl.addStretch(1)
        if self._can_swap:
            self._arrow = QLabel("⌄" if self._collapsed else "⌃")
            self._arrow.setStyleSheet(
                f"color: {ctx.theme.brush(3)}; font-size: 17px; background: transparent;"
            )
            self._arrow.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            hl.addWidget(self._arrow, 0, Qt.AlignVCenter)
            header.setCursor(Qt.PointingHandCursor)
            header.mousePressEvent = lambda event: self.toggle()
        self._grid.addWidget(header, 0, 0, Qt.AlignTop)
        if not title and not self._can_swap:
            header.hide()
        if node.attr("EventType"):
            self.setCursor(Qt.PointingHandCursor)
            self.mousePressEvent = lambda event: ctx.emit(
                node.attr("EventType"), node.attr("EventData"), self
            )

        # QVBoxLayout 会把卡片压扁到视口高度；显式给最小高度，滚动区才会
        # 拥有正确的内容高度，也不会出现子控件互相覆盖。
        QTimer.singleShot(0, self._sync_min_height)
        QTimer.singleShot(120, self._sync_min_height)
        if self._collapsed:
            self._apply_collapsed()

    def toggle(self) -> None:
        if not self._can_swap:
            return
        self._collapsed = not self._collapsed
        if hasattr(self, "_arrow"):
            self._arrow.setText("⌄" if self._collapsed else "⌃")
        # QVBoxLayout 会把卡片压扁到视口高度；显式给最小高度，滚动区才会
        # 拥有正确的内容高度，也不会出现子控件互相覆盖。
        QTimer.singleShot(0, self._sync_min_height)
        QTimer.singleShot(120, self._sync_min_height)
        if self._collapsed:
            self._apply_collapsed()
        else:
            self._apply_expanded()

    def _sync_min_height(self) -> None:
        if self._collapsed or self._content is None:
            return
        try:
            lay = self._content.layout()
            width = max(1, self.width())
            need = self._content.sizeHint().height()
            if lay is not None:
                need = max(need, lay.sizeHint().height())
                try:
                    # Grid 卡片（游戏推荐/皮肤）里图片的高度由 width 决定，
                    # 只用 sizeHint 会拿到图片加载前的 24px，正文就会压到
                    # 图片上。这里按实际卡片宽度再算一次。
                    need = max(need, lay.totalHeightForWidth(width))
                except (TypeError, RuntimeError):
                    pass
            self.setMinimumHeight(max(self._min_card_height(), int(need)))
            self.updateGeometry()
        except RuntimeError:
            pass

    def _min_card_height(self) -> int:
        return 40

    def _apply_collapsed(self) -> None:
        if self._content:
            self._content.hide()
        self.setMaximumHeight(40)
        self.setMinimumHeight(40)

    def _apply_expanded(self) -> None:
        if self._content:
            self._content.show()
        self.setMaximumHeight(16777215)
        self.setMinimumHeight(max(40, self._content.sizeHint().height()))
        self.adjustSize()


class HintWidget(QFrame):
    def __init__(self, ctx: RenderContext, node: XNode):
        super().__init__()
        theme = (node.attr("Theme") or "Blue").lower()
        bg = {"blue": ctx.theme.hint_blue, "yellow": ctx.theme.hint_yellow,
              "red": ctx.theme.hint_red}.get(theme, ctx.theme.hint_blue)
        self.setStyleSheet(
            f"QFrame {{ background: {bg}; border: 1px solid {ctx.theme.card_border};"
            f" border-radius: {ctx.theme.hint_radius}px; }}"
            f" QLabel {{ color: {ctx.theme.text}; background: transparent; }}"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 7, 8, 7)
        text = QLabel(ctx.resolve_text(node.attr("Text") or xaml_text(node)))
        text.setWordWrap(True)
        text.setFont(_font(node, ctx, 12))
        lay.addWidget(text, 1)
        if node.bool_attr("CanClose"):
            close = QPushButton("×")
            close.setFixedSize(18, 18)
            close.setFlat(True)
            close.setStyleSheet("QPushButton { color: rgba(255,255,255,0.65); border:none; }")
            close.clicked.connect(self.hide)
            lay.addWidget(close, 0, Qt.AlignTop)


class ListItemWidget(QFrame):
    def __init__(self, ctx: RenderContext, node: XNode):
        super().__init__()
        self.ctx = ctx
        self.node = node
        clickable = node.attr("Type").lower() == "clickable" or node.attr("EventType")
        self.setStyleSheet(
            f"QFrame {{ background: transparent; border-radius: {ctx.theme.list_radius}px; }}"
            "QFrame:hover { background: " + ctx.theme.list_hover + "; }"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 6, 8, 6)
        lay.setSpacing(10)
        logo = node.attr("Logo")
        if logo:
            img = AsyncImageLabel(ctx, XNode("Image", {"Source": logo, "Height": "38"}))
            img.setFixedSize(40, 40)
            img.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            lay.addWidget(img, 0, Qt.AlignVCenter)
        textbox = QWidget()
        textbox.setAttribute(Qt.WA_TranslucentBackground, True)
        tl = QVBoxLayout(textbox)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(1)
        title = QLabel(ctx.resolve_text(node.attr("Title") or xaml_text(node)))
        title.setFont(_font(node, ctx, 13))
        title.setStyleSheet(f"color: {ctx.theme.text}; background: transparent;")
        title.setWordWrap(True)
        title.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        tl.addWidget(title)
        info = node.attr("Info")
        if info:
            sub = QLabel(ctx.resolve_text(info))
            sub.setFont(_font(node, ctx, 11))
            sub.setStyleSheet(f"color: {ctx.theme.muted}; background: transparent;")
            sub.setWordWrap(True)
            sub.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            tl.addWidget(sub)
        lay.addWidget(textbox, 1)
        if clickable:
            self.setCursor(Qt.PointingHandCursor)
            self.mousePressEvent = self._on_click

    def _on_click(self, _event) -> None:
        for ev_type, ev_data in _all_events(self.node):
            self.ctx.emit(ev_type, ev_data, self)


class ButtonWidget(QPushButton):
    def __init__(self, ctx: RenderContext, node: XNode, flat: bool = False):
        text = ctx.resolve_text(node.attr("Text") or xaml_text(node))
        super().__init__(text)
        self.ctx = ctx
        self.node = node
        color_type = node.attr("ColorType").lower()
        if color_type == "red":
            accent = ctx.theme.hint_red
        elif color_type == "highlight":
            accent = ctx.theme.accent
        else:
            accent = ctx.theme.button_bg
        self.setFont(_font(node, ctx, 12))
        padding = node.attr("Padding") or "12,0,12,0"
        try:
            p = [int(float(x)) for x in padding.split(",")]
            pad_css = f"{p[1]}px {p[2] if len(p) > 2 else p[0]}px"
        except Exception:
            pad_css = "0 12px"
        if flat:
            self.setFlat(True)
            self.setStyleSheet(
                f"QPushButton {{ background: transparent; color: {ctx.theme.accent};"
                f" border: none; padding: {pad_css}; text-align:left; }}"
                f"QPushButton:hover {{ color: {ctx.theme.text}; }}"
            )
        else:
            text_color = (
                ctx.theme.highlight_text
                if color_type == "highlight" else ctx.theme.button_text
            )
            self.setStyleSheet(
                f"QPushButton {{ background: {accent}; color: {text_color};"
                f" border: 1px solid {ctx.theme.card_border};"
                f" border-radius: {ctx.theme.button_radius}px;"
                f" padding: {pad_css}; }}"
                f"QPushButton:hover {{ background: {ctx.theme.button_hover}; }}"
            )
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(self._clicked)

    def _clicked(self) -> None:
        for ev_type, ev_data in _all_events(self.node):
            self.ctx.emit(ev_type, ev_data, self)


def _nested_events(node: XNode) -> list[tuple[str, str]]:
    events: list[tuple[str, str]] = []

    def scan(parent: XNode) -> None:
        for child in parent.children:
            if child.name == "CustomEvent":
                events.append((child.attr("Type"), child.attr("Data")))
            else:
                scan(child)

    scan(node)
    return events


def _all_events(node: XNode) -> list[tuple[str, str]]:
    events = _nested_events(node)
    if node.attr("EventType"):
        events.insert(0, (node.attr("EventType"), node.attr("EventData")))
    return events


class RichDocumentView(QTextBrowser):
    """FlowDocument / Paragraph / List 的富文本容器，自动长高。"""

    def __init__(self, ctx: RenderContext, node: XNode):
        super().__init__()
        self.ctx = ctx
        self.node = node
        self.setOpenExternalLinks(False)
        self.setOpenLinks(False)
        self.setFrameShape(QFrame.NoFrame)
        self.setStyleSheet(
            "QTextBrowser { background: transparent; border: none;"
            f" color: {ctx.theme.text}; padding: 0; }}"
            f"QTextBrowser a {{ color: {ctx.theme.accent}; text-decoration: none; }}"
            "QScrollBar:vertical { width: 0px; }"
            "QScrollBar:horizontal { height: 0px; }"
        )
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        pal = self.palette()
        pal.setColor(QPalette.Link, QColor(ctx.theme.accent))
        self.setPalette(pal)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.document().setDocumentMargin(0)
        self.document().setTextWidth(620)
        self.setHtml(self._html())
        self._restyle_links()
        self.anchorClicked.connect(self._on_anchor)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)
        QTimer.singleShot(0, self._fit)
        QTimer.singleShot(80, self._fit)

    def _restyle_links(self) -> None:
        """Qt 的富文本对 a 的 CSS 支持有限，直接改字符格式，统一链接颜色并去掉下划线。"""
        accent = QColor(self.ctx.theme.accent)
        doc = self.document()
        cursor = QTextCursor(doc)
        cursor.beginEditBlock()
        block = doc.begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid():
                    fmt = frag.charFormat()
                    if fmt.isAnchor():
                        href = fmt.anchorHref()
                        start, length = frag.position(), frag.length()
                        new_fmt = QTextCharFormat(fmt)
                        new_fmt.setAnchor(True)
                        new_fmt.setAnchorHref(href)
                        new_fmt.setForeground(accent)
                        new_fmt.setUnderlineStyle(QTextCharFormat.NoUnderline)
                        cursor.setPosition(start)
                        cursor.setPosition(start + length, QTextCursor.KeepAnchor)
                        cursor.setCharFormat(new_fmt)
                it += 1
            block = block.next()
        cursor.endEditBlock()

    def _on_anchor(self, url: QUrl) -> None:
        if url.scheme() != "scl-event":
            return
        token = url.path().lstrip("/")
        try:
            raw = base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode("utf-8")
            payload = json.loads(raw)
        except Exception:
            return
        self.ctx.emit(str(payload.get("type", "")), str(payload.get("data", "")), self)

    def _html(self) -> str:
        body: list[str] = []

        def walk(n: XNode) -> None:
            name = n.name
            if name == "Paragraph":
                body.append(f"<p style='{_doc_css(n, self.ctx)}'>"
                            + _inline_html(n, self.ctx) + "</p>")
                return
            if name == "List":
                tag = "ol" if n.attr("MarkerStyle") == "1" else "ul"
                body.append(f"<{tag} style='margin:4px 0 6px 0; padding-left:22px;'>")
                for c in n.content_children():
                    if c.name == "ListItem":
                        body.append("<li style='margin:2px 0;'>"
                                    + _inline_html(c, self.ctx) + "</li>")
                body.append(f"</{tag}>")
                return
            if name in {"Run", "Bold", "Underline", "LineBreak", "TextBlock",
                         "MyTextButton"}:
                body.append(_inline_html(n, self.ctx))
                return
            for c in n.content_children():
                walk(c)

        walk(self.node)
        text = "".join(body) or html.escape(self.ctx.resolve_text(xaml_text(self.node)))
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br/>")
        return (
            f"<div style='font-family:\"Microsoft YaHei UI\", \"Microsoft YaHei\", sans-serif;"
            f" font-size:14px; color:{self.ctx.theme.text}; line-height:1.65;'>"
            f"{text}</div>"
        )

    def _fit(self) -> None:
        # 卡片宽度可以到 1000+；正文不要跟着拉满，否则阅读行长太长。
        try:
            width = min(820, max(280, self.viewport().width(), self.width()))
            self.document().setTextWidth(width)
            h = int(self.document().size().height()) + 6
            self.setFixedHeight(max(24, h))
        except RuntimeError:
            # 页面切换时 QTimer 可能落在已 deleteLater 的控件上。
            pass

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        QTimer.singleShot(0, self._fit)


def _doc_css(node: XNode, ctx: RenderContext, base_size: int = 14) -> str:
    style = ctx.style_for(node.name, _style_key(node.attr("Style")))
    size = _num(node.attr("FontSize"), None)
    if size is None:
        size = _num(style.get("FontSize"), base_size) or base_size
    weight = (node.attr("FontWeight") or style.get("FontWeight") or "").lower()
    bold = "font-weight:700;" if weight in {"bold", "600", "700", "800", "900"} else ""
    color = _text_color(node.attr("Foreground") or style.get("Foreground"),
                        ctx, ctx.theme.text)
    margin = node.attr("Margin") or style.get("Margin") or ""
    css = f"font-size:{int(round(size))}px; color:{color}; {bold}"
    if margin:
        parts = [p.strip() for p in margin.replace(" ", ",").split(",") if p.strip()]
        try:
            if len(parts) == 4:
                css += f"margin:{parts[0]}px {parts[1]}px {parts[2]}px {parts[3]}px;"
            elif len(parts) == 2:
                css += f"margin:{parts[0]}px {parts[1]}px;"
            elif len(parts) == 1:
                css += f"margin:{parts[0]}px;"
        except ValueError:
            pass
    align = (node.attr("TextAlignment") or "").lower()
    if align in {"center", "right"}:
        css += f"text-align:{align};"
    return css


def _inline_html(node: XNode, ctx: RenderContext) -> str:
    def render(n: XNode) -> str:
        if n.name == "LineBreak":
            return "<br/>"
        if n.name == "Bold":
            return "<b>" + render_children(n) + "</b>"
        if n.name == "Underline":
            return "<u>" + render_children(n) + "</u>"
        if n.name == "MyTextButton":
            text = html.escape(ctx.resolve_text(n.attr("Text") or xaml_text(n)))
            event_type = n.attr("EventType")
            event_data = n.attr("EventData")
            if event_type and event_type != "None":
                payload = json.dumps({"type": event_type, "data": event_data},
                                     ensure_ascii=False).encode("utf-8")
                token = base64.urlsafe_b64encode(payload).decode("ascii")
                href = "scl-event://event/" + token
                return (f"<a href='{html.escape(href, quote=True)}'"
                        f" style='color:{ctx.theme.accent}; text-decoration:none;'>"
                        f"{text}</a>")
            return text
        style = _doc_css(n, ctx, 14)
        out = html.escape(ctx.resolve_text(n.attr("Text") or n.text or ""))
        children = render_children(n)
        if children:
            out += children
        if n.name in {"Run", "TextBlock"} and (n.attr("FontSize") or n.attr("Foreground")):
            return f"<span style='{style}'>{out}</span>"
        return out

    def render_children(n: XNode) -> str:
        return "".join(render(c) for c in n.content_children())

    return render(node).replace("\n", "<br/>")


# ---------------------------------------------------------------------------
# 布局
# ---------------------------------------------------------------------------

def _resolve_resource(value: str, ctx: RenderContext) -> str:
    m = re.fullmatch(
        r"\{StaticResource\s+([^}]+)\}", str(value or "").strip()
    )
    if not m:
        return value
    return ctx.resources.get(m.group(1).strip(), value)


def build_widget(node: XNode, ctx: RenderContext) -> QWidget:
    name = node.name
    if name in {"Style", "Resources", "ResourceDictionary", "DataTemplate",
                "Setter", "ColumnDefinition", "RowDefinition", "CustomEvent",
                "Grid.ColumnDefinitions", "Grid.RowDefinitions",
                "CustomEventService.Events"}:
        return QWidget()

    # 应用样式表中的默认属性和具名样式（节点自身属性优先）
    merged = dict(node.attrs)
    for k, v in ctx.style_for(name, _style_key(node.attr("Style"))).items():
        merged.setdefault(k, v)
    styled = XNode(node.tag, merged, node.text, node.children)
    for key, value in list(styled.attrs.items()):
        if key != "Style":
            # 先解析 StaticResource，再解析 {variable:名称:默认值}。
            # 很多 PCL 页面用 Visibility/TextWrapping/HorizontalAlignment
            # 的变量默认值控制初始状态，不解析会导致互斥面板同时显示。
            styled.attrs[key] = ctx.resolve_attr(
                _resolve_resource(value, ctx)
            )

    if name == "MyCard":
        w = PclCard(ctx, styled)
    elif name == "MyHint":
        w = HintWidget(ctx, styled)
    elif name in {"MyButton", "MyTextButton"}:
        w = ButtonWidget(ctx, styled, flat=(name == "MyTextButton"))
    elif name in {"MyIconButton", "MyIconTextButton"}:
        # 图标按钮先使用文字按钮，尽量保留可点击性；Logo 路径不强行解析。
        w = ButtonWidget(ctx, styled, flat=(name == "MyIconTextButton"))
    elif name == "MyListItem":
        w = ListItemWidget(ctx, styled)
    elif name in {"MyImage", "Image"}:
        w = AsyncImageLabel(ctx, styled)
    elif name in {"TextBlock", "Run", "Bold", "Underline"}:
        label = PclLabel()
        label.setTextFormat(Qt.RichText)
        html_text = _text_html(styled, ctx)
        # XAML 里换行/缩进保留到文本开头时，QLabel 会多出莫名其妙的首行
        # 空格；去掉开头的空白和 <br/>。
        html_text = re.sub(
            r"^(?:\s|<br\s*/?>)+", "", html_text, flags=re.I
        )
        label.setText(html_text)
        label.setFont(_font(styled, ctx, 13))
        plain = html.unescape(
            re.sub(r"<[^>]+>", "", label.text() or "")
        ).lstrip()
        # WPF TextBlock 默认 NoWrap；只有显式 Wrap 才换行。默认换行会
        # 让水平 StackPanel 里的短标签被压成多行并与相邻按钮重叠。
        wrap = (
            styled.attr("TextWrapping").lower()
            in {"wrap", "wrapwithoverflow"}
        )
        clamped = False
        long_wrap_text = (
            ctx.wrap_depth > 0
            and len(plain) * max(8, label.font().pixelSize()) > 1400
        )
        if long_wrap_text:
            # 长简介固定收在 2 行；页面变量已经要求 Wrap 时则以展开
            # 状态开始。不要写死最小宽度，否则侧栏展开/窗口缩窄时会
            # 撑破滚动区，右侧文字和按钮被裁掉。
            label.set_clamped_text(plain, 2, expanded=wrap)
            label.setMinimumWidth(0)
            label.setSizePolicy(
                QSizePolicy.Expanding, QSizePolicy.Preferred
            )
            label.setProperty('_wrap_fill_row', True)
            wrap = True
            clamped = True
        else:
            label.setWordWrap(wrap)
        if not wrap:
            if '<' not in (label.text() or ''):
                label.set_elide_text(plain)
                full_width = label.fontMetrics().horizontalAdvance(plain)
                if full_width <= 220:
                    # 短标签（“主页”“刷新”等）不应被挤成省略号；
                    # 长标题仍保留省略显示。
                    label.setMinimumWidth(full_width + 2)
                if not styled.attr("ToolTip"):
                    label.setToolTip(plain)
        fg = _text_color(styled.attr("Foreground") or ctx.style_for(name).get("Foreground"),
                         ctx, ctx.theme.text)
        if (
            getattr(label, '_elide_source', '')
            or getattr(label, '_clamp_source', '')
        ):
            label.set_elide_color(fg)
        al = _alignment(
            styled.attr("TextAlignment") or styled.attr("HorizontalAlignment")
        )
        # WPF TextBlock 默认从顶部排版；此前统一 AlignVCenter 会让
        # 叠层卡片里被拉伸到整卡高度的标题垂直居中，压到描述文字上。
        val = (
            _v_alignment(styled.attr("VerticalAlignment"))
            if styled.attr("VerticalAlignment") else Qt.AlignTop
        )
        label.setAlignment(al | val)
        label.setStyleSheet(
            f"color: {fg}; background: transparent; border: none;"
        )
        if label.font().pointSizeF() >= 18:
            shadow = QGraphicsDropShadowEffect(label)
            shadow.setBlurRadius(8)
            shadow.setOffset(0, 1)
            shadow.setColor(QColor(0, 0, 0, 150))
            label.setGraphicsEffect(shadow)
        w = label
    elif name in {"FlowDocument", "FlowDocumentScrollViewer", "Paragraph", "List"}:
        w = RichDocumentView(ctx, styled)
    elif name == "TabControl":
        w = _build_tabcontrol(styled, ctx)
    elif name == "TabItem":
        w = _build_stack(styled, ctx)
    elif name == "StackPanel":
        w = _build_stack(styled, ctx)
    elif name == "WrapPanel":
        w = QWidget()
        w.setAttribute(Qt.WA_TranslucentBackground, True)
        fl = FlowLayout(
            w, spacing=6, preferred_row=ctx.wrap_depth > 0
        )
        fl.setContentsMargins(*_margin_parts(styled))
        ctx.wrap_depth += 1
        try:
            for child in styled.content_children():
                child_widget = build_widget(child, ctx)
                _inherit_fill_row(w, child_widget)
                fl.addWidget(child_widget)
        finally:
            ctx.wrap_depth -= 1
        w.setLayout(fl)
    elif name == "UniformGrid":
        w = _build_uniform_grid(styled, ctx)
    elif name == "Grid":
        w = _build_grid(styled, ctx)
    elif name == "Border":
        w = _build_border(styled, ctx)
    elif name == "GroupBox":
        w = _build_groupbox(styled, ctx)
    elif name == "ScrollViewer":
        w = QScrollArea()
        w.setWidgetResizable(True)
        w.setFrameShape(QFrame.NoFrame)
        w.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        inner = QWidget()
        inner.setAttribute(Qt.WA_TranslucentBackground, True)
        il = QVBoxLayout(inner)
        il.setContentsMargins(0, 0, 0, 0)
        for child in styled.content_children():
            child_widget = build_widget(child, ctx)
            _inherit_fill_row(inner, child_widget)
            il.addWidget(child_widget)
        w.setWidget(inner)
        _inherit_fill_row(w, inner)
    elif name == "Viewbox":
        inner = QWidget()
        inner.setAttribute(Qt.WA_TranslucentBackground, True)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        for child in styled.content_children():
            child_widget = build_widget(child, ctx)
            _inherit_fill_row(inner, child_widget)
            lay.addWidget(child_widget)
        w = PclViewbox(inner)
    elif name == "Rectangle":
        w = QFrame()
        w.setAttribute(Qt.WA_StyledBackground, True)
        w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        bg = _color(styled.attr("Fill") or styled.attr("Background"), ctx, "transparent")
        grad = _gradient_css(styled, ctx)
        w.setStyleSheet(f"QFrame {{ background: {grad or bg}; border: none; }}")
    elif name == "Line":
        w = QFrame()
        w.setFrameShape(QFrame.HLine)
        w.setStyleSheet(f"QFrame {{ color: {ctx.theme.card_border}; }}")
    elif name == "TextBox":
        if styled.bool_attr("AcceptsReturn"):
            w = QTextEdit()
            w.setPlainText(ctx.resolve_text(styled.attr("Text")))
        else:
            w = QLineEdit(ctx.resolve_text(styled.attr("Text")))
    elif name in {"ContentControl", "ContentPresenter"}:
        w = QWidget()
        w.setAttribute(Qt.WA_TranslucentBackground, True)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        for child in styled.content_children():
            child_widget = build_widget(child, ctx)
            _inherit_fill_row(w, child_widget)
            lay.addWidget(child_widget)
    elif name in {"Path", "Geometry", "ImageBrush", "LinearGradientBrush",
                  "GradientStop", "DropShadowEffect", "TextBlock.Effect",
                  "Rectangle.Fill", "Border.Background"}:
        w = QWidget()
        w.hide()
    else:
        # 未知标签：有内容就按垂直容器渲染，避免整页空白。
        if styled.content_children():
            ctx.warnings.append(f"未支持的标签：{name}")
            w = _build_stack(styled, ctx)
        else:
            w = QWidget()
            w.hide()

    _apply_common(w, styled, ctx)
    if name == "Rectangle" and (_num(styled.attr("Width"), 0) or 0) > 1280:
        # PCL 常用 Width=2000 的 Rectangle 做整行渐变横幅；不要把它
        # 固定在 1280，否则右侧会留下一条没有渐变的空白。
        w.setMinimumWidth(0)
        w.setMaximumWidth(16777215)
        w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    if (
        name == "Border"
        and styled.attr("Height")
        and styled.content_children()
        and not styled.attr("MaxHeight")
    ):
        # PCL 主页常用 Height=100 的彩条包住两行大标题；不同字体下
        # 固定高度会裁掉文字，这里把 Height 当作最小高度，允许自然撑开。
        height = _num(styled.attr("Height"))
        if height:
            w.setMinimumHeight(max(1, int(height)))
            w.setMaximumHeight(16777215)
    if (
        name == "MyCard"
        and styled.attr("Height")
        and not styled.attr("MaxHeight")
        and not getattr(w, "_collapsed", False)
    ):
        # Qt 字体行高略大于 WPF；固定卡片高度会把第二行按钮裁掉，
        # 这里允许卡片按内容自然长高。
        height = _num(styled.attr("Height"))
        if height:
            w.setMinimumHeight(max(1, int(height)))
            w.setMaximumHeight(16777215)
    # PCL 会写 Height=17/18 这种按 WPF 字体行高算的固定值；Qt 的
    # 微软雅黑行高更大，直接固定会把标题/按钮文字裁掉一截。
    fixed_width = (
        w.maximumWidth() < 16777215
        and w.minimumWidth() == w.maximumWidth()
    )
    fixed_height = (
        w.maximumHeight() < 16777215
        and w.minimumHeight() == w.maximumHeight()
    )
    if isinstance(w, PclLabel):
        if fixed_height:
            need = w.fontMetrics().height() + 2
            if w.maximumHeight() < need:
                w.setFixedHeight(need)
    elif isinstance(w, QPushButton) and w.text().strip():
        need_w = w.fontMetrics().horizontalAdvance(w.text()) + 16
        need_h = w.fontMetrics().height() + 6
        if fixed_width:
            if w.maximumWidth() < need_w:
                w.setFixedWidth(need_w)
        elif w.minimumWidth() < need_w:
            w.setMinimumWidth(need_w)
        if fixed_height:
            if w.maximumHeight() < need_h:
                w.setFixedHeight(need_h)
        elif w.minimumHeight() < need_h:
            w.setMinimumHeight(need_h)
    opacity = _num(styled.attr("Opacity"), 1.0)
    if opacity is not None and 0 <= opacity < 1:
        # 子控件的 Opacity 在 WPF 里作用于整个元素；Opacity=0 的
        # “查看大图”按钮不能只靠 setWindowOpacity（对子控件无效）。
        effect = QGraphicsOpacityEffect(w)
        effect.setOpacity(float(opacity))
        w.setGraphicsEffect(effect)
    ctx.tick()
    # PCL 的 Margin 常为负值（重叠布局）；这里只保留正值，避免 Qt 布局报错。
    wrapped = _wrap_margin(w, styled)
    if styled.attr("Visibility").lower() in {"collapsed", "hidden"}:
        # 必须隐藏最外层 wrapper；只隐藏内部控件时，Margin wrapper 仍会
        # 在布局里占一整块空白（壁纸页的多张日期卡片会叠出上百像素）。
        w.hide()
        wrapped.hide()
    return wrapped


def _build_tabcontrol(node: XNode, ctx: RenderContext) -> QWidget:
    """PCL TabControl：只显示当前 tab，标题栏用主题色。"""
    tabs = [c for c in node.content_children() if c.name == "TabItem"]
    if not tabs:
        return _build_stack(node, ctx)

    tw = QTabWidget()
    tw.setDocumentMode(True)
    tw.setUsesScrollButtons(False)
    tw.setStyleSheet(
        "QTabWidget::pane { border: none; background: transparent; }"
        "QTabBar::tab { background: transparent; color: " + ctx.theme.muted + ";"
        " padding: 9px 18px; margin-right: 4px; border: none;"
        " border-bottom: 2px solid transparent; font-size: 14px; }"
        "QTabBar::tab:hover { color: " + ctx.theme.text + "; }"
        "QTabBar::tab:selected { color: " + ctx.theme.accent + ";"
        " border-bottom: 2px solid " + ctx.theme.accent + "; }"
    )
    for tab in tabs:
        header = ctx.resolve_text(tab.attr("Header") or tab.attr("Title") or "")
        page = QWidget()
        page.setAttribute(Qt.WA_TranslucentBackground, True)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        for child in tab.content_children():
            lay.addWidget(build_widget(child, ctx))
        lay.addStretch(0)
        tw.addTab(page, header)

    index = _num(node.attr("SelectedIndex"), 0)
    if index is not None and 0 <= int(index) < tw.count():
        tw.setCurrentIndex(int(index))
    tw.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
    return tw


def _build_stack(node: XNode, ctx: RenderContext) -> QWidget:
    w = QWidget()
    w.setAttribute(Qt.WA_TranslucentBackground, True)
    orientation = node.attr("Orientation").lower()
    if orientation == "horizontal":
        lay = QHBoxLayout(w)
    else:
        lay = QVBoxLayout(w)
    lay.setContentsMargins(*_margin_parts(node))
    lay.setSpacing(0)
    for child in node.content_children():
        widget = build_widget(child, ctx)
        _inherit_fill_row(w, widget)
        # StackPanel 里 HorizontalAlignment=Center/Right 是页面排版的一
        # 部分（访问验证页的验证码、输入框、提交按钮都靠它居中）。
        # 之前统一 addWidget 会让这些元素贴左边，看起来像布局坏掉。
        halign = _alignment(child.attr("HorizontalAlignment"))
        valign = _v_alignment(child.attr("VerticalAlignment"))
        align = valign if orientation == "horizontal" else halign
        # 居中的 Wrap 文本不能直接带 AlignHCenter 塞进布局：布局只会
        # 给 sizeHint 宽度，长句会被裁成“如果验证通过后还”。让 wrapper
        # 占满行宽，把居中放到 QLabel 自己身上。
        inner_label = widget if isinstance(widget, PclLabel) else None
        if (orientation != "horizontal" and align and inner_label is not None
                and inner_label.wordWrap()):
            inner_label.setAlignment(align | Qt.AlignVCenter)
            lay.addWidget(widget)
        elif align:
            lay.addWidget(widget, 0, align)
        else:
            lay.addWidget(widget)
    lay.addStretch(0)
    return w


def _build_uniform_grid(node: XNode, ctx: RenderContext) -> QWidget:
    """PCL UniformGrid：固定列数的等宽网格。"""

    children = node.content_children()
    columns = int(_num(node.attr("Columns"), 2) or 2)
    columns = max(1, columns)
    w = QWidget()
    w.setAttribute(Qt.WA_TranslucentBackground, True)
    w.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
    grid = QGridLayout(w)
    grid.setContentsMargins(*_margin_parts(node))
    grid.setSpacing(6)
    for index, child in enumerate(children):
        widget = build_widget(child, ctx)
        _inherit_fill_row(w, widget)
        widget.setSizePolicy(widget.sizePolicy().horizontalPolicy(),
                             QSizePolicy.Maximum)
        grid.addWidget(widget, index // columns, index % columns)
    for column in range(columns):
        grid.setColumnStretch(column, 1)
    return w


def _build_grid(node: XNode, ctx: RenderContext) -> QWidget:
    w = QWidget()
    w.setAttribute(Qt.WA_TranslucentBackground, True)
    grid = QGridLayout(w)
    grid.setContentsMargins(*_margin_parts(node))
    grid.setSpacing(4)
    cols: list[str] = []
    rows: list[str] = []
    for prop in node.property_children("ColumnDefinitions"):
        for c in prop.children_named("ColumnDefinition"):
            cols.append(c.attr("Width"))
    for prop in node.property_children("RowDefinitions"):
        for r in prop.children_named("RowDefinition"):
            rows.append(r.attr("Height"))
    ncols = max(1, len(cols))
    nrows = max(1, len(rows))
    for i, c in enumerate(cols):
        width = c.strip()
        if not width:
            # WPF ColumnDefinition 默认 Width="1*"
            grid.setColumnStretch(i, 1)
        elif width.endswith("*"):
            try:
                grid.setColumnStretch(i, max(1, int(float(width[:-1] or "1"))))
            except ValueError:
                grid.setColumnStretch(i, 1)
        elif width.lower() != "auto":
            px = _num(width)
            if px:
                grid.setColumnMinimumWidth(i, int(px))
    for i, r in enumerate(rows):
        height = r.strip()
        if not height:
            # WPF RowDefinition 默认 Height="1*"
            grid.setRowStretch(i, 1)
        elif height.endswith("*"):
            try:
                grid.setRowStretch(i, max(1, int(float(height[:-1] or "1"))))
            except ValueError:
                grid.setRowStretch(i, 1)
        elif height.lower() != "auto":
            px = _num(height)
            if px:
                grid.setRowMinimumHeight(i, int(px))
    for child in node.content_children():
        widget = build_widget(child, ctx)
        _inherit_fill_row(w, widget)
        # Grid 里的卡片应当等高；MyCard 默认 Maximum 会让第一张卡高、
        # 第二张卡矮，行尾留下明显空洞（游戏推荐页）。
        cards = [widget] if isinstance(widget, PclCard) else widget.findChildren(PclCard)
        for card in cards:
            card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        if cards:
            widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        row = max(0, int(_num(child.attr("Grid.Row"), 0) or 0))
        col = max(0, int(_num(child.attr("Grid.Column"), 0) or 0))
        # 没有定义 ColumnDefinitions/RowDefinitions 时，PCL 的
        # Grid.Column=1 不会凭空多出一列空白；钳制到已定义的最后一列。
        if not rows:
            row = 0
        elif row >= len(rows):
            row = len(rows) - 1
        if not cols:
            col = 0
        elif col >= len(cols):
            col = len(cols) - 1
        rowspan = int(_num(child.attr("Grid.RowSpan"), 1) or 1)
        colspan = int(_num(child.attr("Grid.ColumnSpan"), 1) or 1)
        grid.addWidget(
            widget, row, col,
            max(1, rowspan), max(1, colspan),
            _child_alignment(child, ctx),
        )
        z = _num(child.attr("Panel.ZIndex"))
        if z:
            widget.raise_()
    return w


class ImageBackgroundFrame(QFrame):
    """Border 的 ImageBrush 背景：等比裁切填满，不拉伸变形。"""

    def __init__(self, ctx: RenderContext, source: str, radius: int,
                 border: str, thickness: int, bg: str = "transparent"):
        super().__init__()
        self.ctx = ctx
        self.source = source
        self.radius = max(0, int(radius))
        self.border = border
        self.thickness = max(0, int(thickness))
        self.bg = bg
        self._pixmap = QPixmap()
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.ctx.image_loader.load(self.ctx.resolve_url(source), self._on_image,
                                   base_dir=self.ctx.base_dir)

    def _on_image(self, pm: QPixmap) -> None:
        try:
            if not pm.isNull():
                self._pixmap = pm
                self.update()
        except RuntimeError:
            pass

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(0, 0, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, self.radius, self.radius)
        p.setClipPath(path)
        p.fillRect(rect, QColor(self.bg) if self.bg not in ("", "transparent") else Qt.transparent)
        if not self._pixmap.isNull():
            pm = self._pixmap.scaled(self.size(), Qt.KeepAspectRatioByExpanding,
                                     Qt.SmoothTransformation)
            x = (self.width() - pm.width()) // 2
            y = (self.height() - pm.height()) // 2
            p.drawPixmap(x, y, pm)
        p.setClipping(False)
        if self.thickness:
            pen = QColor(self.border)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect, self.radius, self.radius)
        p.end()


def _brush_image(node: XNode) -> str:
    """从 Border.Background / Rectangle.Fill 里找 ImageBrush 的 ImageSource。"""
    for child in node.children:
        if child.name in {"ImageBrush", "ImageBrush.Fill"}:
            src = child.attr("ImageSource") or child.attr("Source")
            if src:
                return src
        for sub in child.children:
            if sub.name in {"ImageBrush", "ImageBrush.Fill"}:
                src = sub.attr("ImageSource") or sub.attr("Source")
                if src:
                    return src
    return ""


def _gradient_css(node: XNode, ctx: RenderContext) -> str:
    """把 Rectangle.Fill 里的 LinearGradientBrush 转成 Qt 样式表。"""
    def find_brush(n: XNode):
        for c in n.children:
            if c.name in {"Rectangle.Fill", "Fill"}:
                for b in c.children:
                    if b.name == "LinearGradientBrush":
                        return b
            if c.name == "LinearGradientBrush":
                return c
        return None

    brush = find_brush(node)
    if brush is None:
        return ""
    stops = [c for c in brush.children if c.name == "GradientStop"]
    if not stops:
        return ""
    parts = []
    for stop in stops:
        color = _color(stop.attr("Color"), ctx, "")
        offset = _num(stop.attr("Offset"), 0) or 0
        if color:
            parts.append(f"stop:{max(0.0, min(1.0, offset)):.3f} {color}")
    if not parts:
        return ""
    return "qlineargradient(x1:0, y1:0, x2:1, y2:1, " + ", ".join(parts) + ")"


def _build_border(node: XNode, ctx: RenderContext) -> QWidget:
    raw_bg = (node.attr("Background") or "").strip()
    if raw_bg == "{DynamicResource ColorBrush8}":
        # Brush8 同时被页面用作图片上的亮色标题和按钮底板背景：
        # 深色主题下背景用深色半透明，文字仍用亮色，避免白底白字。
        bg = ctx.theme.brush8_bg
    else:
        bg = _color(raw_bg, ctx, "transparent")
    border = _color(node.attr("BorderBrush"), ctx, ctx.theme.card_border)
    radius = _num(node.attr("CornerRadius"), 0) or 0
    thick = node.attr("BorderThickness") or "1"
    try:
        bt = max(0, int(float(thick.split(",")[0])))
    except ValueError:
        bt = 1
    image = _brush_image(node)
    if image:
        w = ImageBackgroundFrame(ctx, image, int(radius), border, bt, bg)
    else:
        w = QFrame()
        w.setAttribute(Qt.WA_StyledBackground, True)
        w.setStyleSheet(
            f"QFrame {{ background: {bg}; border: {bt}px solid {border};"
            f" border-radius: {int(radius)}px; }}"
        )
    children = node.content_children()
    opacity = _num(node.attr("Opacity"), 1.0)
    if not children and opacity is not None and 0 <= opacity < 1:
        # 壁纸页用半透明 Border 给按钮垫底；setWindowOpacity 对子控件
        # 无效，这里只对无内容的纯背景 Border 使用图形透明度。
        effect = QGraphicsOpacityEffect(w)
        effect.setOpacity(float(opacity))
        w.setGraphicsEffect(effect)
    lay = QVBoxLayout(w)
    # Border.Padding 在 WPF 里是内边距；不少主页用它给横幅/提示留呼吸空间。
    lay.setContentsMargins(*_padding_parts(node))
    for child in children:
        child_widget = build_widget(child, ctx)
        _inherit_fill_row(w, child_widget)
        lay.addWidget(child_widget)
    return w


def _build_groupbox(node: XNode, ctx: RenderContext) -> QWidget:
    title = ctx.resolve_text(node.attr("Header") or node.attr("Title"))
    w = QGroupBox(title)
    w.setStyleSheet(
        f"QGroupBox {{ color: {ctx.theme.text}; border: 1px solid {ctx.theme.card_border};"
        f" border-radius: 6px; margin-top: 10px; padding-top: 8px; }}"
        f"QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 3px; }}"
    )
    lay = QVBoxLayout(w)
    lay.setContentsMargins(8, 12, 8, 8)
    for child in node.content_children():
        lay.addWidget(build_widget(child, ctx))
    return w


# ---------------------------------------------------------------------------
# 文档入口
# ---------------------------------------------------------------------------

def _find_content_nodes(root: XNode) -> list[XNode]:
    if root.tag == "root":
        return [c for c in root.content_children()]
    return [root]


def _collect_styles(root: XNode, ctx: RenderContext) -> None:
    """收集 Resources 里的样式：无 key 的做默认样式，有 key 的做具名样式。"""
    def normalize_target(value: str) -> str:
        value = (value or "").strip()
        m = re.search(r"Type\s+([A-Za-z0-9_.]+)", value)
        return m.group(1) if m else value

    def scan(node: XNode) -> None:
        for child in node.children:
            key = (child.attr("x:Key") or child.attr("x_Key")
                   or child.attr("Key") or "").strip()
            if key and child.name in {
                "String", "Int32", "Int64", "Double", "Boolean",
            }:
                value = (child.text or child.attr("Value") or "").strip()
                if value:
                    ctx.resources[key] = value
            if child.name == "Style" and child.attr("TargetType"):
                target = normalize_target(child.attr("TargetType"))
                props: dict[str, str] = {}
                for s in child.children:
                    if s.name == "Setter":
                        prop = s.attr("Property")
                        val = s.attr("Value")
                        if prop and val:
                            props[prop] = val
                if props:
                    bucket = ctx.keyed_styles if key else ctx.styles
                    bucket[target if not key else key] = {
                        **bucket.get(target if not key else key, {}), **props
                    }
            scan(child)
    scan(root)


class PclRenderRoot(QWidget):
    """主页内容根节点。

    WrapPanel/自适应网格的 sizeHint 是按“最窄一列”算出来的，直接拿
    sizeHint 设置最小高度会让页面底部多出几千像素空白。这里在每次宽度
    变化后按 heightForWidth(实际宽度) 重新计算，既避免 QScrollArea 压缩
    内容，也不会产生虚假的滚动范围。
    """

    def _sync_content_height(self) -> None:
        layout = self.layout()
        if layout is None:
            return
        height = -1
        try:
            height = layout.heightForWidth(self.width())
        except (RuntimeError, TypeError):
            height = -1
        if height <= 0:
            try:
                height = self.sizeHint().height()
            except RuntimeError:
                return
        target = max(120, int(height))
        try:
            if self.minimumHeight() != target:
                self.setMinimumHeight(target)
        except RuntimeError:
            pass

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_content_height()


def render_document(root: XNode, ctx: RenderContext) -> QWidget:
    _collect_styles(root, ctx)
    view = PclRenderRoot()
    view.setAttribute(Qt.WA_TranslucentBackground, True)
    layout = QVBoxLayout(view)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    for node in _find_content_nodes(root):
        layout.addWidget(build_widget(node, ctx))
    layout.addStretch(0)
    # 初始宽度未知（通常是 640），先给一个安全下限；真正的高度在
    # resizeEvent 里按宿主宽度更新。
    view.setMinimumHeight(120)

    def _refresh_min_height() -> None:
        try:
            view._sync_content_height()
        except RuntimeError:
            # 页面在延迟回调前已被切换/销毁。
            pass

    QTimer.singleShot(0, _refresh_min_height)
    QTimer.singleShot(120, _refresh_min_height)
    return view


# ---------------------------------------------------------------------------
# 默认事件（没有宿主事件处理器时）
# ---------------------------------------------------------------------------

def default_event_handler(
    ctx: RenderContext, event_type: str, data: str,
    source: QWidget | None = None,
) -> None:
    raw = (data or "").replace("\\n", "\n")
    args = raw.split("|")
    if event_type == "打开网页":
        url = raw.replace("\\", "/")
        if url.startswith(("http://", "https://")):
            QDesktopServices.openUrl(QUrl(url))
        else:
            QMessageBox.warning(None, "主页事件", "EventData 必须是一个 http/https 网址。")
    elif event_type == "弹出窗口":
        title = args[0] if args else "提示"
        body = "|".join(args[1:]) if len(args) > 1 else ""
        QMessageBox.information(None, ctx.resolve_text(title), ctx.resolve_text(body))
    elif event_type == "弹出提示":
        QMessageBox.information(None, "提示", ctx.resolve_text(raw))
    elif event_type == "复制文本":
        QApplication.clipboard().setText(raw)
    elif event_type in {"刷新主页", "刷新页面"}:
        if ctx.reload_callback:
            ctx.reload_callback()
    elif event_type == "打开帮助":
        # PCL 的“打开帮助”既可能打开网页，也可能打开本地帮助文件。
        if raw.startswith(("http://", "https://")):
            QDesktopServices.openUrl(QUrl(raw))
        elif raw:
            QMessageBox.warning(None, "主页事件", "该主页尝试打开本地文件，已由 SCL 安全策略拦截。")
    elif event_type in {"打开文件"}:
        # 默认只允许 PCL 目录内的文件，外部路径需要宿主二次确认。
        QMessageBox.warning(None, "主页事件", "该主页尝试打开本地文件，已由 SCL 安全策略拦截。")
    elif event_type in {"修改变量", "写入变量"}:
        if len(args) >= 2:
            ctx.variables[args[0]] = args[1]
            if ctx.variable_changed:
                ctx.variable_changed(args[0], args[1])
            elif ctx.reload_callback:
                ctx.reload_callback()
    elif event_type in {"修改设置", "写入设置"}:
        if len(args) >= 2:
            ctx.setup[args[0]] = args[1]
    elif event_type == "启动游戏":
        if ctx.launch_callback:
            ctx.launch_callback(args[0] if args else "", args[1] if len(args) > 1 else "")
    elif event_type == "切换页面":
        if ctx.page_callback:
            ctx.page_callback(args[0] if args else "", args[1] if len(args) > 1 else "")
    elif event_type == "下载文件":
        try:
            from ui.pcl_home.downloads import request_homepage_download
            parent = (
                source.window() if source is not None
                else QApplication.activeWindow()
            )
            result = request_homepage_download(raw, parent)
            if result is None:
                QMessageBox.warning(
                    parent, "主页事件",
                    "EventData 需要是“http/https 下载地址|文件名”。",
                )
        except Exception as exc:
            QMessageBox.warning(
                source.window() if source is not None else None,
                "主页事件", f"无法启动下载：{exc}",
            )
    elif event_type == "执行命令":
        QMessageBox.warning(None, "主页事件", "出于安全考虑，主页不能直接执行系统命令。")
    else:
        QMessageBox.information(None, "主页事件", f"未实现的事件：{event_type}")
