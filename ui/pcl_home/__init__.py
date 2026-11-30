"""SCL 的 PCL 主页兼容层。

这里保持包入口轻量：设置页只需要 HomeSettingsWidget 时，不应顺带导入
55 KB 的 XAML 渲染器和图片加载器，否则首次打开设置会有明显停顿。
"""
from __future__ import annotations

__all__ = [
    "PclHomePreset", "PRESETS", "visible_presets", "HomeContent",
    "HomeContentService", "HomeMode", "HomeSettings", "HomeSettingsWidget",
    "PclHomeView", "parse_xaml",
]


def __getattr__(name):
    if name in ("PclHomePreset", "PRESETS", "visible_presets"):
        from . import presets as module
    elif name in ("HomeContent", "HomeContentService", "HomeMode", "HomeSettings"):
        from . import service as module
    elif name == "HomeSettingsWidget":
        from . import settings_widget as module
    elif name == "PclHomeView":
        from . import view as module
    elif name == "parse_xaml":
        from . import xaml as module
    else:
        raise AttributeError(name)
    return getattr(module, name)
