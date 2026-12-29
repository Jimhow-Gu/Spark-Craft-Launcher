"""Spark Craft Launcher V2 热更/冷更加载器（仅标准库，不依赖 Qt）。

L2 SCL/hotfix/*.pyc 函数级补丁（带 apply()）
L1 SCL/modules/*.pyc 外置模块
L0 exe 内置 PYZ 兜底
"""
from __future__ import annotations

import hashlib
import importlib
import importlib.util
import inspect
import json
import os
import sys
import time
import zipfile
from importlib.machinery import SourcelessFileLoader
from pathlib import Path

# Ed25519 manifest 公钥（32 B，硬编码，不可远端替换）。
PUBLIC_KEY = bytes.fromhex(
    'ff055369eb404b8749176f4093493e553d9eaf15f4bcfb5d2c2e7f3c2bd0581f'
)

PAGES = {
    'home': ('ui.pages.home_page', 'build'),
    'versions': ('ui.pages.version_page', 'build'),
    'account': ('ui.pages.account_page', 'build'),
    'settings': ('ui.pages.settings_page', 'build'),
    'download_manager': ('ui.pages.download_manager_page', 'build'),
    'news': ('ui.pages.news_page', 'build'),
    'about': ('ui.pages.about_page', 'build'),
    'game_settings': ('ui.pages.game_settings_page', 'build'),
    'loader_modify': ('ui.pages.loader_modify_page', 'build'),
    'mod_browser': ('ui.pages.mod_browser_page', 'build'),
    'modpack_import': ('ui.pages.modpack_import_page', 'build'),
    'version_detail': ('ui.pages.version_detail_page', 'build'),
    'mod_manager_dialog': ('ui.pages.mod_manager_dialog', 'build'),
}
PAGE_ALIASES = {
    'mod_manager': ('ui.pages.mod_manager_dialog', 'build'),
    'pcl_home_host': ('ui.pages.pcl_home_host', 'build'),
    'pcl_home': ('ui.pages.pcl_home_host', 'build'),
    'news_host': ('ui.pages.pcl_home_host', 'build'),
    'news_detail': ('ui.pages.news_detail', 'build'),
    'news_page': ('ui.pages.news_page', 'build'),
}

