'''配置保存失败时的一次性界面提示。'''

from __future__ import annotations

_NOTIFIED = False


def reset_config_save_failure_notice():
    global _NOTIFIED
    _NOTIFIED = False


def notify_config_save_failed(parent=None):
    '''同一次会话只提示一次，避免连续写配置时重复弹 toast。'''

    global _NOTIFIED
    if _NOTIFIED:
        return False
    _NOTIFIED = True
    try:
        from ui.widgets.toast import show_toast
        show_toast(
            '设置保存失败（磁盘只读或空间不足）',
            'error', parent, 6500,
        )
    except Exception:
        pass
    return True


def save_config_or_notify(config, parent=None):
    try:
        ok = bool(config.save())
    except Exception:
        ok = False
    if not ok:
        notify_config_save_failed(parent)
    return ok


__all__ = [
    'notify_config_save_failed', 'reset_config_save_failure_notice',
    'save_config_or_notify',
]
