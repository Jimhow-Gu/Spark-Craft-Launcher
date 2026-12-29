"""页面包：按需导入具体页面模块。

不要在包入口一次性 import 所有页面：首次打开设置会因此连带加载主页、
版本页、账号页和 requests 栈，表现为明显卡顿。
"""

from core.hotload import PAGES


def build_page(name, ctx=None):
    from core import hotload
    spec = PAGES.get(str(name))
    if spec is None:
        raise KeyError(f'未知页面: {name}')
    return hotload.build(spec, ctx)


__all__ = ['PAGES', 'build_page']
