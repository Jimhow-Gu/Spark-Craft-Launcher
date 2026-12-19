'''优先使用系统 UI 字体，缺失时才加载 font/ 目录中的内置字体。'''

from __future__ import annotations
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = PROJECT_ROOT / 'font'
try:
    FONT_DIR.mkdir(parents=True, exist_ok=True)
except OSError:
    pass

# 顺序按“中文观感优先、系统自带优先”排列；英文版 Windows 没有雅黑时
# 会退到 Segoe UI，再由 Qt 自己处理中文 fallback。
SYSTEM_FONT_CANDIDATES = (
    'Microsoft YaHei UI',
    'Microsoft YaHei',
    'Microsoft JhengHei UI',
    'DengXian',
    'SimHei',
    'Segoe UI Variable Text',
    'Segoe UI',
    'Arial',
)

_UI_FONT_FAMILY = ''
# 字体对象在列表绘制、富文本和页面构建里会被反复创建；缓存基础字体，
# 每次返回副本，调用方仍可安全修改字号/字重而不污染缓存。
_UI_FONT_CACHE = {}


def _system_font_family():
    try:
        installed = set(QFontDatabase.families())
    except Exception:
        installed = set()
    for family in SYSTEM_FONT_CANDIDATES:
        if family in installed:
            return family
    return ''


def _load_bundled_fonts():
    families = []
    try:
        candidates = sorted(
            [
                p for p in FONT_DIR.iterdir()
                if p.is_file() and p.suffix.lower() in ('.ttf', '.otf', '.ttc')
            ],
            key=lambda p: p.name.lower(),
        )
    except OSError:
        candidates = []
    for path in candidates:
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id >= 0:
            for family in QFontDatabase.applicationFontFamilies(font_id):
                if family not in families:
                    families.append(family)
    for family in families:
        if 'HarmonyOS' in family or '鸿蒙' in family:
            return family
    return families[0] if families else ''


def load_ui_fonts():
    global _UI_FONT_FAMILY
    if _UI_FONT_FAMILY:
        return _UI_FONT_FAMILY

    # 系统字体优先：不再把 1.4MB 的 HarmonyOS Sans 打进安装包。
    family = _system_font_family()
    if family:
        _UI_FONT_FAMILY = family
        return _UI_FONT_FAMILY

    # 系统没有合适字体时，才回退到内置字体（开发环境/精简系统）。
    family = _load_bundled_fonts()
    _UI_FONT_FAMILY = family or 'Segoe UI'
    return _UI_FONT_FAMILY


def ui_font(size, weight=QFont.Normal):
    # 大号文字用 Black，小号辅助文字用 Medium；系统字体不一定有
    # 独立的 Black/Medium 字形，所以用 weight 而不是 styleName 指定。
    family = _UI_FONT_FAMILY or 'Segoe UI'
    key = (family, size)
    cached = _UI_FONT_CACHE.get(key)
    if cached is None:
        font = QFont(family, size)
        if float(size) < 12:
            font.setWeight(QFont.Medium)
            style_name = 'Medium'
        else:
            font.setWeight(QFont.Black)
            style_name = 'Black'
        if 'HarmonyOS' in family or '鸿蒙' in family:
            try:
                font.setStyleName(style_name)
            except Exception:
                pass
        if len(_UI_FONT_CACHE) >= 128:
            _UI_FONT_CACHE.clear()
        _UI_FONT_CACHE[key] = font
        cached = font
    return QFont(cached)
