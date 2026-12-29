'''当前登录账号状态解析（供侧边栏与账号页共用）。

旧版本或异常退出可能把 login_type 保存为 microsoft/thirdparty，但当前
账号对象为空（例如第三方账号“切换账号”后直接退出）。账号页构建时会
修复，但侧边栏在账号页构建前就刷新，导致偶发显示“未登录 / 第三方登录”。
这里提供统一的无 UI 解析函数，两边使用同一逻辑。
'''

from __future__ import annotations


def _saved_entries(config, account_type):
    try:
        entries = config.get('saved_accounts', []) or []
    except Exception:
        return []
    if not isinstance(entries, list):
        return []
    return [
        entry for entry in entries
        if isinstance(entry, dict) and entry.get('type') == account_type
        and str(entry.get('name') or '').strip()
    ]


def pick_saved_account(config, account_type):
    entries = _saved_entries(config, account_type)
    if not entries:
        return {}
    if account_type == 'microsoft':
        reusable = [
            entry for entry in entries
            if str(entry.get('refresh_token') or '').strip()
        ]
        pool = reusable or entries
        try:
            last_id = str(config.get('last_microsoft_account_id', '') or '')
        except Exception:
            last_id = ''
        if last_id:
            for entry in pool:
                if str(entry.get('id') or '') == last_id:
                    return dict(entry)
        return dict(pool[-1])
    return dict(entries[0])


def resolve_current_account(config, *, persist=True, allow_offline_fallback=True):
    '''返回 (login_type, account)；必要时恢复已保存账号或回退离线。'''

    try:
        login_type = str(config.get('login_type', 'offline') or 'offline')
    except Exception:
        login_type = 'offline'
    changed = False
    if login_type == 'microsoft':
        raw = config.get('microsoft_account', None)
        account = dict(raw) if isinstance(raw, dict) else {}
        if not str(account.get('name') or '').strip():
            saved = pick_saved_account(config, 'microsoft')
            if saved:
                account = saved
                config.set('microsoft_account', account)
                try:
                    if saved.get('id'):
                        config.set(
                            'last_microsoft_account_id', saved['id'],
                            auto_save=False,
                        )
                except Exception:
                    pass
                changed = True
            elif allow_offline_fallback:
                login_type = 'offline'
                config.set('login_type', 'offline')
                account = {}
                changed = True
        if changed and persist:
            try:
                config.save()
            except Exception:
                pass
        return login_type, account
    if login_type == 'thirdparty':
        raw = config.get('thirdparty_account', None)
        account = dict(raw) if isinstance(raw, dict) else {}
        if not str(account.get('name') or '').strip():
            saved = pick_saved_account(config, 'thirdparty')
            if saved:
                account = saved
                config.set('thirdparty_account', account)
                changed = True
            elif allow_offline_fallback:
                login_type = 'offline'
                config.set('login_type', 'offline')
                account = {}
                changed = True
        if changed and persist:
            try:
                config.save()
            except Exception:
                pass
        return login_type, account
    return 'offline', {}


__all__ = ['pick_saved_account', 'resolve_current_account']
