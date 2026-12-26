'''平安夜、圣诞节与跨年期间的雪花粒子及圣诞界面装饰。'''

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QTimer, Qt
from PySide6.QtGui import (
    QColor, QLinearGradient, QPainter, QPainterPath, QPalette, QPen, QPixmap,
    QPolygonF, QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from ui.refresh_rate import RefreshRateWatcher, frame_interval_ms


@dataclass
class _Flake:
    x: float
    y: float
    radius: float
    speed: float
    sway: float
    phase: float
    alpha: int
    spin: float
    crystal: bool


def _star_polygon(cx, cy, outer, inner, points=5, rotation=-math.pi / 2):
    polygon = QPolygonF()
    total = max(3, int(points)) * 2
    for index in range(total):
        radius = outer if index % 2 == 0 else inner
        angle = rotation + index * math.pi / max(1, int(points))
        polygon.append(
            QPointF(
                cx + math.cos(angle) * radius,
                cy + math.sin(angle) * radius,
            )
        )
    return polygon


def _draw_christmas_tree(painter, cx, base_y, height, light=False):
    height = max(18.0, float(height))
    trunk_h = max(4.0, height * 0.13)
    trunk_w = max(3.0, height * 0.06)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(101, 66, 40, 230))
    painter.drawRoundedRect(
        QRectF(cx - trunk_w / 2, base_y - trunk_h, trunk_w, trunk_h + 2),
        1.5, 1.5,
    )
    foliage_bottom = base_y - trunk_h
    foliage_h = max(12.0, height - trunk_h)
    top = foliage_bottom - foliage_h
    tiers = (
        (foliage_bottom, foliage_bottom - foliage_h * 0.54, foliage_h * 0.34),
        (foliage_bottom - foliage_h * 0.24,
         foliage_bottom - foliage_h * 0.76, foliage_h * 0.27),
        (foliage_bottom - foliage_h * 0.48, top, foliage_h * 0.20),
    )
    snow_alpha = 120 if light else 78
    for index, (y_bottom, y_apex, half_width) in enumerate(tiers):
        gradient = QLinearGradient(
            cx - half_width, y_apex, cx + half_width, y_bottom
        )
        dense_alpha = 232 if not light else 240
        gradient.setColorAt(
            0.0, QColor(38, 131, 82, dense_alpha - 6)
        )
        gradient.setColorAt(
            0.55, QColor(23, 101, 62, dense_alpha)
        )
        gradient.setColorAt(1.0, QColor(12, 65, 41, dense_alpha))
        polygon = QPolygonF([
            QPointF(cx, y_apex),
            QPointF(cx - half_width, y_bottom),
            QPointF(cx + half_width, y_bottom),
        ])
        painter.setPen(Qt.NoPen)
        painter.setBrush(gradient)
        painter.drawPolygon(polygon)
        # 枝头积雪：挂在枝条下沿的雪帽，下缘做成波浪，不再是一条白杠
        cap_w = half_width * 0.78
        cap_x0, cap_x1 = cx - cap_w, cx + cap_w
        cap_h = max(1.6, foliage_h * 0.045)
        scallops = 3
        step = (cap_x1 - cap_x0) / scallops
        snow_path = QPainterPath()
        snow_path.moveTo(cap_x0, y_bottom - 1.0)
        snow_path.lineTo(cap_x1, y_bottom - 1.0)
        for index in range(scallops):
            xa = cap_x1 - index * step
            xb = xa - step
            depth = cap_h * (1.0 if index % 2 == 0 else 0.68)
            snow_path.quadTo(
                (xa + xb) / 2.0, y_bottom - 1.0 + depth, xb, y_bottom - 1.0,
            )
        snow_path.closeSubpath()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(244, 250, 255, snow_alpha + 30))
        painter.drawPath(snow_path)
    # 树顶星星
    star_outer = max(3.2, height * 0.062)
    star_x = cx
    star_y = max(4.0, top - star_outer * 0.15)
    painter.setPen(Qt.NoPen)
    halo = QRadialGradient(
        QPointF(star_x, star_y), max(4.0, star_outer * 2.2)
    )
    halo.setColorAt(0.0, QColor(255, 226, 128, 96 if not light else 84))
    halo.setColorAt(0.45, QColor(255, 214, 92, 40))
    halo.setColorAt(1.0, QColor(255, 214, 92, 0))
    painter.setBrush(halo)
    painter.drawEllipse(
        QRectF(
            star_x - star_outer * 2.2, star_y - star_outer * 2.2,
            star_outer * 4.4, star_outer * 4.4,
        )
    )
    painter.setBrush(QColor(255, 218, 104, 242))
    painter.drawPolygon(
        _star_polygon(star_x, star_y, star_outer, star_outer * 0.42)
    )
    # 彩球装饰
    ornaments = (
        (-0.15, 0.55, (228, 76, 72)),
        (0.13, 0.50, (255, 209, 102)),
        (-0.03, 0.67, (126, 231, 255)),
        (0.19, 0.69, (246, 250, 255)),
        (-0.22, 0.77, (255, 169, 77)),
        (0.06, 0.83, (228, 76, 72)),
        (-0.11, 0.87, (255, 209, 102)),
        (0.20, 0.87, (126, 231, 255)),
    )
    radius = max(1.2, height * 0.024)
    for rel_x, rel_y, rgb in ornaments:
        ox = cx + rel_x * foliage_h
        oy = top + rel_y * foliage_h
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(rgb[0], rgb[1], rgb[2], 238))
        painter.drawEllipse(QRectF(ox - radius, oy - radius, radius * 2, radius * 2))
        painter.setBrush(QColor(255, 255, 255, 145))
        painter.drawEllipse(
            QRectF(ox - radius * 0.5, oy - radius * 0.62, radius * 0.65, radius * 0.65)
        )
    # 树下礼盒
    gift_scale = max(0.65, min(1.25, height / 130.0))
    gift_specs = (
        (cx + height * 0.24, 26 * gift_scale, 22 * gift_scale,
         QColor(206, 63, 68, 238), QColor(255, 221, 128, 240)),
        (cx - height * 0.20, 18 * gift_scale, 16 * gift_scale,
         QColor(47, 134, 155, 238), QColor(250, 246, 229, 238)),
    )
    for gx, gw, gh, box_color, ribbon_color in gift_specs:
        rect = QRectF(gx - gw / 2, base_y - gh, gw, gh)
        painter.setPen(Qt.NoPen)
        painter.setBrush(box_color)
        painter.drawRoundedRect(rect, min(3.0, gw * 0.12), min(3.0, gw * 0.12))
        ribbon_w = max(3.0, gw * 0.17)
        band_h = max(2.0, gh * 0.16)
        painter.setBrush(ribbon_color)
        painter.drawRect(QRectF(gx - ribbon_w / 2, rect.top(), ribbon_w, gh))
        painter.drawRect(
            QRectF(rect.left(), rect.top() + gh * 0.31, gw, band_h)
        )
        bow_y = rect.top() - max(1.0, gh * 0.05)
        knot_r = max(1.0, ribbon_w * 0.30)
        loop_w = ribbon_w * 1.15
        loop_h = max(2.0, gh * 0.24)
        painter.setBrush(ribbon_color)
        # 左右对称的蝴蝶结环 + 中心结，避免只在一侧堆成一团
        painter.drawEllipse(
            QRectF(gx - knot_r - loop_w, bow_y - loop_h * 0.5, loop_w, loop_h)
        )
        painter.drawEllipse(
            QRectF(gx + knot_r, bow_y - loop_h * 0.5, loop_w, loop_h)
        )
        painter.drawEllipse(
            QRectF(gx - knot_r, bow_y - knot_r, knot_r * 2, knot_r * 2)
        )
        painter.setBrush(QColor(255, 255, 255, 74 if light else 58))
        painter.drawEllipse(
            QRectF(
                rect.left() + gw * 0.08, rect.top() - gh * 0.07,
                gw * 0.84, max(2.0, gh * 0.17),
            )
        )