_P = 2 ** 255 - 19
_L = 2 ** 252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _xrecover(y):
    xx = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P) % _P
    x = pow(xx, (_P + 3) // 8, _P)
    if (x * x - xx) % _P:
        x = x * _I % _P
    if (x * x - xx) % _P:
        return None
    if x & 1:
        x = _P - x
    return x


_BY = 4 * pow(5, _P - 2, _P) % _P
_BX = _xrecover(_BY)
_BASE = (_BX, _BY, 1, _BX * _BY % _P)


def _pt_add(p1, p2):
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = (y1 - x1) * (y2 - x2) % _P
    b = (y1 + x1) * (y2 + x2) % _P
    c = 2 * t1 * t2 * _D % _P
    d = 2 * z1 * z2 % _P
    e = (b - a) % _P
    f = (d - c) % _P
    g = (d + c) % _P
    h = (b + a) % _P
    return e * f % _P, g * h % _P, f * g % _P, e * h % _P


def _pt_dbl(p1):
    x1, y1, z1, _ = p1
    a = x1 * x1 % _P
    b = y1 * y1 % _P
    c = 2 * z1 * z1 % _P
    d = (-a) % _P
    e = ((x1 + y1) * (x1 + y1) - a - b) % _P
    g = (d + b) % _P
    f = (g - c) % _P
    h = (d - b) % _P
    return e * f % _P, g * h % _P, f * g % _P, e * h % _P


def _pt_mul(p1, n):
    q = (0, 1, 1, 0)
    while n:
        if n & 1:
            q = _pt_add(q, p1)
        p1 = _pt_dbl(p1)
        n >>= 1
    return q


def _pt_dec(raw):
    if not isinstance(raw, (bytes, bytearray)) or len(raw) != 32:
        return None
    y = int.from_bytes(raw, 'little') & ((1 << 255) - 1)
    if y >= _P:
        return None
    sign = raw[31] >> 7
    x = _xrecover(y)
    if x is None or (x == 0 and sign):
        return None
    if (x & 1) != sign:
        x = _P - x
    return x, y, 1, x * y % _P


def _pt_enc(p1):
    x, y, z, _ = p1
    zi = pow(z, _P - 2, _P)
    x = x * zi % _P
    y = y * zi % _P
    return (y | ((x & 1) << 255)).to_bytes(32, 'little')


def _verify_sig(pub, sig, msg):
    if not isinstance(pub, (bytes, bytearray)) or len(pub) != 32:
        return False
    if not isinstance(sig, (bytes, bytearray)) or len(sig) != 64:
        return False
    a = _pt_dec(pub)
    r = _pt_dec(sig[:32])
    if a is None or r is None:
        return False
    s = int.from_bytes(sig[32:], 'little')
    if s >= _L:
        return False
    h = int.from_bytes(
        hashlib.sha512(bytes(sig[:32]) + bytes(pub) + bytes(msg)).digest(),
        'little',
    ) % _L
    return _pt_enc(_pt_mul(_BASE, s)) == _pt_enc(
        _pt_add(r, _pt_mul(a, h))
    )


class _LoadedLoader:
    def __init__(self, module):
        self.module = module

    def create_module(self, spec):
        return self.module

    def exec_module(self, module):
        return None


class _Finder:
    def find_spec(self, fullname, path=None, target=None):
        if _SAFE_MODE or fullname == 'core.hotload':
            return None
        if fullname in _BLOCKED:
            return None
        if fullname in _APPROVED:
            return _load_external_spec(fullname)
        if fullname in _HOTFIX_MODULES:
            return _load_builtin_hotfix_spec(fullname)
        return None


_SAFE_MODE = False
_INSTALLED = False
_FINDER = None
_BASE_OVERRIDE = None
_SCL = None
_APPROVED = {}
_BLOCKED = set()
_HOTFIXES = []
_HOTFIX_MODULES = set()
_APPLIED_IDS = set()
_APPLIED_PATCHES = {}
_APPLIED_SNAPSHOTS = []
_REJECTS = set()
_MODULE_VERSION = ''
_HOTFIX_VERSION = ''
_MESSAGES = []
_ERRORS = []
_WINDOW = None
_CURRENT_PAGE = ''


def set_base_dir(path):
    global _BASE_OVERRIDE
    _BASE_OVERRIDE = Path(path).resolve() if path else None


def _base_dir():
    if _BASE_OVERRIDE is not None:
        return _BASE_OVERRIDE
    env = os.environ.get('SCL_LAUNCHER_BASE', '').strip()
    if env:
        return Path(env)
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _root():
    global _SCL
    if _SCL is None:
        _SCL = _base_dir() / 'SCL'
    return _SCL


def scl_dir():
    return _root()


def _log(message):
    try:
        log_dir = _root() / 'log'
        log_dir.mkdir(parents=True, exist_ok=True)
        with (log_dir / 'hotload.log').open('a', encoding='utf-8') as fp:
            fp.write(f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] {message}\n')
    except Exception:
        pass


def _message(message):
    _MESSAGES.append(str(message))
    _log(message)


def _kernel():
    try:
        from core import release_info
        return f'DLL{release_info.EXECUTABLE_BUILD}'
    except Exception:
        return 'DLL13'


def _kernel_num(value):
    text = str(value or '').strip().upper()
    if text.startswith('DLL'):
        text = text[3:]
    try:
        return int(text)
    except Exception:
        return -1


def _kernel_range_ok(data, item=None):
    current = _kernel_num(_kernel())
    def _check(lo, hi):
        if lo:
            n = _kernel_num(lo)
            if n < 0 or current < n:
                return False
        if hi:
            n = _kernel_num(hi)
            if n < 0 or current > n:
                return False
        return True
    source = data if item is None else item
    if not _check(source.get('min_kernel'), source.get('max_kernel')):
        return False
    if item is not None and not _check(data.get('min_kernel'), data.get('max_kernel')):
        return False
    return True


def _valid_name(name):
    if not isinstance(name, str) or not name or '..' in name:
        return False
    if name.startswith('/') or '/' in name or '\\' in name:
        return False
    parts = name.split('.')
    if any((not p or p == '__init__' or not p.replace('_', 'a').isalnum() or not p.isascii()) for p in parts):
        return False
    if len(parts) == 2:
        return parts[0] == 'core' and parts[1] != 'hotload'
    if len(parts) == 3:
        return parts[0] == 'ui' and parts[1] in ('pages', 'widgets')
    return False


def _write_reject(entry):
    entry = str(entry or '').strip()
    if not entry or entry in _REJECTS:
        return
    _REJECTS.add(entry)
    try:
        state = _root() / 'state'
        state.mkdir(parents=True, exist_ok=True)
        with (state / 'reject.list').open('a', encoding='utf-8') as fp:
            fp.write(entry + '\n')
    except Exception:
        pass


def _read_rejects():
    try:
        for line in (_root() / 'state' / 'reject.list').read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if line:
                _REJECTS.add(line)
    except OSError:
        pass


def _id_key(value):
    text = str(value or '')
    out = []
    num = ''
    for ch in text:
        if ch.isdigit():
            num += ch
        else:
            if num:
                out.append((0, int(num)))
                num = ''
            out.append((1, ch))
    if num:
        out.append((0, int(num)))
    return out


def _verify_manifest(raw, sig):
    try:
        return _verify_sig(PUBLIC_KEY, sig, raw)
    except Exception:
        return False


def _manifest_from_zip(path):
    with zipfile.ZipFile(path) as zf:
        names = {n.replace('\\', '/'): n for n in zf.namelist()}
        if 'manifest.json' not in names or 'manifest.sig' not in names:
            raise ValueError('缺少 manifest.json / manifest.sig')
        raw = zf.read(names['manifest.json'])
        sig = zf.read(names['manifest.sig'])
    if not _verify_manifest(raw, sig):
        raise ValueError('manifest 签名无效')
    data = json.loads(raw.decode('utf-8'))
    if not isinstance(data, dict):
        raise ValueError('manifest 格式无效')
    return data, raw, sig, zf


def _safe_extract_member(zf, member, target):
    rel = member.replace('\\', '/')
    if rel.startswith('/') or '..' in rel.split('/') or ':' in rel:
        raise ValueError('压缩包路径非法')
    dest = Path(target)
    dest.mkdir(parents=True, exist_ok=True)
    out = dest / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + '.tmp')
    with zf.open(member) as src, tmp.open('wb') as dst:
        while True:
            chunk = src.read(65536)
            if not chunk:
                break
            dst.write(chunk)
    os.replace(tmp, out)


