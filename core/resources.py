"""外部资源（QSS / 中文文案 / 图标）的释放与读取。"""
from __future__ import annotations

import json
import os
import sys
import zipfile
from pathlib import Path

_I18N = None
_I18N_SIG = None


def _scl_dir():
    try:
        from core import hotload
        return hotload.scl_dir()
    except Exception:
        try:
            from core.paths import scl_dir
            return scl_dir()
        except Exception:
            if getattr(sys, 'frozen', False):
                base = Path(sys.executable).resolve().parent
            else:
                base = Path(__file__).resolve().parent.parent
            return base / 'SCL'


def default_pack_path():
    candidates = []
    if getattr(sys, 'frozen', False) and getattr(sys, '_MEIPASS', ''):
        candidates.append(Path(sys._MEIPASS) / 'data' / 'default_resources.zip')
    candidates.append(Path(__file__).resolve().parent.parent / 'data' / 'default_resources.zip')
    for path in candidates:
        if path.is_file():
            return path
    return None


def ensure_defaults():
    """首次启动释放默认外部资源；用户已有文件绝不覆盖。"""
    root = _scl_dir()
    pack = default_pack_path()
    if pack is None:
        return
    try:
        with zipfile.ZipFile(pack) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                rel = info.filename.replace('\\', '/')
                if rel.startswith('/') or '..' in rel.split('/'):
                    continue
                dest = root / rel
                if dest.is_file() and dest.stat().st_size > 0:
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(dest.name + '.tmp')
                with zf.open(info) as src, tmp.open('wb') as out:
                    while True:
                        chunk = src.read(65536)
                        if not chunk:
                            break
                        out.write(chunk)
                os.replace(tmp, dest)
    except Exception:
        pass


def asset_path(name: str) -> Path:
    """优先读取 SCL/assets/ 下的外部图标，返回路径（不保证存在）。"""
    name = str(name or '').replace('\\', '/').lstrip('/')
    root = _scl_dir() / 'assets' / name
    if root.is_file():
        return root
    ensure_defaults()
    if root.is_file():
        return root
    # 源码/测试环境兜底：仅当仓库原始资源仍存在时使用。
    if not getattr(sys, 'frozen', False):
        repo = Path(__file__).resolve().parent.parent
        for base, sub in ((repo / 'ui' / 'imgs', ''), (repo / 'ui' / 'pcl_home' / 'assets', 'pcl_home/')):
            if name.startswith(sub):
                candidate = base / name[len(sub):]
                if candidate.is_file():
                    return candidate
    return root


def asset_root() -> Path:
    ensure_defaults()
    return _scl_dir() / 'assets'


def _validate_qss(text: str) -> bool:
    if not text or len(text) > 512 * 1024 or '\x00' in text:
        return False
    # 去掉注释后做基本括号/声明校验，坏 QSS 回落默认样式。
    cleaned = []
    i = 0
    n = len(text)
    while i < n:
        if text.startswith('/*', i):
            end = text.find('*/', i + 2)
            if end < 0:
                return False
            i = end + 2
            continue
        cleaned.append(text[i])
        i += 1
    body = ''.join(cleaned).strip()
    if not body or body.count('{') == 0:
        return False
    depth = 0
    for ch in body:
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth < 0:
                return False
    if depth != 0:
        return False
    return ':' in body


def read_app_qss(default_factory=None) -> str:
    ensure_defaults()
    path = _scl_dir() / 'theme' / 'app.qss'
    try:
        text = path.read_text(encoding='utf-8')
        if _validate_qss(text):
            return text
    except (OSError, UnicodeError):
        pass
    if callable(default_factory):
        try:
            return str(default_factory() or '')
        except Exception:
            return ''
    return ''


def tr(key: str, default: str = '') -> str:
    global _I18N, _I18N_SIG
    ensure_defaults()
    path = _scl_dir() / 'i18n' / 'zh_CN.json'
    try:
        stat = path.stat()
        sig = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        sig = None
    if _I18N is None or sig != _I18N_SIG:
        data = {}
        if sig is not None:
            try:
                loaded = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(loaded, dict):
                    data = loaded
            except (OSError, ValueError, UnicodeError):
                data = {}
        _I18N = data
        _I18N_SIG = sig
    value = _I18N.get(str(key)) if isinstance(_I18N, dict) else None
    if isinstance(value, str) and value:
        return value
    return str(default or '')