def _decor_bounds(width, height):
    '''返回避开左侧菜单栏和窗口圆角的安全绘制区域。'''

    width = max(1.0, float(width))
    height = max(1.0, float(height))
    # 侧栏收起宽度为 90px，装饰从侧栏右侧开始，不再被菜单遮住一半。
    left_safe = 94.0 if width >= 360.0 else min(36.0, width * 0.12)
    margin = max(10.0, min(22.0, width * 0.018))
    left = min(width * 0.45, left_safe + margin)
    right = max(left + 1.0, width - margin)
    bottom = height - max(16.0, min(24.0, height * 0.028))
    return left, right, bottom


def _draw_christmas_lights(painter, width, height, light,
                           left_bound=None, right_bound=None,
                           wire_y=None, hooks=True):
    '''彩灯串：与春节灯笼串同位置——从标题栏下沿垂下、中间自然下垂。'''

    wire_alpha = 205 if light else 130
    wire_color = (
        QColor(150, 136, 100, wire_alpha)
        if light else QColor(232, 226, 202, wire_alpha)
    )
    left_safe, right_safe, _bottom = _decor_bounds(width, height)
    start_x = left_safe if left_bound is None else float(left_bound)
    end_x = right_safe if right_bound is None else float(right_bound)
    start_x = max(0.0, min(start_x, width - 2.0))
    end_x = max(start_x + 1.0, min(end_x, float(width)))
    if wire_y is None:
        # 兼容：不指定高度时挂在底部
        base_y = height - max(62.0, min(100.0, height * 0.16))
        sag = max(5.0, min(13.0, height * 0.022))
    else:
        base_y = max(8.0, min(float(height) - 40.0, float(wire_y)))
        sag = max(30.0, min(78.0, height * 0.08))
    ctrl_y = base_y + sag / 0.75
    path = QPainterPath()
    path.moveTo(start_x, base_y)
    path.cubicTo(start_x, ctrl_y, end_x, ctrl_y, end_x, base_y)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(wire_color, 1.4, Qt.SolidLine, Qt.RoundCap))
    painter.drawPath(path)
    # 两端的固定小圆环，避免电线凭空断开
    painter.setPen(Qt.NoPen)
    painter.setBrush(
        QColor(168, 148, 110, 200) if light else QColor(226, 220, 196, 200)
    )
    for end_x in (start_x, end_x):
        painter.drawEllipse(QRectF(end_x - 1.9, base_y - 1.9, 3.8, 3.8))

    def _point(t):
        inv = 1.0 - t
        x = (
            inv ** 3 * start_x
            + 3.0 * inv * inv * t * start_x
            + 3.0 * inv * t * t * end_x
            + t ** 3 * end_x
        )
        y = (
            inv ** 3 * base_y
            + 3.0 * inv * inv * t * ctrl_y
            + 3.0 * inv * t * t * ctrl_y
            + t ** 3 * base_y
        )
        return x, y

    colors = (
        (255, 214, 102), (228, 76, 72), (126, 231, 255),
        (255, 255, 255), (129, 219, 132),
    )
    count = max(6, int((end_x - start_x) / 62.0))
    for index in range(count):
        t = (index + 0.5) / count
        x, y = _point(t)
        # 灯泡用一小段短线吊在电线下沿，挂法和春节小灯笼一致
        r, g, b = colors[index % len(colors)]
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(wire_color, 1.2, Qt.SolidLine, Qt.RoundCap))
        painter.drawLine(QPointF(x, y), QPointF(x, y + 4.6))
        painter.setPen(Qt.NoPen)
        y += 4.0
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(r, g, b, 60 if not light else 78))
        painter.drawEllipse(QRectF(x - 5.2, y - 2.2, 10.4, 11.0))
        painter.setPen(QPen(
            QColor(60, 56, 46, 145 if not light else 175), 1.0
        ))
        painter.setBrush(QColor(r, g, b, 238))
        painter.drawEllipse(QRectF(x - 2.4, y + 1.0, 4.8, 5.8))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 132))
        painter.drawEllipse(QRectF(x - 1.2, y + 1.6, 1.5, 1.8))


def _build_christmas_decor(width, height, light, top_inset=56.0):
    width = max(1, int(width))
    height = max(1, int(height))
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)

    # 底部雪地与雪堆
    ground_h = max(22.0, min(86.0, height * 0.11))
    ground = QPainterPath()
    ground.moveTo(0.0, float(height))
    ground.lineTo(0.0, height - ground_h * 0.58)
    ground.cubicTo(
        width * 0.16, height - ground_h * 1.32,
        width * 0.33, height - ground_h * 0.30,
        width * 0.50, height - ground_h * 0.78,
    )
    ground.cubicTo(
        width * 0.67, height - ground_h * 1.22,
        width * 0.83, height - ground_h * 0.28,
        float(width), height - ground_h * 0.64,
    )
    ground.lineTo(float(width), float(height))
    ground.closeSubpath()
    gradient = QLinearGradient(0, height - ground_h, 0, height)
    if light:
        gradient.setColorAt(0.0, QColor(255, 255, 255, 88))
        gradient.setColorAt(1.0, QColor(236, 246, 255, 152))
    else:
        gradient.setColorAt(0.0, QColor(236, 246, 255, 42))
        gradient.setColorAt(1.0, QColor(236, 246, 255, 94))
    painter.setPen(Qt.NoPen)
    painter.setBrush(gradient)
    painter.drawPath(ground)

    content_left, content_right, base_y = _decor_bounds(width, height)

    content_width = max(80.0, content_right - content_left)
    tree_h = min(
        max(54.0, height * 0.31), content_width * 0.20, 178.0,
        max(36.0, height - 32.0),
    )
    left_cx = content_left + tree_h * 0.34
    _draw_christmas_tree(painter, left_cx, base_y, tree_h, light)
    if width >= 430:
        right_h = tree_h * 0.80
        right_cx = content_right - right_h * 0.34
        _draw_christmas_tree(painter, right_cx, base_y, right_h, light)

    # 彩灯串与春节灯笼串同位置：从标题栏下沿垂下，横跨两侧
    header_safe = max(0.0, min(float(top_inset), height * 0.35))
    _draw_christmas_lights(
        painter, width, height, light,
        content_left + 6.0, content_right - 6.0,
        wire_y=header_safe - 2.0,
    )

    painter.end()
    return pixmap