def _apply_pending():
    state = _root() / 'state'
    pending = None
    for name in ('pending', 'pending.json'):
        path = state / name
        if path.is_file():
            pending = path
            break
    if pending is None:
        return
    try:
        data = json.loads(pending.read_text(encoding='utf-8'))
        kind = str(data.get('kind') or '').lower()
        src = str(data.get('archive') or data.get('zip') or data.get('path') or '')
        if not src:
            raise ValueError('pending 缺少 archive')
        src_path = Path(src)
        if not src_path.is_absolute():
            src_path = _root() / src_path
        if not src_path.is_file():
            raise ValueError('pending 包不存在')
        expected = str(data.get('sha256') or '').lower()
        actual = hashlib.sha256(src_path.read_bytes()).hexdigest()
        if expected and expected != actual:
            raise ValueError('pending 包签名校验失败')
        if kind not in ('modules', 'hotfix'):
            raise ValueError('pending 类型未知')
        mdata, raw, sig, _ = _manifest_from_zip(src_path)
        if not _kernel_range_ok(mdata):
            raise ValueError('pending 版本闸不匹配')
        target_dir = _root() / kind
        if kind == 'modules':
            backup = _root() / 'backup' / 'modules'
            try:
                if backup.exists():
                    for child in backup.iterdir():
                        if child.is_dir():
                            import shutil
                            shutil.rmtree(child, ignore_errors=True)
                        else:
                            child.unlink(missing_ok=True)
                if target_dir.is_dir():
                    backup.mkdir(parents=True, exist_ok=True)
                    import shutil
                    for child in target_dir.iterdir():
                        if child.is_dir():
                            shutil.copytree(child, backup / child.name, dirs_exist_ok=True)
                        elif child.is_file():
                            shutil.copy2(child, backup / child.name)
            except Exception:
                pass
        with zipfile.ZipFile(src_path) as zf:
            entries = (mdata.get('modules') or []) if kind == 'modules' else (
                mdata.get('hotfixes') or mdata.get('patches') or []
            )
            if not isinstance(entries, list):
                raise ValueError('manifest 条目无效')
            allowed = {}
            for item in entries:
                if not isinstance(item, dict):
                    continue
                name = str(item.get('name') or item.get('target') or '')
                file_name = str(item.get('file') or '')
                if not name or not file_name or '/' in file_name or '\\' in file_name or '..' in file_name:
                    continue
                member = None
                for n in zf.namelist():
                    if n.replace('\\', '/') == file_name:
                        member = n
                        break
                if member is None:
                    raise ValueError(f'缺少模块文件: {file_name}')
                payload = zf.read(member)
                expected_sha = str(item.get('sha256') or '').lower()
                if expected_sha and hashlib.sha256(payload).hexdigest() != expected_sha:
                    raise ValueError(f'文件校验失败: {file_name}')
                allowed[file_name] = payload
            target_dir.mkdir(parents=True, exist_ok=True)
            for file_name, payload in allowed.items():
                tmp = target_dir / (file_name + '.tmp')
                tmp.write_bytes(payload)
                os.replace(tmp, target_dir / file_name)
            (target_dir / 'manifest.json').write_bytes(raw)
            (target_dir / 'manifest.sig').write_bytes(sig)
        pending.unlink(missing_ok=True)
        try:
            (state / 'applied').write_text(
                json.dumps({
                    'kind': kind,
                    'version': mdata.get('version', ''),
                    'time': time.time(),
                }, ensure_ascii=False),
                encoding='utf-8',
            )
        except OSError:
            pass
        _message(f'已应用 pending {kind} {mdata.get("version", "")}')
    except Exception as exc:
        _message(f'应用 pending 失败：{exc}')
        try:
            pending.rename(pending.with_name(pending.name + '.failed'))
        except OSError:
            try:
                pending.unlink()
            except OSError:
                pass


