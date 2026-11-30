#!/usr/bin/env python3
"""从组件目录和 zip 生成严格清单。

用法：
    python tools/make_manifest.py \
        --root components/media-ffmpeg/6.8.3 \
        --archive dist/media-ffmpeg-6.8.3-x64.zip \
        --id media-ffmpeg --version 6.8.3-scl.1 \
        --app-build 54 --qt-version 6.8.3 --arch x64 \
        --asset-url https://github.com/.../releases/download/v1/media-ffmpeg.zip \
        --asset-api-url https://api.github.com/repos/.../releases/assets/123 \
        --output components/media-ffmpeg.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

IGNORED = {'.component.json', '.verified', '.DS_Store', 'Thumbs.db'}


def sha256_file(path: Path, chunk: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as fh:
        for block in iter(lambda: fh.read(chunk), b''):
            digest.update(block)
    return digest.hexdigest()


def build_manifest(args) -> dict:
    root = Path(args.root).resolve()
    archive = Path(args.archive).resolve()
    if not root.is_dir():
        raise SystemExit(f'组件目录不存在：{root}')
    if not archive.is_file():
        raise SystemExit(f'压缩包不存在：{archive}')

    files = []
    for path in sorted(root.rglob('*')):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if rel in IGNORED:
            continue
        files.append({
            'path': rel,
            'size': path.stat().st_size,
            'sha256': sha256_file(path),
        })

    if not files:
        raise SystemExit('组件目录为空')

    archive_bytes = archive.read_bytes()
    manifest = {
        'schema': 1,
        'id': args.id,
        'version': args.version,
        'app_build': args.app_build,
        'qt_version': args.qt_version,
        'arch': args.arch,
        'total_size': sum(item['size'] for item in files),
        'files': files,
        'archive': {
            'name': archive.name,
            'size': len(archive_bytes),
            'sha256': hashlib.sha256(archive_bytes).hexdigest(),
            'urls': list(args.url),
            'asset_url': args.asset_url,
            'asset_api_url': args.asset_api_url,
        },
    }
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description='生成 SCL 组件清单')
    parser.add_argument('--root', required=True, help='解压后的组件根目录')
    parser.add_argument('--archive', required=True, help='用于发布的 zip')
    parser.add_argument('--id', required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--app-build', required=True)
    parser.add_argument('--qt-version', required=True)
    parser.add_argument('--arch', default='x64')
    parser.add_argument('--url', action='append', default=[], help='可重复的自定义下载地址')
    parser.add_argument('--asset-url', default='', help='GitHub release 的 releases/download 页面地址')
    parser.add_argument('--asset-api-url', default='', help='GitHub API 的 asset 接口地址')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()

    if not (args.url or args.asset_url or args.asset_api_url):
        raise SystemExit('至少提供一个 --url / --asset-url / --asset-api-url')

    manifest = build_manifest(args)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'写入 {output}：{len(manifest["files"])} 个文件，{manifest["total_size"]} 字节')


if __name__ == '__main__':
    main()