def _draw_plum_branch(painter, start_x, start_y, direction, length,
                      light=False, bottom_limit=None, draw_branch=True,
                      draw_blossoms=True):
    '''梅花枝：可分两遍绘制，让红包/鞭炮压在枝干上方，花朵再浮在最上层。'''
    direction = 1.0 if direction >= 0 else -1.0
    length = max(42.0, float(length))
    pen = QPen(
        QColor(78, 48, 35, 225 if not light else 235),
        max(1.8, length * 0.018),
        Qt.SolidLine, Qt.RoundCap,
    )
    painter.setBrush(Qt.NoBrush)
    painter.setPen(pen)
    path = QPainterPath()
    path.moveTo(start_x, start_y)
    p1 = QPointF(
        start_x + direction * length * 0.24, start_y - length * 0.10
    )
    p2 = QPointF(
        start_x + direction * length * 0.52, start_y - length * 0.40
    )
    p3 = QPointF(
        start_x + direction * length * 0.86, start_y - length * 0.56
    )
    path.cubicTo(p1, p2, p3)
    if draw_branch:
        painter.drawPath(path)
    twig = QPainterPath()
    twig.moveTo(p2.x(), p2.y())
    twig.quadTo(
        p2.x() + direction * length * 0.10, p2.y() - length * 0.20,
        p2.x() + direction * length * 0.24, p2.y() - length * 0.26,
    )
    if draw_branch:
        painter.drawPath(twig)
    if not draw_blossoms:
        return
    blossom_radius = max(2.6, length * 0.036)

    def _bezier(t):
        inv = 1.0 - t
        bx = (
            inv ** 3 * start_x
            + 3.0 * inv * inv * t * p1.x()
            + 3.0 * inv * t * t * p2.x()
            + t ** 3 * p3.x()
        )
        by = (
            inv ** 3 * start_y
            + 3.0 * inv * inv * t * p1.y()
            + 3.0 * inv * t * t * p2.y()
            + t ** 3 * p3.y()
        )
        return bx, by

    def _tangent(t):
        inv = 1.0 - t
        tx = (
            3.0 * inv * inv * (p1.x() - start_x)
            + 6.0 * inv * t * (p2.x() - p1.x())
            + 3.0 * t * t * (p3.x() - p2.x())
        )
        ty = (
            3.0 * inv * inv * (p1.y() - start_y)
            + 6.0 * inv * t * (p2.y() - p1.y())
            + 3.0 * t * t * (p3.y() - p2.y())
        )
        norm = math.hypot(tx, ty) or 1.0
        return tx / norm, ty / norm

    # (曲线参数 t, 法线方向, 花色)：花心贴着枝条，不再悬空
    blossoms = (
        (0.40, 1.0, (255, 178, 196)),
        (0.52, -1.0, (244, 112, 133)),
        (0.63, 1.0, (255, 198, 212)),
        (0.74, -1.0, (235, 88, 112)),
        (0.85, 1.0, (255, 180, 198)),
        (0.95, -1.0, (255, 242, 246)),
    )
    for blossom_index, (t, side, rgb) in enumerate(blossoms):
        bx, by = _bezier(t)
        tx, ty = _tangent(t)
        nx, ny = -ty * side, tx * side
        bx += nx * blossom_radius * 0.52
        by += ny * blossom_radius * 0.52
        if bottom_limit is not None:
            by = min(by, float(bottom_limit) - blossom_radius)
        painter.setPen(Qt.NoPen)
        for angle_index in range(5):
            angle = (
                blossom_index * 0.9 + angle_index * math.tau / 5.0 + 0.25
            )
            px = bx + math.cos(angle) * blossom_radius * 0.68
            py = by + math.sin(angle) * blossom_radius * 0.68
            painter.setBrush(QColor(rgb[0], rgb[1], rgb[2], 225))
            painter.drawEllipse(
                QRectF(
                    px - blossom_radius * 0.62, py - blossom_radius * 0.62,
                    blossom_radius * 1.24, blossom_radius * 1.24,
                )
            )
        painter.setBrush(QColor(255, 214, 105, 235))
        painter.drawEllipse(
            QRectF(
                bx - blossom_radius * 0.35, by - blossom_radius * 0.35,
                blossom_radius * 0.7, blossom_radius * 0.7,
            )
        )