def _parse_manifest(kind):
    global _MODULE_VERSION, _HOTFIX_VERSION
    folder = _root() / kind
    mpath = folder / 'manifest.json'
    spath = folder / 'manifest.sig'
    if not mpath.is_file() or not spath.is_file():
        return
    try:
        raw = mpath.read_bytes()
        sig = spath.read_bytes()
        if not _verify_manifest(raw, sig):
            _message(f'{kind} manifest 签名错误，已忽略整份')
            return
        data = json.loads(raw.decode('utf-8'))
        if not isinstance(data, dict) or not _kernel_range_ok(data):
            _message(f'{kind} manifest 版本闸不匹配')
            return
        version = str(data.get('version') or '')
        if kind == 'modules':
            _MODULE_VERSION = version
            items = data.get('modules') or []
        else:
            _HOTFIX_VERSION = version
            items = data.get('hotfixes') or data.get('patches') or []
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            if not _kernel_range_ok(data, item):
                continue
            if kind == 'modules':
                name = str(item.get('name') or '')
                file_name = str(item.get('file') or '')
                sha = str(item.get('sha256') or '').lower()
                if not _valid_name(name) or not file_name:
                    continue
                if '/' in file_name or '\\' in file_name or '..' in file_name:
                    continue
                path = folder / file_name
                if not path.is_file():
                    _message(f'模块文件缺失: {name}')
                    continue
                actual = hashlib.sha256(path.read_bytes()).hexdigest()
                if not sha or actual != sha:
                    _write_reject(f'{name}@{version}')
                    _message(f'模块校验失败: {name}')
                    continue
                if f'{name}@{version}' in _REJECTS or f'{name}@{sha}' in _REJECTS:
                    continue
                reqs = item.get('requires') or []
                if not isinstance(reqs, list):
                    reqs = []
                bad_req = False
                for req in reqs:
                    rname = str(req)
                    if not _valid_name(rname):
                        bad_req = True
                        break
                if bad_req:
                    continue
                _APPROVED[name] = {
                    'name': name,
                    'file': file_name,
                    'path': path,
                    'sha256': sha,
                    'version': version,
                    'requires': [str(r) for r in reqs],
                }
            else:
                target = str(item.get('target') or '')
                if ':' not in target:
                    module = str(item.get('module') or item.get('name') or '')
                    if module:
                        target = f'{module}:{target}'
                if ':' not in target:
                    continue
                modname, symbol = target.split(':', 1)
                if not _valid_name(modname) or not symbol:
                    continue
                if symbol.startswith('_') or '..' in symbol:
                    continue
                identifier = str(item.get('id') or '')
                if not identifier:
                    identifier = f'h{len(_HOTFIXES) + 1}'
                file_name = str(item.get('file') or '')
                if not file_name or '/' in file_name or '\\' in file_name or '..' in file_name:
                    continue
                path = folder / file_name
                sha = str(item.get('sha256') or '').lower()
                if not path.is_file():
                    _message(f'热补丁文件缺失: {file_name}')
                    continue
                actual = hashlib.sha256(path.read_bytes()).hexdigest()
                if not sha or actual != sha:
                    _write_reject(f'{target}@{identifier}')
                    _message(f'热补丁校验失败: {target}@{identifier}')
                    continue
                fingerprint = str(item.get('fingerprint') or '').lower()
                if fingerprint and not fingerprint.startswith('sha1:'):
                    fingerprint = 'sha1:' + fingerprint
                reqs = item.get('requires') or []
                if not isinstance(reqs, list):
                    reqs = []
                _HOTFIXES.append({
                    'id': identifier,
                    'target': target,
                    'module': modname,
                    'symbol': symbol,
                    'path': path,
                    'sha256': sha,
                    'fingerprint': fingerprint,
                    'requires': [str(r) for r in reqs],
                })
                _HOTFIX_MODULES.add(modname)
    except Exception as exc:
        _message(f'{kind} manifest 读取失败：{exc}')


def _get_attr(module, symbol):
    obj = module
    for part in str(symbol).split('.'):
        obj = getattr(obj, part)
    return obj


def _code_fingerprints(obj):
    code = getattr(obj, '__code__', None)
    if code is None:
        func = getattr(obj, '__func__', None)
        code = getattr(func, '__code__', None)
    if code is None:
        return set()
    raw = bytes(code.co_code)
    variants = {raw}
    stripped = raw
    while stripped.startswith(bytes((9, 0))):
        stripped = stripped[2:]
    variants.add(stripped)
    return {'sha1:' + hashlib.sha1(item).hexdigest() for item in variants}


def _code_fingerprint(obj):
    values = sorted(_code_fingerprints(obj))
    return values[0] if values else ''


def _restore_snapshot(modname, snapshot):
    module = sys.modules.get(modname)
    if module is None:
        return
    try:
        for key in list(module.__dict__):
            if key not in snapshot and key != '__builtins__':
                try:
                    delattr(module, key)
                except Exception:
                    module.__dict__.pop(key, None)
        for key, value in snapshot.items():
            if module.__dict__.get(key) is not value:
                try:
                    setattr(module, key, value)
                except Exception:
                    module.__dict__[key] = value
    except Exception:
        pass


def _restore_all_hotfixes():
    for modname, snapshot in reversed(_APPLIED_SNAPSHOTS):
        _restore_snapshot(modname, snapshot)
    _APPLIED_SNAPSHOTS.clear()
    _APPLIED_PATCHES.clear()
    _APPLIED_IDS.clear()


def _requirements_ok(entry):
    for req in entry.get('requires') or []:
        req = str(req)
        if req in _APPLIED_IDS:
            continue
        if ':' not in req and req in _APPROVED:
            continue
        if req in sys.modules:
            continue
        return False
    return True


