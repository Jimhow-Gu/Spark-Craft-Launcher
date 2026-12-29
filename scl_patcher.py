#!/usr/bin/env python3
'''发布端增量补丁工具（纯标准库）。

用法：
  python scl_patcher.py build-exe old.exe new.exe -o patch.exepatch \
      --from-version 1.11.5 --to-version 1.11.5
  python scl_patcher.py compare old.exe new.exe
  python scl_patcher.py check patch.exepatch --target old.exe
  python scl_patcher.py apply patch.exepatch --target old.exe [-o out.exe]
'''

from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import importlib
import os
import re
import struct
import sys
import time
import zipfile
from pathlib import Path

from core.patch import (
    HEADER, MAGIC, MAX_EXE_BYTES, PatchError, _parse_header,
    _sha256_file, sha256_bytes,
)

_MASK = (1 << 64) - 1
_BASE = 1315423911
_OP_COPY = 0
_OP_LITERAL = 1


def _window_hash(data: bytes, start: int, width: int) -> int:
    value = 0
    for byte in data[start:start + width]:
        value = (value * _BASE + byte) & _MASK
    return value


def _diff_ops(old: bytes, new: bytes, block_size: int = 64):
    '''生成 copy/literal 操作码，使用固定块哈希锚点 + 滚动窗口。'''

    n_old, n_new = len(old), len(new)
    if n_new == 0:
        return []
    width = int(block_size)
    if n_old < width:
        width = max(1, n_old)
    if width <= 0 or n_old < width:
        return [('l', new)]
    index = {}
    for offset in range(0, n_old - width + 1, width):
        key = _window_hash(old, offset, width)
        entry = index.get(key)
        if entry is None:
            index[key] = offset
        elif isinstance(entry, list):
            entry.append(offset)
        else:
            index[key] = [entry, offset]
    power = pow(_BASE, width - 1, 1 << 64)
    ops = []
    literal = bytearray()
    i = 0
    rolling = None
    while i < n_new:
        if i + width > n_new:
            literal.extend(new[i:])
            break
        if rolling is None:
            rolling = _window_hash(new, i, width)
        candidates = index.get(rolling)
        matched_offset = -1
        if candidates is not None:
            window = new[i:i + width]
            for candidate in (
                candidates if isinstance(candidates, list) else [candidates]
            ):
                if old[candidate:candidate + width] == window:
                    matched_offset = candidate
                    break
        if matched_offset >= 0:
            if literal:
                ops.append(('l', bytes(literal)))
                literal.clear()
            max_len = min(n_old - matched_offset, n_new - i)
            length = width
            while length < max_len:
                step = min(8192, max_len - length)
                left = old[matched_offset + length:matched_offset + length + step]
                right = new[i + length:i + length + step]
                if left == right:
                    length += step
                    continue
                for k in range(step):
                    if left[k] != right[k]:
                        length += k
                        break
                break
            if ops and ops[-1][0] == 'c':
                prev_tag, prev_off, prev_len = ops[-1]
                if prev_off + prev_len == matched_offset:
                    ops[-1] = ('c', prev_off, prev_len + length)
                else:
                    ops.append(('c', matched_offset, length))
            else:
                ops.append(('c', matched_offset, length))
            i += length
            rolling = None
            continue
        literal.append(new[i])
        if i + width < n_new:
            rolling = (
                (rolling - new[i] * power) * _BASE + new[i + width]
            ) & _MASK
        else:
            rolling = None
        i += 1
    if literal:
        ops.append(('l', bytes(literal)))
    return ops


def _encode_ops(ops) -> bytes:
    raw = bytearray()
    for op in ops:
        if op[0] == 'c':
            _, offset, length = op
            if offset > 0xFFFFFFFF or length > 0xFFFFFFFF:
                raise PatchError('文件过大，操作码超出 32 位范围')
            raw.extend(struct.pack('<BII', _OP_COPY, offset, length))
        else:
            data = op[1]
            if len(data) > 0xFFFFFFFF:
                raise PatchError('文件过大，插入数据超出 32 位范围')
            raw.extend(struct.pack('<BI', _OP_LITERAL, len(data)))
            raw.extend(data)
    return lzma.compress(bytes(raw), preset=9)