def _draw_red_lantern(painter, cx, cy, width, height, light=False):
    width = max(18.0, float(width))
    height = max(24.0, float(height))
    half_w = width / 2.0
    half_h = height / 2.0
    cap_h = max(3.0, height * 0.10)
    # 柔光：径向渐变衰减到透明，避免出现一圈边界生硬的淡黄色圆盘
    painter.setPen(Qt.NoPen)
    halo = QRadialGradient(
        QPointF(cx, cy - height * 0.04), max(6.0, width * 0.92)
    )
    halo.setColorAt(0.0, QColor(255, 214, 140, 52 if not light else 64))
    halo.setColorAt(0.55, QColor(255, 206, 120, 22 if not light else 30))
    halo.setColorAt(1.0, QColor(255, 206, 120, 0))
    painter.setBrush(halo)
    painter.drawEllipse(
        QRectF(cx - width * 0.92, cy - height * 0.88,
               width * 1.84, height * 1.76)
    )
    # 提绳与顶部挂环
    painter.setPen(QPen(QColor(255, 206, 110, 220), max(1.2, height * 0.018)))
    painter.setBrush(Qt.NoBrush)
    painter.drawLine(
        QPointF(cx, cy - half_h - cap_h - height * 0.18),
        QPointF(cx, cy - half_h - cap_h * 0.4),
    )
    painter.drawArc(
        QRectF(cx - width * 0.10, cy - half_h - cap_h - height * 0.26,
               width * 0.20, height * 0.20),
        0, 180 * 16,
    )
    # 灯身
    body = QPainterPath()
    body.addRoundedRect(
        QRectF(cx - half_w, cy - half_h, width, height),
        width * 0.42, height * 0.44,
    )
    gradient = QLinearGradient(cx - half_w, cy - half_h, cx + half_w, cy + half_h)
    gradient.setColorAt(0.0, QColor(166, 34, 38, 242))
    gradient.setColorAt(0.35, QColor(222, 58, 54, 244))
    gradient.setColorAt(0.60, QColor(206, 46, 46, 244))
    gradient.setColorAt(1.0, QColor(148, 27, 33, 246))
    painter.setPen(Qt.NoPen)
    painter.setBrush(gradient)
    painter.drawPath(body)
    # 高光与暗部只作用在灯身内部，避免溢出到背景形成灰影
    painter.save()
    painter.setClipPath(body)
    glow = QRadialGradient(
        QPointF(cx - half_w * 0.34, cy - half_h * 0.24),
        max(2.0, half_w * 0.80),
    )
    glow.setColorAt(0.0, QColor(255, 240, 200, 104 if not light else 88))
    glow.setColorAt(0.45, QColor(255, 224, 155, 44))
    glow.setColorAt(1.0, QColor(255, 224, 155, 0))
    painter.setPen(Qt.NoPen)
    painter.setBrush(glow)
    painter.drawEllipse(
        QRectF(cx - half_w * 1.05, cy - half_h * 0.90,
               width * 0.98, height * 0.98)
    )
    shade = QRadialGradient(
        QPointF(cx + half_w * 0.88, cy + half_h * 0.34),
        max(2.0, half_w * 0.80),
    )
    shade.setColorAt(0.0, QColor(94, 10, 16, 76))
    shade.setColorAt(1.0, QColor(94, 10, 16, 0))
    painter.setBrush(shade)
    painter.drawEllipse(
        QRectF(cx - half_w * 0.10, cy - half_h * 0.66,
               width * 1.00, height * 1.00)
    )
    painter.restore()
    # 灯骨（左右对称外鼓）
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(QColor(255, 182, 116, 90), max(1.0, width * 0.027)))
    for frac in (-0.30, 0.0, 0.30):
        rib = QPainterPath()
        rib.moveTo(cx + half_w * frac, cy - half_h * 0.84)
        rib.quadTo(
            cx + half_w * frac * 1.9, cy,
            cx + half_w * frac, cy + half_h * 0.84,
        )
        painter.drawPath(rib)
    painter.setPen(Qt.NoPen)
    # 上下金盖
    cap_w = width * 0.62
    painter.setBrush(QColor(245, 188, 74, 242))
    painter.setPen(QPen(QColor(122, 78, 22, 160), 1.0))
    painter.drawRoundedRect(
        QRectF(cx - cap_w / 2, cy - half_h - cap_h * 0.7, cap_w, cap_h),
        cap_h * 0.35, cap_h * 0.35,
    )
    painter.drawRoundedRect(
        QRectF(cx - cap_w / 2, cy + half_h - cap_h * 0.3, cap_w, cap_h),
        cap_h * 0.35, cap_h * 0.35,
    )
    # 流苏
    tassel_top = cy + half_h + cap_h * 0.7
    painter.setPen(QPen(QColor(235, 64, 58, 230), max(1.0, width * 0.035)))
    for offset in (-0.16, -0.08, 0.0, 0.08, 0.16):
        painter.drawLine(
            QPointF(cx + width * offset * 0.5, tassel_top),
            QPointF(cx + width * offset, tassel_top + height * 0.28),
        )
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(255, 206, 95, 245))
    painter.drawEllipse(
        QRectF(cx - width * 0.075, tassel_top - cap_h * 0.25,
               width * 0.15, width * 0.15)
    )


def _draw_red_envelope(painter, cx, base_y, width, height):
    width = max(12.0, float(width))
    height = max(16.0, float(height))
    rect = QRectF(cx - width / 2.0, base_y - height, width, height)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(196, 42, 45, 242))
    radius = max(1.5, width * 0.09)
    painter.drawRoundedRect(rect, radius, radius)
    painter.setPen(QPen(QColor(246, 196, 104, 140), max(0.8, width * 0.045)))
    painter.setBrush(Qt.NoBrush)
    painter.drawRoundedRect(rect, radius, radius)
    painter.setPen(Qt.NoPen)
    flap = QPainterPath()
    flap.moveTo(rect.left(), rect.top() + rect.height() * 0.16)
    flap.quadTo(cx, rect.top() + rect.height() * 0.62,
                rect.right(), rect.top() + rect.height() * 0.16)
    painter.setBrush(QColor(236, 72, 62, 240))
    painter.drawPath(flap)
    painter.setPen(QPen(QColor(255, 209, 102, 225), max(1.0, width * 0.05)))
    painter.setBrush(Qt.NoBrush)
    painter.drawLine(
        QPointF(rect.left(), rect.top() + rect.height() * 0.16),
        QPointF(rect.right(), rect.top() + rect.height() * 0.16),
    )
    coin = max(2.2, width * 0.17)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(255, 210, 104, 238))
    painter.drawEllipse(
        QRectF(cx - coin, rect.top() + rect.height() * 0.42,
               coin * 2, coin * 2)
    )
    painter.setBrush(QColor(190, 42, 44, 245))
    painter.drawRect(
        QRectF(cx - coin * 0.35, rect.top() + rect.height() * 0.42 + coin * 0.65,
               coin * 0.7, coin * 0.7)
    )