def _run_patch(entry):
    target = entry['target']
    pid = entry['id']
    key = f'{target}@{pid}'
    if key in _REJECTS or key in _APPLIED_PATCHES:
        return False
    if not _requirements_ok(entry):
        _message(f'补丁依赖未满足，跳过: {key}')
        return False
    module = sys.modules.get(entry['module'])
    if module is None:
        try:
            module = importlib.import_module(entry['module'])
        except Exception:
            return False
    try:
        host = _get_attr(module, entry['symbol'])
    except Exception as exc:
        _message(f'补丁目标不存在: {key}: {exc}')
        return False
    expected = entry.get('fingerprint') or ''
    if expected:
        actual = _code_fingerprints(host)
        if expected not in actual:
            _write_reject(key)
            _message(f'宿主代码已变，补丁不适用: {key}')
            return False
    snapshot = dict(module.__dict__)
    try:
        loader = SourcelessFileLoader(
            f'_scl_hotfix_{hashlib.sha1(key.encode()).hexdigest()[:10]}',
            str(entry['path']),
        )
        spec = importlib.util.spec_from_loader(loader.name, loader)
        if spec is None:
            raise ImportError('无法创建热补丁加载器')
        patch_mod = importlib.util.module_from_spec(spec)
        loader.exec_module(patch_mod)
        apply_fn = getattr(patch_mod, 'apply', None)
        if not callable(apply_fn):
            raise ValueError('热补丁缺少 apply()')
        apply_fn()
        _APPLIED_SNAPSHOTS.append((entry['module'], snapshot))
        _APPLIED_PATCHES[key] = entry
        _APPLIED_IDS.add(pid)
        _message(f'已应用热补丁: {key}')
        return True
    except Exception as exc:
        _restore_snapshot(entry['module'], snapshot)
        _write_reject(key)
        _message(f'热补丁应用失败，已回滚: {key}: {exc}')
        return False


def _apply_hotfixes_for(modname):
    if _SAFE_MODE:
        return
    entries = [e for e in _HOTFIXES if e['module'] == modname]
    if not entries:
        return
    entries.sort(key=lambda e: _id_key(e['id']))
    # 同一 target 只应用 id 最大的一个；其余写入 reject.list。
    winners = {}
    for entry in entries:
        target = entry['target']
        prev = winners.get(target)
        if prev is None or _id_key(entry['id']) > _id_key(prev['id']):
            winners[target] = entry
    for entry in entries:
        target = entry['target']
        if winners.get(target) is not entry:
            key = f"{target}@{entry['id']}"
            _write_reject(key)
            _message(f'同目标热补丁冲突，保留更大 id: {key}')
    for target in sorted(winners, key=lambda t: _id_key(winners[t]['id'])):
        _run_patch(winners[target])


def _set_parent_attr(name, module):
    parent_name, _, child = str(name).rpartition('.')
    parent = sys.modules.get(parent_name) if parent_name else None
    if parent is not None and child:
        try:
            setattr(parent, child, module)
        except Exception:
            pass


def _preload(name, spec):
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        if spec.loader is None:
            raise ImportError('no loader')
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    _set_parent_attr(name, module)
    return module


def _with_finder_disabled(fn):
    finder = _FINDER
    removed = False
    if finder is not None:
        try:
            sys.meta_path.remove(finder)
            removed = True
        except ValueError:
            pass
    try:
        return fn()
    finally:
        if removed and not _SAFE_MODE and finder not in sys.meta_path:
            sys.meta_path.insert(0, finder)


def _builtin_spec(name):
    def _find():
        return importlib.util.find_spec(name)
    return _with_finder_disabled(_find)


def _loaded_spec(name, module, origin=''):
    loader = _LoadedLoader(module)
    spec = importlib.util.spec_from_loader(
        name, loader, origin=origin or getattr(module, '__file__', None)
    )
    try:
        module.__loader__ = loader
        module.__spec__ = spec
    except Exception:
        pass
    return spec


def _load_external_spec(name):
    info = _APPROVED.get(name)
    if info is None:
        return None
    key_version = f"{name}@{info['version']}"
    if key_version in _REJECTS or f"{name}@{info['sha256']}" in _REJECTS:
        return None
    try:
        loader = SourcelessFileLoader(name, str(info['path']))
        spec = importlib.util.spec_from_loader(name, loader, origin=str(info['path']))
        if spec is None:
            raise ImportError('无法创建模块 spec')
        module = _preload(name, spec)
    except BaseException as exc:
        _write_reject(key_version)
        _message(f'外部模块导入失败，已回落内置: {name}: {exc}')
        _APPROVED.pop(name, None)
        sys.modules.pop(name, None)
        return None
    try:
        _apply_hotfixes_for(name)
    except Exception:
        pass
    return _loaded_spec(name, module, str(info['path']))


def _load_builtin_hotfix_spec(name):
    if not any(e['module'] == name for e in _HOTFIXES):
        return None
    try:
        spec = _builtin_spec(name)
        if spec is None or spec.loader is None:
            return None
        module = _preload(name, spec)
    except BaseException:
        sys.modules.pop(name, None)
        return None
    try:
        _apply_hotfixes_for(name)
    except Exception:
        pass
    return _loaded_spec(name, module, getattr(module, '__file__', '') or '')


def _ensure_dirs():
    root = _root()
    for name in ('modules', 'hotfix', 'theme', 'i18n', 'assets', 'state', 'backup', 'log'):
        try:
            (root / name).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    try:
        from core.resources import ensure_defaults
        ensure_defaults()
    except Exception:
        pass


