#!/usr/bin/env python3
'''零第三方依赖的补丁应用 CLI（SCLPEXE1）。

用法：
  python scp_apply_pure.py exe patch.exepatch --target old.exe [-o out.exe]
  python scp_apply_pure.py check patch.exepatch --target old.exe
'''

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from core.patch import (
    PatchError, _parse_header, _sha256_file, apply_exe,
)


def cmd_exe(args) -> int:
    target = Path(args.target)
    if not target.is_file():
        print(f'error: target not found: {target}', file=sys.stderr)
        return 1
    out = Path(args.output) if args.output else None
    try:
        result = apply_exe(Path(args.patch), target, out=out)
    except PatchError as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_check(args) -> int:
    patch_path = Path(args.patch)
    target = Path(args.target)
    if not target.is_file():
        print(f'error: target not found: {target}', file=sys.stderr)
        return 1
    data = patch_path.read_bytes()
    try:
        old_size, new_size, old_sha, new_sha = _parse_header(data)
    except PatchError as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1
    actual_size = target.stat().st_size
    actual_sha = _sha256_file(target)
    expected_sha = old_sha.hex()
    ok = actual_size == old_size and actual_sha == expected_sha
    print(json.dumps({
        'ok': ok,
        'target': str(target),
        'old_size': old_size,
        'actual_size': actual_size,
        'expected_old_sha256': expected_sha,
        'actual_sha256': actual_sha,
        'new_size': new_size,
        'new_sha256': new_sha.hex(),
    }, ensure_ascii=False, indent=2))
    return 0 if ok else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='SCL pure patch applier')
    sub = parser.add_subparsers(dest='command', required=True)
    exe = sub.add_parser('exe', help='apply an exe patch')
    exe.add_argument('patch')
    exe.add_argument('--target', required=True)
    exe.add_argument('-o', '--output', default='')
    exe.set_defaults(func=cmd_exe)
    check = sub.add_parser('check', help='check target matches patch version')
    check.add_argument('patch')
    check.add_argument('--target', required=True)
    check.set_defaults(func=cmd_check)
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