def _draw_gold_ingot(painter, cx, base_y, width, light=False):
    width = max(18.0, float(width))
    height = width * 0.70
    base_y = float(base_y)
    painter.setPen(Qt.NoPen)
    # 落地阴影
    painter.setBrush(QColor(126, 78, 18, 44))
    painter.drawEllipse(
        QRectF(cx - width * 0.46, base_y - height * 0.12,
               width * 0.92, height * 0.24)
    )
    # 元宝船身：两端上翘成尖角、中段下凹，全部收在 base_y 以上
    body = QPainterPath()
    body.moveTo(cx - width * 0.53, base_y - height * 0.66)
    body.cubicTo(
        cx - width * 0.46, base_y - height * 0.30,
        cx - width * 0.30, base_y - height * 0.08,
        cx - width * 0.10, base_y - height * 0.03,
    )
    body.cubicTo(
        cx - width * 0.03, base_y - height * 0.01,
        cx + width * 0.03, base_y - height * 0.01,
        cx + width * 0.10, base_y - height * 0.03,
    )
    body.cubicTo(
        cx + width * 0.30, base_y - height * 0.08,
        cx + width * 0.46, base_y - height * 0.30,
        cx + width * 0.53, base_y - height * 0.66,
    )
    body.cubicTo(
        cx + width * 0.44, base_y - height * 0.52,
        cx + width * 0.30, base_y - height * 0.44,
        cx + width * 0.18, base_y - height * 0.44,
    )
    body.cubicTo(
        cx + width * 0.09, base_y - height * 0.44,
        cx - width * 0.09, base_y - height * 0.44,
        cx - width * 0.18, base_y - height * 0.44,
    )
    body.cubicTo(
        cx - width * 0.30, base_y - height * 0.44,
        cx - width * 0.44, base_y - height * 0.52,
        cx - width * 0.53, base_y - height * 0.66,
    )
    body.closeSubpath()
    gold = QLinearGradient(
        cx - width * 0.5, base_y - height,
        cx + width * 0.5, base_y,
    )
    gold.setColorAt(0.0, QColor(255, 222, 130, 248))
    gold.setColorAt(0.42, QColor(246, 178, 54, 248))
    gold.setColorAt(1.0, QColor(196, 122, 26, 250))
    painter.setBrush(gold)
    painter.setPen(QPen(QColor(166, 104, 20, 160), max(0.8, width * 0.028)))
    painter.drawPath(body)
    # 中间隆起的元宝肚，避免只像一只敞口碗
    painter.setPen(Qt.NoPen)
    dome = QRadialGradient(
        QPointF(cx - width * 0.06, base_y - height * 0.52),
        max(3.0, width * 0.32),
    )
    dome.setColorAt(0.0, QColor(255, 238, 176, 232))
    dome.setColorAt(0.65, QColor(250, 196, 84, 216))
    dome.setColorAt(1.0, QColor(232, 160, 40, 0))
    painter.setBrush(dome)
    painter.drawEllipse(
        QRectF(cx - width * 0.30, base_y - height * 0.62,
               width * 0.60, height * 0.30)
    )
    # 船口金边
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(QColor(255, 236, 176, 190), max(0.7, width * 0.03)))
    rim = QPainterPath()
    rim.moveTo(cx - width * 0.44, base_y - height * 0.52)
    rim.cubicTo(
        cx - width * 0.28, base_y - height * 0.42,
        cx + width * 0.28, base_y - height * 0.42,
        cx + width * 0.44, base_y - height * 0.52,
    )
    painter.drawPath(rim)
    painter.setPen(Qt.NoPen)
    # 顶部高光
    painter.setBrush(QColor(255, 244, 196, 190))
    painter.drawEllipse(
        QRectF(cx - width * 0.26, base_y - height * 0.74,
               width * 0.26, height * 0.12)
    )


def _draw_firecrackers(painter, cx, base_y, scale=1.0):
    '''三枚成挂的鞭炮：引线相连、带金箍，浅色底上也能看清轮廓。'''

    scale = max(0.7, min(1.3, float(scale)))
    base_y = float(base_y)
    painter.setPen(Qt.NoPen)
    bodies = []
    for offset in (-0.30, 0.0, 0.30):
        bx = cx + offset * 30.0 * scale
        w = 9.0 * scale
        h = (30.0 - abs(offset) * 16.0) * scale
        bodies.append((bx, QRectF(bx - w / 2.0, base_y - h, w, h)))
    # 先画引线，鞭炮压在引线上面
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(
        QColor(118, 92, 58, 210), max(0.9, 1.1 * scale),
        Qt.SolidLine, Qt.RoundCap,
    ))
    first_x, first_rect = bodies[0]
    fuse = QPainterPath()
    fuse.moveTo(first_x, first_rect.top() - 1.0 * scale)
    for bx, rect in bodies[1:]:
        current = fuse.currentPosition()
        fuse.quadTo(
            (current.x() + bx) / 2.0, rect.top() - 7.0 * scale,
            bx, rect.top() - 1.0 * scale,
        )
    painter.drawPath(fuse)
    tip = fuse.currentPosition()
    painter.drawLine(
        tip, QPointF(tip.x() + 7.0 * scale, tip.y() - 8.0 * scale)
    )
    for bx, rect in bodies:
        w = rect.width()
        h = rect.height()
        painter.setPen(QPen(
            QColor(122, 26, 28, 120), max(0.7, w * 0.08),
            Qt.SolidLine, Qt.RoundCap,
        ))
        painter.setBrush(QColor(206, 46, 46, 242))
        painter.drawRoundedRect(rect, 2.0 * scale, 2.0 * scale)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 212, 104, 240))
        painter.drawRect(
            QRectF(rect.left(), rect.top() + h * 0.22, w, 2.4 * scale)
        )
        painter.drawRect(
            QRectF(rect.left(), rect.top() + h * 0.66, w, 2.4 * scale)
        )
        painter.setPen(QPen(QColor(96, 76, 52, 220), 1.1 * scale))
        painter.drawLine(
            QPointF(bx, rect.top()), QPointF(bx, rect.top() - 2.5 * scale)
        )
        painter.setPen(Qt.NoPen)