def install():
    global _INSTALLED, _FINDER, _SCL, _SAFE_MODE, _MODULE_VERSION, _HOTFIX_VERSION
    global _BLOCKED
    if _INSTALLED:
        try:
            _restore_all_hotfixes()
        except Exception:
            pass
        if _FINDER is not None:
            try:
                sys.meta_path.remove(_FINDER)
            except ValueError:
                pass
    _SCL = None
    _APPROVED.clear()
    _BLOCKED = set()
    _HOTFIXES.clear()
    _HOTFIX_MODULES.clear()
    _APPLIED_PATCHES.clear()
    _APPLIED_IDS.clear()
    _APPLIED_SNAPSHOTS.clear()
    _REJECTS.clear()
    _MESSAGES.clear()
    _ERRORS.clear()
    _MODULE_VERSION = ''
    _HOTFIX_VERSION = ''
    _SAFE_MODE = False
    _ensure_dirs()
    _apply_pending()
    _read_rejects()

    state = _root() / 'state'
    helper_mode = any(
        arg in ('--prewarm', '--apply-update', '--launch-b64')
        or str(arg).startswith('--launch-b64=')
        for arg in sys.argv[1:]
    )
    try:
        boot_ok = state / 'boot_ok'
        count_file = state / 'crash_count'
        if helper_mode:
            count = 0
        else:
            try:
                count = int(count_file.read_text(encoding='utf-8').strip() or '0')
            except Exception:
                count = 0
        if not helper_mode and not boot_ok.exists() and count >= 2:
            # 连续两次启动未进入主界面：拒绝当前 hotfix，还原 modules 备份并安全模式。
            _restore_backup_modules()
            try:
                _parse_manifest('hotfix')
                for entry in _HOTFIXES:
                    _write_reject(f"{entry['target']}@{entry['id']}")
            except Exception:
                pass
            _SAFE_MODE = True
            _message('连续启动失败，已进入安全模式并还原外部模块')
            try:
                count_file.write_text('0', encoding='utf-8')
            except OSError:
                pass
        elif not helper_mode:
            try:
                boot_ok.unlink(missing_ok=True)
            except OSError:
                pass
            try:
                count_file.write_text(str(count + 1), encoding='utf-8')
            except OSError:
                pass
    except Exception:
        pass

    if _SAFE_MODE:
        _HOTFIXES.clear()
        _APPROVED.clear()
        _HOTFIX_MODULES.clear()
        _INSTALLED = True
        return
    _parse_manifest('modules')
    _parse_manifest('hotfix')
    for name in list(_HOTFIX_MODULES):
        if name in sys.modules:
            try:
                _apply_hotfixes_for(name)
            except Exception:
                pass
    _FINDER = _Finder()
    sys.meta_path.insert(0, _FINDER)
    _INSTALLED = True
    try:
        importlib.invalidate_caches()
    except Exception:
        pass


def _restore_backup_modules():
    backup = _root() / 'backup' / 'modules'
    target = _root() / 'modules'
    if not backup.is_dir():
        # 没有旧备份时隔离当前 modules，避免下一次启动再次加载坏模块。
        try:
            if target.is_dir() and any(target.iterdir()):
                import shutil
                bad = _root() / 'backup' / f'failed_modules_{int(time.time())}'
                shutil.copytree(target, bad, dirs_exist_ok=True)
                for child in list(target.iterdir()):
                    if child.is_dir():
                        shutil.rmtree(child, ignore_errors=True)
                    else:
                        child.unlink(missing_ok=True)
        except Exception:
            pass
        return
    try:
        target.mkdir(parents=True, exist_ok=True)
        import shutil
        for child in list(target.iterdir()):
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)
        for child in backup.iterdir():
            if child.is_dir():
                shutil.copytree(child, target / child.name, dirs_exist_ok=True)
            elif child.is_file():
                shutil.copy2(child, target / child.name)
    except Exception as exc:
        _message(f'还原 modules 备份失败：{exc}')



def verify_package(package_path):
    """校验三通道发布包：签名、版本闸、白名单与文件哈希。"""
    result = {'ok': False, 'errors': [], 'kind': '', 'version': '', 'manifest': None}
    errors = result['errors']
    try:
        with zipfile.ZipFile(package_path) as zf:
            names = {n.replace('\\', '/'): n for n in zf.namelist()}
            if 'manifest.json' not in names or 'manifest.sig' not in names:
                errors.append('缺少 manifest.json / manifest.sig')
                return result
            raw = zf.read(names['manifest.json'])
            sig = zf.read(names['manifest.sig'])
            if not _verify_manifest(raw, sig):
                errors.append('manifest 签名无效')
                return result
            data = json.loads(raw.decode('utf-8'))
            if not isinstance(data, dict):
                errors.append('manifest 格式无效')
                return result
            result['manifest'] = data
            result['version'] = str(data.get('version') or '')
            if not _kernel_range_ok(data):
                errors.append('版本闸不匹配')
            entries = data.get('modules')
            if isinstance(entries, list):
                result['kind'] = 'modules'
            else:
                entries = data.get('hotfixes') or data.get('patches') or []
                result['kind'] = 'hotfix'
            if not isinstance(entries, list) or not entries:
                errors.append('manifest 没有条目')
                return result
            for item in entries:
                if not isinstance(item, dict):
                    errors.append('manifest 条目无效')
                    continue
                file_name = str(item.get('file') or '')
                if not file_name or '/' in file_name or '\\' in file_name or '..' in file_name:
                    errors.append(f'非法文件名: {file_name}')
                    continue
                member = names.get(file_name)
                if member is None:
                    errors.append(f'缺少文件: {file_name}')
                    continue
                expected = str(item.get('sha256') or '').lower()
                actual = hashlib.sha256(zf.read(member)).hexdigest()
                if not expected or actual != expected:
                    errors.append(f'文件哈希不匹配: {file_name}')
                if result['kind'] == 'modules':
                    if not _valid_name(str(item.get('name') or '')):
                        errors.append(f'非法模块名: {item.get("name")}')
                else:
                    target = str(item.get('target') or '')
                    if ':' not in target:
                        module = str(item.get('module') or item.get('name') or '')
                        target = f'{module}:{target}' if module else target
                    module_name = target.split(':', 1)[0] if ':' in target else ''
                    if not _valid_name(module_name):
                        errors.append(f'非法热补丁目标: {target}')
    except Exception as exc:
        errors.append(f'包读取失败: {exc}')
    result['ok'] = not errors
    return result