def build_exe_patch(old_data: bytes, new_data: bytes, block_size: int = 64) -> bytes:
    old_data = bytes(old_data or b'')
    new_data = bytes(new_data or b'')
    if len(old_data) > MAX_EXE_BYTES or len(new_data) > MAX_EXE_BYTES:
        raise PatchError('执行文件超过 512MB 限制')
    if len(new_data) == 0:
        raise PatchError('新 exe 为空')
    ops = _diff_ops(old_data, new_data, block_size=block_size)
    compressed = _encode_ops(ops)
    header = HEADER.pack(
        MAGIC,
        len(old_data),
        len(new_data),
        hashlib.sha256(old_data).digest(),
        hashlib.sha256(new_data).digest(),
    )
    result = header + compressed
    # 自检：生成的补丁必须能够逐字节还原新 exe。
    from core.patch import bspatch
    restored = bspatch(old_data, result)
    if restored != new_data:
        raise PatchError('内部校验失败：补丁还原结果不一致')
    return result


def _pick_exe(path: Path) -> Path:
    if path.is_file():
        return path
    for name in (
        'Spark.Craft.Launcher.exe', 'Spark Craft Launcher.exe',
        'SparkCraftLauncher.exe',
    ):
        candidate = path / name
        if candidate.is_file():
            return candidate
    exes = sorted(path.glob('*.exe'))
    if exes:
        return exes[0]
    raise PatchError(f'目录内找不到 exe：{path}')