def _build_spring_decor(width, height, light, top_inset=56.0):
    width = max(1, int(width))
    height = max(1, int(height))
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    content_left, content_right, base_y = _decor_bounds(width, height)
    content_width = max(80.0, content_right - content_left)
    content_mid = (content_left + content_right) / 2.0

    # 底部淡金红色祥云光带
    ground_h = max(30.0, min(82.0, height * 0.12))
    band = QLinearGradient(0, height - ground_h, 0, height)
    band.setColorAt(0.0, QColor(215, 66, 52, 0))
    band.setColorAt(0.22, QColor(215, 66, 52, 10 if not light else 14))
    band.setColorAt(0.52, QColor(219, 72, 54, 24 if not light else 32))
    band.setColorAt(0.78, QColor(240, 140, 74, 30 if not light else 40))
    band.setColorAt(1.0, QColor(255, 202, 96, 36 if not light else 48))
    painter.setPen(Qt.NoPen)
    painter.setBrush(band)
    painter.drawRect(QRectF(0, height - ground_h, width, ground_h))

    # 顶部元素避开窗口标题栏，完整显示在标题栏下方
    header_safe = max(0.0, min(float(top_inset), height * 0.35))

    # 先确定两侧大灯笼的位置和尺寸，小灯笼串只挂在两者之间避免重叠
    lantern_h = min(
        max(52.0, height * 0.22), max(40.0, content_width * 0.15),
        136.0, max(36.0, height * 0.42),
    )
    right_h = lantern_h * 0.82
    left_x = content_left + lantern_h * 0.39 + 6.0
    right_x = None
    if width >= 430:
        right_x = content_right - right_h * 0.39 - 6.0

    # 挂绳从标题栏下沿伸出，避免灯笼和灯串看起来悬空
    header_line_y = header_safe - 4.0
    cord_color = QColor(222, 184, 98, 210)
    cord_width = max(1.2, min(2.0, height * 0.0018))

    # 高处：中间的红灯笼串，挂绳从标题栏下沿自然垂下成 U 形弧线
    wire_left = left_x + lantern_h * 0.39 + 24.0
    wire_right = (
        right_x - right_h * 0.39 - 24.0
        if right_x is not None else content_right - 12.0
    )
    if wire_right - wire_left >= 160.0:
        wire_top_y = max(0.0, header_safe - 2.0)
        wire_sag = max(30.0, min(78.0, height * 0.08))
        ctrl_y = wire_top_y + wire_sag / 0.75
        wire = QPainterPath()
        wire.moveTo(wire_left, wire_top_y)
        wire.cubicTo(
            wire_left, ctrl_y,
            wire_right, ctrl_y,
            wire_right, wire_top_y,
        )
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(
            QColor(255, 206, 112, 175), 1.4, Qt.SolidLine, Qt.RoundCap
        ))
        painter.drawPath(wire)
        # 挂绳两端加小金珠，看起来是系住的而不是凭空断开
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(228, 190, 100, 215))
        for end_x in (wire_left, wire_right):
            painter.drawEllipse(
                QRectF(end_x - 1.8, wire_top_y - 1.8, 3.6, 3.6)
            )
        count = max(3, int((wire_right - wire_left) / 88.0))
        step = (wire_right - wire_left) / count
        for index in range(count):
            t = (index + 0.5) / count
            inv = 1.0 - t
            x = (
                wire_left * inv * inv * (1.0 + 2.0 * t)
                + wire_right * t * t * (3.0 - 2.0 * t)
            )
            y = wire_top_y + 3.0 * (ctrl_y - wire_top_y) * t * inv
            small_h = max(15.0, min(25.0, step * 0.28))
            _draw_red_lantern(
                painter, x, y + small_h * 0.86,
                max(11.0, min(19.0, step * 0.23)), small_h, light,
            )

    # 高处：左右两侧悬挂的大红灯笼（完整包含挂绳、挂钩和流苏）
    top_anchor = header_safe + max(8.0, min(18.0, height * 0.018))
    painter.setPen(QPen(cord_color, cord_width, Qt.SolidLine, Qt.RoundCap))
    painter.drawLine(
        QPointF(left_x, header_line_y), QPointF(left_x, top_anchor + 2.0)
    )
    _draw_red_lantern(
        painter, left_x, top_anchor + lantern_h * 0.86,
        lantern_h * 0.78, lantern_h, light,
    )
    if right_x is not None:
        painter.setPen(QPen(
            cord_color, cord_width, Qt.SolidLine, Qt.RoundCap
        ))
        painter.drawLine(
            QPointF(right_x, header_line_y),
            QPointF(right_x, top_anchor + 2.0),
        )
        _draw_red_lantern(
            painter, right_x, top_anchor + right_h * 0.86,
            right_h * 0.78, right_h, light,
        )

    # 梅花枝干先落笔，红包/鞭炮再压在上面，避免出现枝干穿进红包
    branch_len = min(content_width * 0.20, 220.0, max(110.0, height * 0.30))
    blossom_limit = base_y - 2.0
    _draw_plum_branch(
        painter, content_left + 2.0, float(height) + 2.0, 1, branch_len,
        light, bottom_limit=blossom_limit, draw_blossoms=False,
    )
    if width >= 430:
        _draw_plum_branch(
            painter, content_right - 2.0, float(height) + 2.0, -1,
            branch_len * 0.88, light, bottom_limit=blossom_limit,
            draw_blossoms=False,
        )

    # 底部角落：元宝、红包、鞭炮（左右镜像），留出边距避免贴边裁切
    gift_scale = max(0.75, min(1.25, height / 560.0))
    edge = 26.0 * gift_scale
    _draw_gold_ingot(
        painter, content_left + edge + 15.0 * gift_scale, base_y,
        32.0 * gift_scale,
    )
    _draw_red_envelope(
        painter, content_left + edge + 50.0 * gift_scale, base_y,
        23.0 * gift_scale, 31.0 * gift_scale,
    )
    _draw_red_envelope(
        painter, content_left + edge + 77.0 * gift_scale, base_y,
        16.0 * gift_scale, 23.0 * gift_scale,
    )
    if width >= 560:
        _draw_firecrackers(
            painter, content_left + edge + 112.0 * gift_scale, base_y,
            gift_scale,
        )
    if right_x is not None:
        _draw_gold_ingot(
            painter, content_right - edge - 15.0 * gift_scale, base_y,
            30.0 * gift_scale,
        )
        _draw_red_envelope(
            painter, content_right - edge - 50.0 * gift_scale, base_y,
            21.0 * gift_scale, 28.0 * gift_scale,
        )
        _draw_red_envelope(
            painter, content_right - edge - 76.0 * gift_scale, base_y,
            15.0 * gift_scale, 21.0 * gift_scale,
        )
        if width >= 640:
            _draw_firecrackers(
                painter, content_right - edge - 110.0 * gift_scale, base_y,
                gift_scale * 0.92,
            )
    # 地面附近对称点缀几枚铜钱，间距均匀、不抢视觉重心
    if width >= 430:
        for offset, size in (
            (-0.130, 12.0), (-0.044, 15.0), (0.044, 12.0), (0.130, 10.0)
        ):
            cx = content_mid + offset * content_width
            r = size * gift_scale / 2.0
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(250, 194, 82, 226))
            painter.drawEllipse(
                QRectF(cx - r, base_y - r * 1.7, r * 2, r * 2)
            )
            painter.setBrush(QColor(150, 66, 34, 235))
            painter.drawRect(
                QRectF(cx - r * 0.34, base_y - r * 1.7 + r * 0.66,
                       r * 0.68, r * 0.68)
            )

    # 梅花花朵最后绘制，浮在红包/鞭炮/元宝之上，不会被挡住
    _draw_plum_branch(
        painter, content_left + 2.0, float(height) + 2.0, 1, branch_len,
        light, bottom_limit=blossom_limit, draw_branch=False,
    )
    if width >= 430:
        _draw_plum_branch(
            painter, content_right - 2.0, float(height) + 2.0, -1,
            branch_len * 0.88, light, bottom_limit=blossom_limit,
            draw_branch=False,
        )
    painter.end()
    return pixmap