def mark_boot_ok():
    state = _root() / 'state'
    try:
        state.mkdir(parents=True, exist_ok=True)
        (state / 'boot_ok').write_text(
            json.dumps({'time': time.time(), 'kernel': _kernel()}, ensure_ascii=False),
            encoding='utf-8',
        )
        (state / 'crash_count').write_text('0', encoding='utf-8')
    except OSError:
        pass


def is_safe_mode():
    return bool(_SAFE_MODE)


def safe_mode():
    global _SAFE_MODE
    _restore_all_hotfixes()
    _SAFE_MODE = True
    _APPROVED.clear()
    _HOTFIXES.clear()
    _HOTFIX_MODULES.clear()
    _BLOCKED.clear()
    finder = _FINDER
    if finder is not None:
        try:
            sys.meta_path.remove(finder)
        except ValueError:
            pass
    _message('已手动进入安全模式')
    try:
        if _WINDOW is not None:
            _WINDOW._sync_safe_mode_banner()
    except Exception:
        pass


def _record_error(sym, exc):
    _ERRORS.append({'sym': str(sym), 'error': repr(exc)})
    _log(f'dispatch/wire 异常 {sym}: {exc!r}')
    try:
        try:
            import traceback
            _log(traceback.format_exc())
        except Exception:
            pass
    except Exception:
        pass


def _resolve(sym):
    if not isinstance(sym, str) or ':' not in sym:
        raise ValueError(f'无效符号: {sym}')
    modname, attr = sym.split(':', 1)
    if modname in _HOTFIX_MODULES and modname in sys.modules:
        try:
            _apply_hotfixes_for(modname)
        except Exception:
            pass
    module = importlib.import_module(modname)
    obj = module
    for part in attr.split('.'):
        obj = getattr(obj, part)
    return obj


def _trim_args(fn, args):
    try:
        sig = inspect.signature(fn)
    except Exception:
        return args
    params = list(sig.parameters.values())
    if any(p.kind in (inspect.Parameter.VAR_POSITIONAL,) for p in params):
        return args
    max_pos = sum(
        1 for p in params
        if p.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        )
    )
    return tuple(args[:max_pos])


def dispatch(sym, *args, **kwargs):
    try:
        fn = _resolve(sym)
        if kwargs:
            return fn(*args, **kwargs)
        return fn(*args)
    except Exception as exc:
        _record_error(sym, exc)
        return None


def wire(widget, signal_name, sym_or_fn):
    def slot(*args):
        try:
            if callable(sym_or_fn):
                fn = sym_or_fn
            else:
                fn = _resolve(sym_or_fn)
                if not callable(fn):
                    return None
            call_args = _trim_args(fn, args)
            return fn(*call_args)
        except Exception as exc:
            _record_error(sym_or_fn if isinstance(sym_or_fn, str) else signal_name, exc)
            return None
    signal = getattr(widget, str(signal_name))
    signal.connect(slot)
    try:
        slots = getattr(widget, '_hotload_slots', None)
        if slots is None:
            slots = []
            widget._hotload_slots = slots
        slots.append(slot)
    except Exception:
        pass
    return slot


def _module_is_external(modname):
    return modname in _APPROVED or modname in _HOTFIX_MODULES


def _call_entry(entry, ctx):
    try:
        sig = inspect.signature(entry)
        params = [
            p for p in sig.parameters.values()
            if p.kind in (
                inspect.Parameter.POSITIONAL_ONLY,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                inspect.Parameter.VAR_POSITIONAL,
            )
        ]
        if not params:
            return entry()
    except Exception:
        pass
    return entry(ctx)


def build(mod_spec, ctx=None):
    if isinstance(mod_spec, str):
        mod_spec = (
            PAGES.get(mod_spec)
            or PAGE_ALIASES.get(mod_spec)
            or (mod_spec, 'build')
        )
    if not isinstance(mod_spec, (tuple, list)) or len(mod_spec) < 2:
        raise ValueError(f'无效页面 spec: {mod_spec!r}')
    modname = str(mod_spec[0])
    entry_name = str(mod_spec[1])
    ctx = {} if ctx is None else ctx
    external_attempt = _module_is_external(modname) and modname not in _BLOCKED
    try:
        module = importlib.import_module(modname)
        entry = getattr(module, entry_name)
        return _call_entry(entry, ctx)
    except Exception:
        if not external_attempt:
            raise
        # 外部版本构建失败：丢弃并使用内置版本重新构建。
        _BLOCKED.add(modname)
        info = _APPROVED.pop(modname, None)
        if info is not None:
            _write_reject(f"{modname}@{info.get('version', '')}")
            _message(f'外部页面构建失败，已回退内置: {modname}')
        sys.modules.pop(modname, None)
        try:
            importlib.invalidate_caches()
        except Exception:
            pass
        module = importlib.import_module(modname)
        entry = getattr(module, entry_name)
        return _call_entry(entry, ctx)


