#!/usr/bin/env python3
"""Build the optional FFmpeg media-pack zip and its component manifest.

The pack layout matches what main.py expects:

    plugins/multimedia/ffmpegmediaplugin.dll
    bin/avcodec-*.dll
    bin/avformat-*.dll
    bin/avutil-*.dll / swscale-*.dll / swresample-*.dll (when present)

Examples:
    python tools/make_media_pack.py --source <PySide6 dir> --archive media-ffmpeg.zip \\
        --manifest media-ffmpeg.json --version 6.8.3-scl.1 --app-build 55 \\
        --qt-version 6.8.3 --arch x64 --url https://example.invalid/media-ffmpeg.zip
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

REQUIRED_PREFIXES = ('avcodec-', 'avformat-')
OPTIONAL_PREFIXES = ('avutil-', 'swscale-', 'swresample-')
ALL_PREFIXES = REQUIRED_PREFIXES + OPTIONAL_PREFIXES
PLUGIN_NAME = 'ffmpegmediaplugin.dll'


class MediaPackBuildError(Exception):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _find_plugin(source: Path) -> tuple[Path, str]:
    candidates = (
        (source / 'plugins' / 'multimedia' / PLUGIN_NAME,
         'plugins/multimedia/' + PLUGIN_NAME),
        (source / 'PySide6' / 'plugins' / 'multimedia' / PLUGIN_NAME,
         'plugins/multimedia/' + PLUGIN_NAME),
        (source / PLUGIN_NAME, 'plugins/multimedia/' + PLUGIN_NAME),
    )
    for path, relative in candidates:
        if path.is_file():
            return path, relative
    raise MediaPackBuildError(f'未找到 FFmpeg 插件: {source}')


def _codec_candidates(source: Path) -> list[Path]:
    dirs = [source / 'bin', source / 'PySide6' / 'bin', source, source / 'PySide6']
    result = []
    seen = set()
    for directory in dirs:
        if not directory.is_dir():
            continue
        for path in sorted(directory.iterdir()):
            if not path.is_file():
                continue
            name = path.name.lower()
            if name.startswith(ALL_PREFIXES) and name.endswith('.dll'):
                key = name
                if key not in seen:
                    seen.add(key)
                    result.append(path)
    return result


def collect_files(source: str | Path) -> list[tuple[str, Path]]:
    """Return ``[(archive_path, source_path), ...]`` for the media pack."""

    root = Path(source)
    if not root.is_dir():
        raise MediaPackBuildError(f'源目录不存在: {root}')
    plugin, plugin_rel = _find_plugin(root)
    codecs = _codec_candidates(root)
    names = [path.name.lower() for path in codecs]
    missing = [prefix for prefix in REQUIRED_PREFIXES if not any(n.startswith(prefix) for n in names)]
    if missing:
        raise MediaPackBuildError('缺少必需的 FFmpeg 运行库: ' + ', '.join(missing))
    files = [(plugin_rel, plugin)]
    for path in sorted(codecs, key=lambda p: p.name.lower()):
        files.append(('bin/' + path.name, path))
    return files


def build_archive(
    source: str | Path,
    archive: str | Path,
    *,
    id: str = 'media-ffmpeg',
    version: str = '1.0.0',
    app_build: str = '0',
    qt_version: str = '',
    arch: str = 'x64',
    urls: list[str] | None = None,
    asset_url: str = '',
    asset_api_url: str = '',
    manifest_path: str | Path | None = None,
) -> dict:
    archive_path = Path(archive)
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    entries = collect_files(source)
    file_items = []
    for relative, path in entries:
        file_items.append({
            'path': relative,
            'size': path.stat().st_size,
            'sha256': sha256_file(path),
        })
    with zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for relative, path in entries:
            zf.write(path, relative)
    manifest = {
        'schema': 1,
        'id': str(id),
        'version': str(version),
        'app_build': str(app_build),
        'qt_version': str(qt_version),
        'arch': str(arch),
        'total_size': sum(item['size'] for item in file_items),
        'files': file_items,
        'archive': {
            'name': archive_path.name,
            'size': archive_path.stat().st_size,
            'sha256': sha256_file(archive_path),
            'urls': list(urls or []),
            'asset_url': str(asset_url or ''),
            'asset_api_url': str(asset_api_url or ''),
        },
    }
    if manifest_path is not None:
        out = Path(manifest_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return manifest


def build_media_pack(source: str | Path, archive: str | Path, manifest_path: str | Path, **kwargs) -> dict:
    return build_archive(source, archive, manifest_path=manifest_path, **kwargs)


def build_manifest(source: str | Path, archive: str | Path, manifest_path: str | Path, **kwargs) -> dict:
    return build_archive(source, archive, manifest_path=manifest_path, **kwargs)


collect_media_files = collect_files


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='生成可选 FFmpeg 解码组件包及清单')
    parser.add_argument('--source', '--pyside-dir', '--root', dest='source', required=True,
                        help='PySide6 目录（包含 plugins 和 av*.dll）')
    parser.add_argument('--archive', dest='archive', default='',
                        help='输出 zip 路径')
    parser.add_argument('--manifest', dest='manifest', default='',
                        help='输出清单 JSON；默认与 zip 同名 .json')
    parser.add_argument('--output', dest='output', default='',
                        help='输出路径；.json 视为清单，.zip 视为压缩包')
    parser.add_argument('--id', default='media-ffmpeg')
    parser.add_argument('--version', default='1.0.0')
    parser.add_argument('--app-build', default='0')
    parser.add_argument('--qt-version', default='')
    parser.add_argument('--arch', default='x64')
    parser.add_argument('--url', action='append', default=[])
    parser.add_argument('--asset-url', default='')
    parser.add_argument('--asset-api-url', default='')
    args = parser.parse_args(argv)
    output = str(args.output or '').strip()
    archive_arg = str(args.archive or '').strip()
    if archive_arg:
        archive_path = Path(archive_arg)
    elif output.lower().endswith('.zip'):
        archive_path = Path(output)
    else:
        archive_path = Path(args.source).resolve().parent / 'media-ffmpeg.zip'
    if args.manifest:
        manifest_path = Path(args.manifest)
    elif output.lower().endswith('.json'):
        manifest_path = Path(output)
    else:
        manifest_path = archive_path.with_suffix('.json')
    manifest = build_media_pack(
        args.source,
        archive_path,
        manifest_path,
        id=args.id,
        version=args.version,
        app_build=args.app_build,
        qt_version=args.qt_version,
        arch=args.arch,
        urls=args.url,
        asset_url=args.asset_url,
        asset_api_url=args.asset_api_url,
    )
    print(f'写入 {archive_path}: {len(manifest["files"])} 个文件，{manifest["archive"]["size"]} 字节')
    print(f'写入 {manifest_path}')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except MediaPackBuildError as exc:
        print(f'MEDIA PACK BUILD FAILED: {exc}', file=sys.stderr)
        raise SystemExit(2)