class SnowOverlay(QWidget):
    '''透明雪花层；覆盖在界面上方，但不拦截鼠标事件。'''

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setStyleSheet('background: transparent;')
        self._active = False
        self._enabled = False
        self._paused = False
        self._interaction_paused = False
        self._throttled = False
        self._christmas_mode = False
        self._christmas_layer = None
        self._christmas_key = None
        self._frost_top = None
        self._frost_bottom = None
        self._frost_key = None
        self._flakes = []
        self._last_time = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(frame_interval_ms(self))
        self._timer.timeout.connect(self._tick)
        self._rate_watcher = RefreshRateWatcher(self, parent=self)
        self._rate_watcher.interval_changed.connect(self._on_frame_interval)
        self.hide()

    def set_active(self, active):
        active = bool(active)
        if active == self._active:
            if active and not self._paused and not self._interaction_paused:
                self._ensure_flakes()
                self._start_animation_timer()
                self.show()
                self.raise_()
            return
        self._active = active
        if active:
            self._enabled = True
            self._ensure_flakes()
            self._last_time = time.monotonic()
            self.show()
            self.raise_()
            if not self._paused and not self._interaction_paused:
                self._start_animation_timer()
        else:
            self._enabled = False
            self._flakes = []
            self._stop_animation_timer()
            self.hide()

    def set_enabled(self, enabled):
        '''关闭时停止生成新雪花，让现有雪花自然落完。'''

        enabled = bool(enabled)
        if enabled:
            self._enabled = True
            self._active = True
            # 重新开启时补回完整密度；关闭期间只让旧雪花自然落完。
            self._build_flakes()
            self._last_time = time.monotonic()
            self.show()
            self.raise_()
            if not self._paused and not self._interaction_paused:
                self._start_animation_timer()
            return
        self._enabled = False
        # 关闭瞬间移除还在画面上方的“待入场”雪花，只保留已经可见的粒子。
        # 这样不会再从顶部出现新雪花，视觉上也不会一直像在下新雪。
        self._flakes = [flake for flake in self._flakes if flake.y >= 0.0]
        if not self._flakes:
            self._active = False
            self._stop_animation_timer()
            self.hide()

    def set_christmas(self, enabled):
        '''仅在平安夜/圣诞节显示圣诞树、礼盒、彩灯和雪地装饰。'''

        enabled = bool(enabled)
        if enabled == self._christmas_mode:
            return
        self._christmas_mode = enabled
        self._christmas_layer = None
        self._christmas_key = None
        if self._active:
            self.update()

    def is_christmas_mode(self):
        return self._christmas_mode

    def _ensure_christmas_layer(self, width, height, light):
        if width <= 1 or height <= 1:
            return
        # 按 64px 分桶缓存，窗口拖动缩放时不会每个像素都重建整张装饰图。
        cache_w = max(240, min(1600, ((int(width) + 63) // 64) * 64))
        cache_h = max(160, min(960, ((int(height) + 63) // 64) * 64))
        key = (cache_w, cache_h, bool(light))
        if self._christmas_key == key and self._christmas_layer is not None:
            return
        self._christmas_layer = self._build_christmas_layer(
            cache_w, cache_h, bool(light)
        )
        self._christmas_key = key

    def _build_christmas_layer(self, width, height, light):
        return _build_christmas_decor(width, height, light)

    def set_paused(self, paused):
        '''切到后台/游戏运行时的暂停：不再生成新雪花，已落下的继续。'''

        paused = bool(paused)
        if paused == self._paused:
            return
        self._paused = paused
        if paused:
            # 顶部还没入场的雪花直接移除；已经出现在画面里的继续落完。
            self._flakes = [
                flake for flake in self._flakes if flake.y >= 0.0
            ]
            self._last_time = time.monotonic()
            if not self._flakes:
                self._stop_animation_timer()
                self.hide()
            elif not self._throttled and not self._interaction_paused:
                self._start_animation_timer()
            return
        if (
            self._active and not self._throttled
            and not self._interaction_paused
            and (self._enabled or self._flakes)
        ):
            if self._enabled and not self._flakes:
                self._build_flakes()
            self._last_time = time.monotonic()
            if self._flakes:
                self.show()
                self.raise_()
                self._start_animation_timer()

    def set_load_throttled(self, throttled):
        self._throttled = bool(throttled)
        if self._throttled:
            self._stop_animation_timer()
        elif (
            self._active and not self._interaction_paused
            and self.isVisible() and (not self._paused or self._flakes)
        ):
            self._last_time = time.monotonic()
            self._start_animation_timer()

    def set_interaction_paused(self, paused):
        '''拖动/缩放窗口和侧栏动画期间暂停雪花重绘，交互结束后恢复。'''

        paused = bool(paused)
        if paused == self._interaction_paused:
            return
        self._interaction_paused = paused
        if paused:
            self._stop_animation_timer()
        elif (
            self._active and not self._paused
            and not self._throttled and self.isVisible()
        ):
            self._last_time = time.monotonic()
            self._start_animation_timer()

    def is_active(self):
        return self._active

    def showEvent(self, event):
        super().showEvent(event)
        if self._active and not self._paused and not self._interaction_paused:
            self._ensure_flakes()
            self._last_time = time.monotonic()
            self._start_animation_timer()

    def hideEvent(self, event):
        self._stop_animation_timer()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._active and self._enabled:
            self._build_flakes()

    def _ensure_flakes(self):
        if not self._flakes or self.width() <= 0 or self.height() <= 0:
            self._build_flakes()

    def _build_flakes(self):
        width = max(1, self.width())
        height = max(1, self.height())
        # 上限 140 片：全屏透明叠层重绘开销随粒子数线性增长，140 片
        # 视觉上仍保持冬季雪景密度，同时明显降低动画期间主线程负载。
        count = max(70, min(140, int(width * height / 7000)))
        flakes = []
        for _ in range(count):
            crystal = random.random() < 0.12
            # 六角雪花保证有可见的自转；普通圆点不转也看不出来。
            spin = (
                random.choice((-1.0, 1.0)) * random.uniform(0.35, 0.75)
                if crystal else random.uniform(-0.8, 0.8)
            )
            flakes.append(
                _Flake(
                    x=random.uniform(0, width),
                    y=random.uniform(-height, height),
                    radius=random.uniform(0.8, 2.8),
                    speed=random.uniform(16.0, 46.0),
                    sway=random.uniform(3.0, 16.0),
                    phase=random.uniform(0, math.tau),
                    alpha=random.randint(90, 205),
                    spin=spin,
                    crystal=crystal,
                )
            )
        self._flakes = flakes

    def _on_frame_interval(self, interval):
        interval = max(1, int(interval))
        if self._timer.interval() != interval:
            self._timer.setInterval(interval)

    def _start_animation_timer(self):
        if self._throttled or self._interaction_paused:
            return
        if self._paused and not self._flakes:
            return
        self._timer.setInterval(frame_interval_ms(self))
        self._rate_watcher.start()
        self._timer.start()

    def _stop_animation_timer(self):
        self._timer.stop()
        self._rate_watcher.stop()

    def _tick(self):
        if (
            not self._active or self._throttled
            or self._interaction_paused
        ):
            return
        try:
            if not self.isVisible() or self.window().isMinimized():
                self._stop_animation_timer()
                return
        except (RuntimeError, AttributeError):
            pass
        now = time.monotonic()
        dt = max(0.0, min(0.12, now - self._last_time))
        self._last_time = now
        width = max(1, self.width())
        height = max(1, self.height())
        alive = []
        for flake in self._flakes:
            flake.y += flake.speed * dt
            flake.phase += flake.spin * dt
            if flake.y > height + 12:
                if not self._enabled or self._paused:
                    continue
                flake.y = random.uniform(-60, -8)
                flake.x = random.uniform(0, width)
                flake.radius = random.uniform(0.8, 2.8)
                flake.speed = random.uniform(16.0, 46.0)
                flake.alpha = random.randint(90, 205)
            alive.append(flake)
        self._flakes = alive
        if not self._flakes and (self._paused or not self._enabled):
            if not self._paused:
                self._active = False
            self._stop_animation_timer()
            self.hide()
            return
        self.update()

    def _is_light(self):
        try:
            return self.palette().color(QPalette.Window).lightness() > 128
        except Exception:
            return False

    def paintEvent(self, event):
        if not self._active or not self._flakes:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        light = self._is_light()
        width = self.width()
        height = self.height()

        # 顶部和底部霜色渐变按尺寸/主题缓存成小图，避免每帧重新构造渐变。
        frost_key = (width, height, light)
        if self._frost_key != frost_key or self._frost_top is None:
            frost = (
                QColor(100, 155, 190, 20)
                if light else QColor(215, 242, 255, 15)
            )
            top_pix = QPixmap(max(1, width), 92)
            top_pix.fill(Qt.transparent)
            top_painter = QPainter(top_pix)
            top = QLinearGradient(0, 0, 0, 92)
            top.setColorAt(0.0, frost)
            top.setColorAt(1.0, QColor(255, 255, 255, 0))
            top_painter.fillRect(top_pix.rect(), top)
            top_painter.end()
            bottom_pix = QPixmap(max(1, width), 76)
            bottom_pix.fill(Qt.transparent)
            bottom_painter = QPainter(bottom_pix)
            bottom = QLinearGradient(0, 0, 0, 76)
            bottom.setColorAt(0.0, QColor(255, 255, 255, 0))
            bottom.setColorAt(
                1.0,
                QColor(
                    frost.red(), frost.green(), frost.blue(),
                    24 if light else 12,
                ),
            )
            bottom_painter.fillRect(bottom_pix.rect(), bottom)
            bottom_painter.end()
            self._frost_top = top_pix
            self._frost_bottom = bottom_pix
            self._frost_key = frost_key
        painter.drawPixmap(0, 0, self._frost_top)
        painter.drawPixmap(0, height - 76, self._frost_bottom)

        if self._christmas_mode:
            self._ensure_christmas_layer(width, height, light)
            if (
                self._christmas_layer is not None
                and not self._christmas_layer.isNull()
            ):
                painter.drawPixmap(
                    QRectF(0, 0, width, height),
                    self._christmas_layer,
                    QRectF(self._christmas_layer.rect()),
                )

        for flake in self._flakes:
            x = flake.x + math.sin(flake.phase) * flake.sway
            y = flake.y
            alpha = flake.alpha
            if light:
                core = QColor(255, 255, 255, min(255, alpha + 25))
                shadow = QColor(55, 92, 120, 60)
            else:
                core = QColor(255, 255, 255, alpha)
                shadow = QColor(140, 195, 225, 45)

            if flake.crystal:
                self._draw_crystal(painter, x, y, flake.radius, core, shadow, flake.phase)
            else:
                painter.setPen(Qt.NoPen)
                painter.setBrush(shadow)
                painter.drawEllipse(
                    QRectF(x - flake.radius - 0.8, y - flake.radius - 0.8,
                           (flake.radius + 0.8) * 2, (flake.radius + 0.8) * 2)
                )
                painter.setBrush(core)
                painter.drawEllipse(
                    QRectF(x - flake.radius, y - flake.radius,
                           flake.radius * 2, flake.radius * 2)
                )
        painter.end()

    @staticmethod
    def _draw_crystal(painter, x, y, radius, core, shadow, rotation):
        length = max(2.2, radius * 2.6)
        for color, offset in ((shadow, 0.8), (core, 0.0)):
            pen = QPen(color, max(0.7, radius * 0.42), Qt.SolidLine, Qt.RoundCap)
            painter.setPen(pen)
            painter.save()
            painter.translate(x + offset, y + offset)
            # 六角雪花只做缓慢自转，避免部分粒子看起来像在快速打转。
            painter.rotate(math.degrees(rotation) * 0.65)
            for index in range(3):
                angle = math.radians(index * 60.0)
                dx = math.cos(angle) * length
                dy = math.sin(angle) * length
                painter.drawLine(
                    int(round(-dx)), int(round(-dy)),
                    int(round(dx)), int(round(dy)),
                )
            painter.restore()


class FestivalDecorOverlay(QWidget):
    '''节日界面装饰层：位于主界面控件下方，不遮挡/拦截按钮与文字。'''

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet('background: transparent;')
        self.setProperty('_theme_ignore', True)
        self._mode = ''
        self._layer = None
        self._layer_key = None
        self._top_inset = 56.0
        self.hide()

    def mode(self):
        return self._mode

    def set_mode(self, mode):
        mode = str(mode or '').strip().lower()
        if mode not in {'christmas', 'spring'}:
            mode = ''
        if mode == self._mode:
            if mode:
                self.update()
            return
        self._mode = mode
        self._layer = None
        self._layer_key = None
        if mode:
            self.show()
            self.lower()
            self.update()
        else:
            self.hide()

    def is_christmas_mode(self):
        return self._mode == 'christmas'

    def is_spring_mode(self):
        return self._mode == 'spring'

    def set_top_inset(self, inset):
        try:
            value = max(0.0, float(inset))
        except (TypeError, ValueError):
            value = 56.0
        if abs(value - self._top_inset) < 0.5:
            return
        self._top_inset = value
        self._layer = None
        self._layer_key = None
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.lower()

    def _is_light(self):
        try:
            return self.palette().color(QPalette.Window).lightness() > 128
        except Exception:
            return False

    def _ensure_layer(self, width, height, light):
        if not self._mode or width <= 1 or height <= 1:
            return
        cache_w = max(240, min(1600, ((int(width) + 63) // 64) * 64))
        cache_h = max(160, min(960, ((int(height) + 63) // 64) * 64))
        top_inset = int(round(self._top_inset))
        key = (self._mode, cache_w, cache_h, bool(light), top_inset)
        if self._layer_key == key and self._layer is not None:
            return
        if self._mode == 'christmas':
            scaled_inset = self._top_inset * cache_h / max(1.0, float(height))
            self._layer = _build_christmas_decor(
                cache_w, cache_h, bool(light), top_inset=scaled_inset
            )
        else:
            scaled_inset = self._top_inset * cache_h / max(1.0, float(height))
            self._layer = _build_spring_decor(
                cache_w, cache_h, bool(light), top_inset=scaled_inset
            )
        self._layer_key = key

    def paintEvent(self, event):
        if not self._mode:
            return
        width = self.width()
        height = self.height()
        if width <= 1 or height <= 1:
            return
        light = self._is_light()
        self._ensure_layer(width, height, light)
        if self._layer is None or self._layer.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.drawPixmap(
            QRectF(0, 0, width, height),
            self._layer,
            QRectF(self._layer.rect()),
        )
        painter.end()


__all__ = [
    'FestivalDecorOverlay', 'SnowOverlay',
    '_build_christmas_decor', '_build_spring_decor',
]