def replace_widget(layout, old, mod_spec):
    ctx = {}
    if isinstance(mod_spec, (tuple, list)) and len(mod_spec) >= 3:
        maybe = mod_spec[2]
        if isinstance(maybe, dict):
            ctx = maybe
    widget = build(mod_spec, ctx)
    if widget is None:
        return None
    try:
        index = layout.indexOf(old)
        if index >= 0:
            layout.removeWidget(old)
            layout.insertWidget(index, widget)
        else:
            layout.addWidget(widget)
        widget.show()
        old.deleteLater()
    except Exception:
        try:
            old.deleteLater()
        except Exception:
            pass
    return widget


def set_current_page(page):
    global _CURRENT_PAGE
    _CURRENT_PAGE = str(page or '')


def register_window(window):
    global _WINDOW
    _WINDOW = window


def _save_page_state(window):
    state = {}
    try:
        stack = getattr(window, 'page_stack', None)
        if stack is not None:
            state['index'] = stack.currentIndex()
        last = getattr(window, '_last_page_data', None)
        if last is not None:
            state['last'] = last
        state['name'] = getattr(window, '_current_page_name', '')
    except Exception:
        pass
    return state


def _restore_page_state(window, state):
    if not state:
        return
    try:
        restore = getattr(window, '_restore_ui_state', None)
        if callable(restore):
            restore(state)
            return
    except Exception:
        pass
    try:
        index = state.get('index')
        if index is not None and hasattr(window, '_open_page'):
            window._open_page(index)
    except Exception:
        pass


def rebuild_ui(fn):
    app = None
    qtw = sys.modules.get('PySide6.QtWidgets')
    if qtw is not None:
        try:
            app = qtw.QApplication.instance()
        except Exception:
            app = None
    window = _WINDOW
    if window is None and app is not None:
        try:
            window = app.activeWindow()
            if window is None:
                for candidate in app.topLevelWidgets():
                    if candidate.isVisible() and hasattr(candidate, 'page_stack'):
                        window = candidate
                        break
        except Exception:
            window = None
    geometry = None
    visible = False
    page_state = {}
    if window is not None:
        try:
            geometry = window.geometry()
            visible = bool(window.isVisible())
            page_state = _save_page_state(window)
        except Exception:
            geometry = None
        try:
            shutdown = getattr(window, '_shutdown_for_rebuild', None)
            if callable(shutdown):
                shutdown()
            else:
                window.hide()
        except Exception:
            pass
    for name in list(sys.modules):
        if name == 'ui' or name.startswith('ui.'):
            sys.modules.pop(name, None)
    try:
        importlib.invalidate_caches()
    except Exception:
        pass
    if window is not None and app is not None:
        try:
            window.deleteLater()
            for _ in range(3):
                app.processEvents()
        except Exception:
            pass
    result = fn()
    new_window = result if result is not None else None
    if new_window is None and app is not None:
        try:
            new_window = app.activeWindow()
        except Exception:
            new_window = None
    if new_window is not None:
        if geometry is not None:
            try:
                new_window.setGeometry(geometry)
            except Exception:
                pass
        try:
            _restore_page_state(new_window, page_state)
        except Exception:
            pass
        if visible:
            try:
                new_window.show()
            except Exception:
                pass
        if app is not None:
            try:
                app.processEvents()
            except Exception:
                pass
        register_window(new_window)
    return new_window


def kernel_version():
    try:
        from core import release_info
        return f'{release_info.CURRENT_VERSION}.DLL{release_info.EXECUTABLE_BUILD}'
    except Exception:
        return '1.11.5.DLL13'


def _layer_number(value):
    text = str(value or '').strip()
    end = len(text)
    while end > 0 and text[end - 1].isdigit():
        end -= 1
    digits = text[end:]
    if not digits:
        return '0'
    try:
        return str(int(digits))
    except Exception:
        return '0'


def version_label():
    try:
        from core import release_info
        kernel = f'DLL{release_info.EXECUTABLE_BUILD}'
    except Exception:
        kernel = 'DLL13'
    return f'{kernel}.h{_layer_number(_HOTFIX_VERSION)}.c{_layer_number(_MODULE_VERSION)}'


def status():
    return {
        'kernel': kernel_version(),
        'version': version_label(),
        'module_version': _MODULE_VERSION,
        'hotfix_version': _HOTFIX_VERSION,
        'safe_mode': bool(_SAFE_MODE),
        'modules': sorted(_APPROVED),
        'hotfixes': sorted(_APPLIED_PATCHES),
        'messages': list(_MESSAGES),
        'errors': list(_ERRORS),
    }


def crash_context(trigger_page='', exc_tb=None):
    try:
        import traceback
        tb = exc_tb if exc_tb is not None else sys.exc_info()[2]
        frames = traceback.extract_tb(tb) if tb else []
        summary = [
            {'file': f.filename, 'line': f.lineno, 'name': f.name}
            for f in frames[-15:]
        ]
    except Exception:
        summary = []
    return {
        'kernel': kernel_version(),
        'modules': _MODULE_VERSION,
        'hotfix': _HOTFIX_VERSION,
        'trigger_page': str(trigger_page or _CURRENT_PAGE or ''),
        'exception_type': '',
        'frames': summary,
    }