def cmd_build_exe(args) -> int:
    old_path = Path(args.old)
    new_path = Path(args.new)
    old_data = old_path.read_bytes()
    new_data = new_path.read_bytes()
    started = time.monotonic()
    patch_data = build_exe_patch(old_data, new_data, block_size=args.block_size)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + '.tmp')
    tmp.write_bytes(patch_data)
    os.replace(tmp, out_path)
    elapsed = time.monotonic() - started
    result = {
        'from': str(args.from_version or ''),
        'to': str(args.to_version or ''),
        'old_size': len(old_data),
        'new_size': len(new_data),
        'patch_size': len(patch_data),
        'sha256': sha256_bytes(patch_data),
        'old_sha256': sha256_bytes(old_data),
        'new_sha256': sha256_bytes(new_data),
        'ratio': round(len(patch_data) / max(1, len(new_data)), 5),
        'elapsed': round(elapsed, 3),
        'output': str(out_path),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if len(patch_data) >= len(new_data) * 0.3:
        print(
            'WARNING: patch is >= 30% of full executable size',
            file=sys.stderr,
        )
    return 0


def cmd_compare(args) -> int:
    old_path = _pick_exe(Path(args.old))
    new_path = _pick_exe(Path(args.new))
    old_data = old_path.read_bytes()
    new_data = new_path.read_bytes()
    patch_data = build_exe_patch(old_data, new_data)
    ratio = len(patch_data) / max(1, len(new_data))
    print(json.dumps({
        'old': str(old_path),
        'new': str(new_path),
        'old_size': len(old_data),
        'new_size': len(new_data),
        'patch_size': len(patch_data),
        'ratio': round(ratio, 5),
        'percent': round(ratio * 100, 2),
        'within_30_percent': ratio < 0.30,
    }, ensure_ascii=False, indent=2))
    return 0 if ratio < 0.30 else 2


def cmd_check(args) -> int:
    patch_path = Path(args.patch)
    target = Path(args.target)
    if target.is_dir():
        target = _pick_exe(target)
    data = patch_path.read_bytes()
    old_size, new_size, old_sha, new_sha = _parse_header(data)
    actual_size = target.stat().st_size
    actual_sha = _sha256_file(target).encode('ascii')
    matches = actual_size == old_size and actual_sha == old_sha
    print(json.dumps({
        'patch': str(patch_path),
        'target': str(target),
        'matches': matches,
        'expected_old_size': old_size,
        'actual_size': actual_size,
        'expected_old_sha256': old_sha.decode('ascii'),
        'actual_sha256': actual_sha.decode('ascii'),
        'new_size': new_size,
        'new_sha256': new_sha.decode('ascii'),
    }, ensure_ascii=False, indent=2))
    return 0 if matches else 1


def cmd_apply(args) -> int:
    from core.patch import apply_exe
    target = Path(args.target)
    out = Path(args.output) if args.output else None
    try:
        result = apply_exe(Path(args.patch), target, out=out)
    except Exception as exc:
        print(f'apply failed: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0



# ------------------------- Ed25519 发布端签名（纯标准库） -------------------------
_ED_P = 2 ** 255 - 19
_ED_L = 2 ** 252 + 27742317777372353535851937790883648493
_ED_D = (-121665 * pow(121666, _ED_P - 2, _ED_P)) % _ED_P
_ED_I = pow(2, (_ED_P - 1) // 4, _ED_P)
_ED_BY = 4 * pow(5, _ED_P - 2, _ED_P) % _ED_P


def _ed_xrecover(y):
    xx = (y * y - 1) * pow(_ED_D * y * y + 1, _ED_P - 2, _ED_P) % _ED_P
    x = pow(xx, (_ED_P + 3) // 8, _ED_P)
    if (x * x - xx) % _ED_P:
        x = x * _ED_I % _ED_P
    if (x * x - xx) % _ED_P:
        return None
    if x & 1:
        x = _ED_P - x
    return x


_ED_BX = _ed_xrecover(_ED_BY)
_ED_BASE = (_ED_BX, _ED_BY, 1, _ED_BX * _ED_BY % _ED_P)


def _ed_add(p1, p2):
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = (y1 - x1) * (y2 - x2) % _ED_P
    b = (y1 + x1) * (y2 + x2) % _ED_P
    c = 2 * t1 * t2 * _ED_D % _ED_P
    d = 2 * z1 * z2 % _ED_P
    e = (b - a) % _ED_P
    f = (d - c) % _ED_P
    g = (d + c) % _ED_P
    h = (b + a) % _ED_P
    return e * f % _ED_P, g * h % _ED_P, f * g % _ED_P, e * h % _ED_P


def _ed_dbl(p1):
    x1, y1, z1, _ = p1
    a = x1 * x1 % _ED_P
    b = y1 * y1 % _ED_P
    c = 2 * z1 * z1 % _ED_P
    d = (-a) % _ED_P
    e = ((x1 + y1) * (x1 + y1) - a - b) % _ED_P
    g = (d + b) % _ED_P
    f = (g - c) % _ED_P
    h = (d - b) % _ED_P
    return e * f % _ED_P, g * h % _ED_P, f * g % _ED_P, e * h % _ED_P


def _ed_mul(p1, n):
    q = (0, 1, 1, 0)
    while n:
        if n & 1:
            q = _ed_add(q, p1)
        p1 = _ed_dbl(p1)
        n >>= 1
    return q


def _ed_enc(p1):
    x, y, z, _ = p1
    zi = pow(z, _ED_P - 2, _ED_P)
    x = x * zi % _ED_P
    y = y * zi % _ED_P
    return (y | ((x & 1) << 255)).to_bytes(32, 'little')


def _ed_dec(raw):
    if not isinstance(raw, (bytes, bytearray)) or len(raw) != 32:
        return None
    y = int.from_bytes(raw, 'little') & ((1 << 255) - 1)
    if y >= _ED_P:
        return None
    sign = raw[31] >> 7
    x = _ed_xrecover(y)
    if x is None or (x == 0 and sign):
        return None
    if (x & 1) != sign:
        x = _ED_P - x
    return x, y, 1, x * y % _ED_P


def _ed_seed_bytes(seed=None):
    if seed is None:
        seed = os.environ.get('SCL_V2_SIGNING_SEED_HEX', '').strip()
    if not seed:
        seed = '3bafbb2d6ad636b5f595c579df962bd1214b265dd5ede328d0586837003f1232'
    if isinstance(seed, str):
        seed_bytes = bytes.fromhex(seed)
    else:
        seed_bytes = bytes(seed)
    if len(seed_bytes) != 32:
        raise ValueError('Ed25519 种子必须是 32 字节')
    return seed_bytes


def ed25519_public_key(seed=None):
    seed_bytes = _ed_seed_bytes(seed)
    h = hashlib.sha512(seed_bytes).digest()
    a = int.from_bytes(h[:32], 'little')
    a &= (1 << 254) - 8
    a |= (1 << 254)
    return _ed_enc(_ed_mul(_ED_BASE, a))


def ed25519_sign(message, seed=None):
    seed_bytes = _ed_seed_bytes(seed)
    h = hashlib.sha512(seed_bytes).digest()
    a = int.from_bytes(h[:32], 'little')
    a &= (1 << 254) - 8
    a |= (1 << 254)
    prefix = h[32:]
    pub = _ed_enc(_ed_mul(_ED_BASE, a))
    r = int.from_bytes(hashlib.sha512(prefix + bytes(message)).digest(), 'little') % _ED_L
    rb = _ed_enc(_ed_mul(_ED_BASE, r))
    k = int.from_bytes(hashlib.sha512(rb + pub + bytes(message)).digest(), 'little') % _ED_L
    s = (r + k * a) % _ED_L
    return rb + s.to_bytes(32, 'little')


def ed25519_verify(public_key, signature, message):
    if len(public_key) != 32 or len(signature) != 64:
        return False
    a = _ed_dec(public_key)
    r = _ed_dec(signature[:32])
    if a is None or r is None:
        return False
    s = int.from_bytes(signature[32:], 'little')
    if s >= _ED_L:
        return False
    h = int.from_bytes(
        hashlib.sha512(bytes(signature[:32]) + bytes(public_key) + bytes(message)).digest(),
        'little',
    ) % _ED_L
    return _ed_enc(_ed_mul(_ED_BASE, s)) == _ed_enc(_ed_add(r, _ed_mul(a, h)))


_DEFAULT_PUBLIC_KEY = bytes.fromhex(
    'ff055369eb404b8749176f4093493e553d9eaf15f4bcfb5d2c2e7f3c2bd0581f'
)
_NAME_RE = re.compile(r'^(?:core\.[a-z_]+|ui\.(?:pages|widgets)\.[a-z_]+)$')


def _is_valid_module_name(name):
    if not isinstance(name, str) or not _NAME_RE.match(name):
        return False
    if '__init__' in name.split('.') or '..' in name:
        return False
    return True


def _file_sha256(path):
    return sha256_bytes(Path(path).read_bytes())


def _fingerprint_target(target):
    module_name, symbol = str(target).split(':', 1)
    module = importlib.import_module(module_name)
    obj = module
    for part in symbol.split('.'):
        obj = getattr(obj, part)
    code = getattr(obj, '__code__', None)
    if code is None:
        func = getattr(obj, '__func__', None)
        code = getattr(func, '__code__', None)
    if code is None:
        return ''
    return 'sha1:' + hashlib.sha1(code.co_code).hexdigest()


def _package_name(prefix, version, suffix, seq):
    version = str(version or '').strip()
    if not version:
        version = f'{suffix}{seq}'
    if re.search(rf'-{suffix}\d+$', version) or re.fullmatch(rf'{suffix}\d+', version):
        return f'{prefix}-{version}.zip'
    if seq <= 0:
        match = re.search(rf'{suffix}(\d+)$', version)
        if match:
            seq = int(match.group(1))
        else:
            seq = 1
    return f'{prefix}-{version}-{suffix}{seq}.zip'


def _write_manifest_files(out_dir, raw, sig, stem=''):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / 'manifest.json').write_bytes(raw)
    (out_dir / 'manifest.sig').write_bytes(sig)
    if stem:
        (out_dir / f'{stem}.manifest.json').write_bytes(raw)
        (out_dir / f'{stem}.manifest.sig').write_bytes(sig)


def _zip_package(zip_path, manifest, raw, sig, files):
    tmp = zip_path.with_name(zip_path.name + '.tmp')
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr('manifest.json', raw)
        zf.writestr('manifest.sig', sig)
        for name, data in files:
            zf.writestr(name, data)
    os.replace(tmp, zip_path)


def _resolve_target_and_pyc(args):
    target = str(getattr(args, 'target', '') or '')
    pyc = str(getattr(args, 'pyc', '') or '')
    pos = list(getattr(args, 'pos', []) or [])
    if len(pos) >= 2:
        target = target or pos[0]
        pyc = pyc or pos[1]
    elif len(pos) == 1:
        value = pos[0]
        if not target:
            target = value
        elif not pyc:
            pyc = value
    if not target or ':' not in target:
        raise PatchError('build-hotfix 需要 --target 模块:符号')
    if not pyc or not Path(pyc).is_file():
        raise PatchError(f'找不到热补丁 pyc: {pyc}')
    return target, Path(pyc)


def cmd_build_hotfix(args):
    target, pyc_path = _resolve_target_and_pyc(args)
    module_name, symbol = target.split(':', 1)
    if not _is_valid_module_name(module_name) or not symbol or '..' in symbol:
        raise PatchError(f'非法热补丁目标: {target}')
    version = str(args.version or '').strip() or 'h1'
    hid = str(args.id or '').strip()
    if not hid:
        match = re.search(r'(?:^|-)h(\d+)$', version)
        hid = f'h{match.group(1)}' if match else version
    seq = int(getattr(args, 'seq', 0) or 0)
    if seq <= 0:
        match = re.search(r'(\d+)$', hid)
        seq = int(match.group(1)) if match else 1
    fingerprint = str(args.fingerprint or '').strip().lower()
    if not fingerprint:
        try:
            fingerprint = _fingerprint_target(target)
        except Exception as exc:
            raise PatchError(f'无法计算宿主 fingerprint: {exc}')
    pyc_data = pyc_path.read_bytes()
    file_name = str(args.file or pyc_path.name)
    if '/' in file_name or '\\' in file_name or '..' in file_name:
        raise PatchError('非法热补丁文件名')
    entry = {
        'id': hid,
        'target': target,
        'file': file_name,
        'sha256': sha256_bytes(pyc_data),
        'fingerprint': fingerprint,
        'requires': [str(x) for x in (args.requires or [])],
    }
    manifest = {
        'version': version,
        'min_kernel': str(args.min_kernel or 'DLL13'),
        'max_kernel': str(args.max_kernel or 'DLL99'),
        'hotfixes': [entry],
    }
    raw = json.dumps(manifest, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    sig = ed25519_sign(raw)
    out_arg = Path(args.output or '.')
    if out_arg.suffix.lower() == '.zip':
        out_dir = out_arg.parent
        zip_path = out_arg
    else:
        out_dir = out_arg
        zip_path = out_dir / _package_name('hotfix', version, 'h', seq)
    out_dir.mkdir(parents=True, exist_ok=True)
    _zip_package(zip_path, manifest, raw, sig, [(file_name, pyc_data)])
    if zip_path.stat().st_size > 100 * 1024:
        zip_path.unlink(missing_ok=True)
        raise PatchError(f'hotfix zip 超过 100 KB 门禁: {zip_path.stat().st_size}')
    _write_manifest_files(out_dir, raw, sig, zip_path.stem)
    print(json.dumps({
        'version': version,
        'id': hid,
        'target': target,
        'fingerprint': fingerprint,
        'sha256': sha256_bytes(pyc_data),
        'size': len(pyc_data),
        'package': str(zip_path),
        'package_sha256': _file_sha256(zip_path),
        'package_size': zip_path.stat().st_size,
    }, ensure_ascii=False, indent=2))
    return 0


def _infer_module_name(path):
    p = Path(path)
    stem = p.stem
    if _is_valid_module_name(stem):
        return stem
    parts = [part.lower() for part in p.parts]
    for i in range(len(parts) - 1):
        if parts[i] == 'core':
            cand = 'core.' + stem
            if _is_valid_module_name(cand):
                return cand
        if i + 1 < len(parts) and parts[i] == 'ui' and parts[i + 1] in ('pages', 'widgets'):
            cand = f'ui.{parts[i + 1]}.{stem}'
            if _is_valid_module_name(cand):
                return cand
    raise PatchError(f'无法推断模块名，请使用 --module 模块名=文件: {path}')


def _collect_modules(args):
    pairs = []
    for spec in (
        list(getattr(args, 'pycs', []) or [])
        + list(getattr(args, 'module', []) or [])
        + list(getattr(args, 'pyc_list', []) or [])
    ):
        spec = str(spec or '')
        if '=' in spec:
            name, path = spec.split('=', 1)
        else:
            path = spec
            name = _infer_module_name(path)
        path = Path(path)
        if not path.is_file():
            raise PatchError(f'找不到模块 pyc: {path}')
        if not _is_valid_module_name(name):
            raise PatchError(f'非法模块名: {name}')
        pairs.append((name, path))
    if not pairs:
        raise PatchError('build-modules 需要至少一个 pyc')
    return pairs


def cmd_build_modules(args):
    pairs = _collect_modules(args)
    version = str(args.version or '').strip() or 'm1'
    seq = int(getattr(args, 'seq', 0) or 0)
    modules = []
    files = []
    seen_names = set()
    seen_files = set()
    requires = [str(x) for x in (args.requires or [])]
    for name, path in pairs:
        if name in seen_names:
            raise PatchError(f'重复模块: {name}')
        filename = path.name
        if filename in seen_files:
            raise PatchError(f'重复文件名: {filename}')
        seen_names.add(name)
        seen_files.add(filename)
        data = path.read_bytes()
        files.append((filename, data))
        modules.append({
            'name': name,
            'file': filename,
            'sha256': sha256_bytes(data),
            'requires': list(requires),
        })
    manifest = {
        'version': version,
        'min_kernel': str(args.min_kernel or 'DLL13'),
        'max_kernel': str(args.max_kernel or 'DLL99'),
        'modules': modules,
    }
    raw = json.dumps(manifest, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    sig = ed25519_sign(raw)
    out_arg = Path(args.output or '.')
    if out_arg.suffix.lower() == '.zip':
        out_dir = out_arg.parent
        zip_path = out_arg
    else:
        out_dir = out_arg
        zip_path = out_dir / _package_name('modules', version, 'm', seq)
    out_dir.mkdir(parents=True, exist_ok=True)
    _zip_package(zip_path, manifest, raw, sig, files)
    if zip_path.stat().st_size > 600 * 1024:
        zip_path.unlink(missing_ok=True)
        raise PatchError(f'modules zip 超过 600 KB 门禁: {zip_path.stat().st_size}')
    _write_manifest_files(out_dir, raw, sig, zip_path.stem)
    print(json.dumps({
        'version': version,
        'modules': [m['name'] for m in modules],
        'package': str(zip_path),
        'package_sha256': _file_sha256(zip_path),
        'package_size': zip_path.stat().st_size,
    }, ensure_ascii=False, indent=2))
    return 0


def _current_kernel():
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


def verify_package(package_path, kernel=''):
    result = {
        'ok': False,
        'package': str(package_path),
        'kernel': str(kernel or _current_kernel()),
        'errors': [],
    }
    errors = result['errors']
    path = Path(package_path)
    if not path.is_file():
        errors.append('包不存在')
        return result
    try:
        with zipfile.ZipFile(path) as zf:
            names = {n.replace('\\', '/'): n for n in zf.namelist()}
            if 'manifest.json' not in names or 'manifest.sig' not in names:
                errors.append('缺少 manifest.json / manifest.sig')
                return result
            raw = zf.read(names['manifest.json'])
            sig = zf.read(names['manifest.sig'])
            if not ed25519_verify(_DEFAULT_PUBLIC_KEY, sig, raw):
                errors.append('manifest 签名无效')
                return result
            data = json.loads(raw.decode('utf-8'))
            if not isinstance(data, dict):
                errors.append('manifest 格式无效')
                return result
            result['version'] = data.get('version', '')
            lo = _kernel_num(data.get('min_kernel'))
            hi = _kernel_num(data.get('max_kernel'))
            cur = _kernel_num(result['kernel'])
            if (lo >= 0 and cur < lo) or (hi >= 0 and cur > hi):
                errors.append('版本闸不匹配')
            items = data.get('modules')
            if not isinstance(items, list):
                items = data.get('hotfixes') or data.get('patches') or []
            if not isinstance(items, list) or not items:
                errors.append('manifest 没有条目')
                return result
            for item in items:
                if not isinstance(item, dict):
                    errors.append('条目格式无效')
                    continue
                file_name = str(item.get('file') or '')
                if not file_name or '/' in file_name or '\\' in file_name or '..' in file_name:
                    errors.append(f'非法文件名: {file_name}')
                    continue
                member = names.get(file_name)
                if member is None:
                    errors.append(f'缺少文件: {file_name}')
                    continue
                payload = zf.read(member)
                actual = sha256_bytes(payload)
                expected = str(item.get('sha256') or '').lower()
                if not expected or actual != expected:
                    errors.append(f'文件哈希不匹配: {file_name}')
                if 'name' in item:
                    if not _is_valid_module_name(str(item.get('name') or '')):
                        errors.append(f'非法模块名: {item.get("name")}')
                else:
                    target = str(item.get('target') or '')
                    module_name = target.split(':', 1)[0] if ':' in target else ''
                    if not _is_valid_module_name(module_name):
                        errors.append(f'非法热补丁目标: {target}')
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        errors.append(f'包损坏: {exc}')
    result['ok'] = not errors
    return result


def cmd_verify(args):
    result = verify_package(args.package, args.kernel)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get('ok') else 1

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='SCL delta update patcher')
    sub = parser.add_subparsers(dest='command', required=True)
    build = sub.add_parser('build-exe', help='build exe binary patch')
    build.add_argument('old')
    build.add_argument('new')
    build.add_argument('-o', '--output', required=True)
    build.add_argument('--from-version', default='')
    build.add_argument('--to-version', default='')
    build.add_argument('--block-size', type=int, default=64)
    build.set_defaults(func=cmd_build_exe)
    compare = sub.add_parser('compare', help='show patch ratio between two builds')
    compare.add_argument('old')
    compare.add_argument('new')
    compare.set_defaults(func=cmd_compare)
    check = sub.add_parser('check', help='verify target matches patch old sha256')
    check.add_argument('patch')
    check.add_argument('--target', required=True)
    check.set_defaults(func=cmd_check)
    apply_cmd = sub.add_parser('apply', help='apply exe patch')
    apply_cmd.add_argument('patch')
    apply_cmd.add_argument('--target', required=True)
    apply_cmd.add_argument('-o', '--output', default='')
    apply_cmd.set_defaults(func=cmd_apply)
    bh = sub.add_parser('build-hotfix', help='build hotfix package')
    bh.add_argument('pos', nargs='*')
    bh.add_argument('--target', default='')
    bh.add_argument('--pyc', default='')
    bh.add_argument('--version', default='h1')
    bh.add_argument('--id', default='')
    bh.add_argument('--seq', type=int, default=0)
    bh.add_argument('--output', '--output-dir', '-o', default='.')
    bh.add_argument('--file', default='')
    bh.add_argument('--fingerprint', default='')
    bh.add_argument('--min-kernel', default='DLL13')
    bh.add_argument('--max-kernel', default='DLL99')
    bh.add_argument('--requires', action='append', default=[])
    bh.set_defaults(func=cmd_build_hotfix)
    bm = sub.add_parser('build-modules', help='build modules package')
    bm.add_argument('pycs', nargs='*')
    bm.add_argument('--module', action='append', default=[])
    bm.add_argument('--pyc', dest='pyc_list', action='append', default=[])
    bm.add_argument('--version', default='m1')
    bm.add_argument('--seq', type=int, default=0)
    bm.add_argument('--output', '--output-dir', '-o', default='.')
    bm.add_argument('--min-kernel', default='DLL13')
    bm.add_argument('--max-kernel', default='DLL99')
    bm.add_argument('--requires', action='append', default=[])
    bm.set_defaults(func=cmd_build_modules)
    vf = sub.add_parser('verify', help='verify package signature/hash/version gate')
    vf.add_argument('package')
    vf.add_argument('--kernel', default='')
    vf.set_defaults(func=cmd_verify)
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except PatchError as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
