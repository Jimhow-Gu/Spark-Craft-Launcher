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
import os
import struct
import sys
import time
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
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except PatchError as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
