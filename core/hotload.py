"""Spark Craft Launcher V2 热更/冷更加载器入口（API 转发到标准库实现）。"""

from core import _hotload_impl as _impl

# Ed25519 manifest 公钥（32 B，硬编码，不可远端替换）。
PUBLIC_KEY = bytes.fromhex(
    'ff055369eb404b8749176f4093493e553d9eaf15f4bcfb5d2c2e7f3c2bd0581f'
)
_impl.PUBLIC_KEY = PUBLIC_KEY

PAGES = _impl.PAGES
PAGE_ALIASES = _impl.PAGE_ALIASES
install = _impl.install
mark_boot_ok = _impl.mark_boot_ok
is_safe_mode = _impl.is_safe_mode
safe_mode = _impl.safe_mode
dispatch = _impl.dispatch
wire = _impl.wire
build = _impl.build
replace_widget = _impl.replace_widget
rebuild_ui = _impl.rebuild_ui
version_label = _impl.version_label
status = _impl.status
crash_context = _impl.crash_context
verify_package = _impl.verify_package
register_window = _impl.register_window
set_current_page = _impl.set_current_page
set_base_dir = _impl.set_base_dir
scl_dir = _impl.scl_dir


def __getattr__(name):
    return getattr(_impl, name)
