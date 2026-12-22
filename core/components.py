"""组件清单、严格校验和缺失检测。

组件目录结构：
    SCL/components/<id>/<version>/
        PySide6/...              # 组件文件
        .component.json          # 清单副本，用于离线核对

一个组件必须提供 archive（zip）的 size + sha256，以及解压后每个文件的
size + sha256。安装时先校验压缩包，再逐个文件做完整哈希；启动时可以先做
size 快速检查，再按需做 full 哈希。
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable, Iterable

from core.download_routes import asset_candidates
from core.net import DownloadCancelled, DownloadError, HttpClient
from core.paths import scl_dir
from core.source_race import SourceRanker

_SHA256_RE = re.compile(r'^[0-9a-f]{64}$')
_IGNORED_NAMES = {'.component.json', '.verified', '.DS_Store', 'Thumbs.db'}


class ComponentError(DownloadError):
    """组件清单、下载或校验失败。"""


@dataclass(frozen=True)
class ComponentFile:
    path: str
    size: int
    sha256: str

    @classmethod
    def from_dict(cls, data: dict) -> 'ComponentFile':
        if not isinstance(data, dict):
            raise ComponentError('组件文件项必须是对象')
        path = str(data.get('path') or '').replace('\\', '/').strip()
        if not path:
            raise ComponentError('组件文件缺少 path')
        _validate_relative(path)
        try:
            size = int(data.get('size'))
        except Exception as exc:
            raise ComponentError(f'{path}: size 无效') from exc
        if size < 0:
            raise ComponentError(f'{path}: size 不能为负数')
        sha = str(data.get('sha256') or '').lower().strip()
        if not _SHA256_RE.match(sha):
            raise ComponentError(f'{path}: sha256 格式错误')
        return cls(path=path, size=size, sha256=sha)


@dataclass(frozen=True)
class ComponentArchive:
    name: str
    size: int
    sha256: str
    urls: tuple[str, ...]
    asset_url: str = ''
    asset_api_url: str = ''

    @classmethod
    def from_dict(cls, data: dict) -> 'ComponentArchive':
        if not isinstance(data, dict):
            raise ComponentError('archive 必须是对象')
        name = str(data.get('name') or '').strip()
        if not name or '/' in name or '\\' in name or ':' in name or name in ('.', '..'):
            raise ComponentError('archive.name 必须是纯文件名')
        try:
            size = int(data.get('size'))
        except Exception as exc:
            raise ComponentError('archive.size 无效') from exc
        sha = str(data.get('sha256') or '').lower().strip()
        if size < 0 or not _SHA256_RE.match(sha):
            raise ComponentError('archive 的 size/sha256 无效')
        raw_urls = data.get('urls') or []
        if isinstance(raw_urls, str) or not isinstance(raw_urls, (list, tuple)):
            raise ComponentError('archive.urls 必须是数组')
        urls = tuple(str(u).strip() for u in raw_urls if str(u).strip())
        asset_url = str(data.get('asset_url') or '').strip()
        asset_api_url = str(data.get('asset_api_url') or '').strip()
        for url in (*urls, asset_url, asset_api_url):
            _validate_download_url(url)
        if not (urls or asset_url or asset_api_url):
            raise ComponentError('archive 至少需要一个下载地址')
        return cls(
            name=name,
            size=size,
            sha256=sha,
            urls=urls,
            asset_url=asset_url,
            asset_api_url=asset_api_url,
        )


@dataclass(frozen=True)
class ComponentManifest:
    schema: int
    id: str
    version: str
    app_build: str
    qt_version: str
    arch: str
    total_size: int
    files: tuple[ComponentFile, ...]
    archive: ComponentArchive
    signature: str = ''

    @classmethod
    def from_dict(cls, data: dict) -> 'ComponentManifest':
        if not isinstance(data, dict):
            raise ComponentError('组件清单必须是 JSON 对象')
        try:
            schema = int(data.get('schema', 1))
        except Exception as exc:
            raise ComponentError('schema 无效') from exc
        if schema != 1:
            raise ComponentError(f'不支持的 schema: {schema}')
        ident = str(data.get('id') or '').strip()
        version = str(data.get('version') or '').strip()
        if not re.match(r'^[a-z0-9][a-z0-9._-]{1,63}$', ident):
            raise ComponentError('组件 id 无效')
        if not re.match(r'^[0-9A-Za-z][0-9A-Za-z._-]{0,63}$', version):
            raise ComponentError('组件 version 无效')
        files = data.get('files')
        if not isinstance(files, list) or not files:
            raise ComponentError('files 不能为空')
        parsed_files: list[ComponentFile] = []
        seen = set()
        for item in files:
            file_info = ComponentFile.from_dict(item)
            if file_info.path in seen:
                raise ComponentError(f'重复文件: {file_info.path}')
            seen.add(file_info.path)
            parsed_files.append(file_info)
        if 'total_size' not in data:
            raise ComponentError('缺少 total_size')
        try:
            total_size = int(data.get('total_size'))
        except Exception as exc:
            raise ComponentError('total_size 无效') from exc
        if total_size != sum(f.size for f in parsed_files):
            raise ComponentError('total_size 与 files 大小之和不一致')
        archive = ComponentArchive.from_dict(data.get('archive') or {})
        return cls(
            schema=schema,
            id=ident,
            version=version,
            app_build=str(data.get('app_build') or ''),
            qt_version=str(data.get('qt_version') or ''),
            arch=str(data.get('arch') or ''),
            total_size=total_size,
            files=tuple(parsed_files),
            archive=archive,
            signature=str(data.get('signature') or ''),
        )

    @classmethod
    def from_file(cls, path: str | Path) -> 'ComponentManifest':
        try:
            data = json.loads(Path(path).read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise ComponentError(f'读取组件清单失败: {path}') from exc
        return cls.from_dict(data)

    def to_dict(self) -> dict:
        return {
            'schema': self.schema,
            'id': self.id,
            'version': self.version,
            'app_build': self.app_build,
            'qt_version': self.qt_version,
            'arch': self.arch,
            'total_size': self.total_size,
            'files': [
                {'path': f.path, 'size': f.size, 'sha256': f.sha256}
                for f in self.files
            ],
            'archive': {
                'name': self.archive.name,
                'size': self.archive.size,
                'sha256': self.archive.sha256,
                'urls': list(self.archive.urls),
                'asset_url': self.archive.asset_url,
                'asset_api_url': self.archive.asset_api_url,
            },
            'signature': self.signature,
        }

    def compatibility_errors(
        self,
        *,
        app_build: str,
        qt_version: str,
        arch: str,
    ) -> list[str]:
        """返回与当前程序 ABI 不匹配的字段；空列表表示兼容。"""

        errors: list[str] = []
        for label, actual, expected in (
            ('app_build', self.app_build, app_build),
            ('qt_version', self.qt_version, qt_version),
            ('arch', self.arch, arch),
        ):
            actual = str(actual or '').strip()
            expected = str(expected or '').strip()
            if not actual:
                errors.append(f'清单缺少 {label}')
            elif actual.lower() != expected.lower():
                errors.append(f'{label} 不匹配（清单 {actual}，当前 {expected}）')
        return errors


@dataclass
class ComponentStatus:
    root: Path
    missing: list[str] = field(default_factory=list)
    size_mismatch: list[str] = field(default_factory=list)
    hash_mismatch: list[str] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)
    checked_full: bool = False

    @property
    def complete(self) -> bool:
        return not (self.missing or self.size_mismatch or self.hash_mismatch or self.extra)

    @property
    def problem_count(self) -> int:
        return len(self.missing) + len(self.size_mismatch) + len(self.hash_mismatch) + len(self.extra)

    def summary(self) -> str:
        if self.complete:
            return '组件完整'
        parts = []
        if self.missing:
            parts.append(f'缺失 {len(self.missing)}')
        if self.size_mismatch:
            parts.append(f'大小不符 {len(self.size_mismatch)}')
        if self.hash_mismatch:
            parts.append(f'哈希不符 {len(self.hash_mismatch)}')
        if self.extra:
            parts.append(f'多余 {len(self.extra)}')
        return '，'.join(parts)


def _validate_download_url(url: str) -> None:
    if not url:
        return
    if not url.startswith(('https://', 'http://')):
        raise ComponentError(f'下载地址必须是 HTTP(S): {url}')


def _validate_relative(path: str) -> None:
    path = path.replace('\\', '/')
    if path.startswith('/') or re.match(r'^[A-Za-z]:', path):
        raise ComponentError(f'禁止绝对路径: {path}')
    parts = PurePosixPath(path).parts
    if not parts or any(part in ('', '.', '..') for part in parts):
        raise ComponentError(f'禁止越界路径: {path}')
    # Windows 下冒号可写入 NTFS 备用数据流，任何位置都不允许。
    if '\\' in path or '\x00' in path or ':' in path:
        raise ComponentError(f'非法路径: {path}')


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _expected_file_set(manifest: ComponentManifest) -> dict[str, ComponentFile]:
    return {f.path: f for f in manifest.files}


def _runtime_arch() -> str:
    # 必须按当前 Python 进程位数判断，而不是只信 CPU 架构：64 位系统上
    # 跑 32 位 Python 时，组件 DLL 仍必须是 x86。
    machine = platform.machine().lower()
    bits = platform.architecture()[0]
    if bits == '32bit':
        return 'x86'
    if machine in ('arm64', 'aarch64'):
        return 'arm64'
    if bits == '64bit':
        return 'x64'
    return machine or 'unknown'


def runtime_component_target() -> dict[str, str]:
    """当前程序期望的组件 ABI；供清单生成/UI 校验使用。"""

    from core.release_info import EXECUTABLE_BUILD
    from PySide6.QtCore import qVersion

    return {
        'app_build': str(EXECUTABLE_BUILD),
        'qt_version': str(qVersion()),
        'arch': _runtime_arch(),
    }


def verify_component(
    root: str | Path,
    manifest: ComponentManifest,
    *,
    full: bool = True,
    strict_extra: bool = True,
) -> ComponentStatus:
    """核对组件目录；missing/size/hash/extra 分开报告。"""

    root = Path(root)
    status = ComponentStatus(root=root)
    status.checked_full = bool(full)
    if not root.is_dir():
        status.missing = [f.path for f in manifest.files]
        return status

    expected = _expected_file_set(manifest)
    for relative, file_info in expected.items():
        target = root / Path(relative)
        try:
            if not target.is_file():
                status.missing.append(relative)
                continue
            size = target.stat().st_size
            if size != file_info.size:
                status.size_mismatch.append(relative)
                continue
            if full and _sha256_file(target) != file_info.sha256:
                status.hash_mismatch.append(relative)
        except OSError:
            status.missing.append(relative)

    if strict_extra:
        try:
            for path in root.rglob('*'):
                if not path.is_file():
                    continue
                rel = path.relative_to(root).as_posix()
                if rel in expected or path.name in _IGNORED_NAMES:
                    continue
                status.extra.append(rel)
        except OSError:
            pass
    return status


def _safe_extract_zip(
    archive: Path,
    destination: Path,
    manifest: ComponentManifest,
) -> None:
    """防 Zip Slip / 符号链接 / 压缩炸弹的严格解压。"""

    destination.mkdir(parents=True, exist_ok=True)
    try:
        zf = zipfile.ZipFile(archive)
    except (OSError, zipfile.BadZipFile) as exc:
        raise ComponentError(f'组件压缩包损坏: {archive}') from exc

    expected = _expected_file_set(manifest)
    total = 0
    count = 0
    try:
        for info in zf.infolist():
            if info.is_dir():
                continue
            count += 1
            if count > len(manifest.files) + 32:
                raise ComponentError('压缩包文件数量异常')
            relative = info.filename.replace('\\', '/')
            _validate_relative(relative)
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise ComponentError(f'压缩包包含符号链接: {relative}')
            expected_file = expected.get(relative)
            target = destination / Path(relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            written = 0
            with zf.open(info) as src, open(target, 'wb') as dst:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    total += len(chunk)
                    # 不信任 zip 中央目录里的 file_size：按实际解压字节
                    # 限制，避免声明很小、实际膨胀的压缩炸弹。
                    if expected_file is not None and written > expected_file.size:
                        raise ComponentError(
                            f'解压大小超过清单: {relative}'
                        )
                    if total > manifest.total_size + 1024 * 1024:
                        raise ComponentError('压缩包解压后体积超过清单 total_size')
                    dst.write(chunk)
    finally:
        zf.close()


def _replace_with_retry(
    source: Path,
    target: Path,
    *,
    attempts: int = 4,
) -> None:
    """Windows 杀毒扫描/DLL 占用会让 os.replace 短暂失败，重试几次。"""

    last_error: OSError | None = None
    for index in range(max(1, int(attempts))):
        try:
            os.replace(source, target)
            return
        except OSError as exc:
            last_error = exc
            if index + 1 < attempts:
                time.sleep(0.25 * (index + 1))
    raise ComponentError(
        f'无法替换组件目录，可能仍有文件被占用: {target}'
    ) from last_error


class ComponentManager:
    """组件目录的安装、校验、缺失检测。"""

    def __init__(
        self,
        base_dir: str | Path | None = None,
        *,
        ranker: SourceRanker | None = None,
    ):
        self.base_dir = Path(base_dir) if base_dir else (scl_dir() / 'components')
        self.ranker = ranker or SourceRanker()

    def root_for(self, manifest: ComponentManifest) -> Path:
        return self.base_dir / manifest.id / manifest.version

    def check(
        self,
        manifest: ComponentManifest,
        *,
        full: bool = False,
        strict_extra: bool = True,
    ) -> ComponentStatus:
        return verify_component(
            self.root_for(manifest),
            manifest,
            full=full,
            strict_extra=strict_extra,
        )

    def install(
        self,
        manifest: ComponentManifest,
        *,
        progress: Callable[[int, int], None] | None = None,
        cancel: Callable[[], bool] | None = None,
        force: bool = False,
        check_compat: bool = True,
        expected_build: str | None = None,
        expected_qt: str | None = None,
        expected_arch: str | None = None,
    ) -> ComponentStatus:
        """下载、校验、原子安装；返回安装后的完整校验结果。"""

        if check_compat:
            target = runtime_component_target()
            if expected_build is not None:
                target['app_build'] = str(expected_build)
            if expected_qt is not None:
                target['qt_version'] = str(expected_qt)
            if expected_arch is not None:
                target['arch'] = str(expected_arch)
            errors = manifest.compatibility_errors(**target)
            if errors:
                raise ComponentError(
                    '组件与当前程序不兼容：' + '；'.join(errors)
                )

        root = self.root_for(manifest)
        before = self.check(manifest, full=True)
        if before.complete and not force:
            return before

        self.base_dir.mkdir(parents=True, exist_ok=True)
        temp_root = self.base_dir / f'.{manifest.id}-{manifest.version}-{uuid.uuid4().hex}.tmp'
        archive_path = temp_root / manifest.archive.name
        extract_root = temp_root / 'extracted'
        backup = root.with_name(root.name + '.bak')
        http = HttpClient(timeout=20, retries=1)
        try:
            temp_root.mkdir(parents=True, exist_ok=False)
            candidates = asset_candidates(
                manifest.archive.asset_url,
                manifest.archive.asset_api_url,
                manifest.archive.urls,
            )
            ranked = self.ranker.rank_candidates(candidates, force=True)
            last_error: Exception | None = None
            for url, headers in ranked:
                if cancel and cancel():
                    raise DownloadCancelled()
                try:
                    http.download(
                        url,
                        archive_path,
                        sha256=manifest.archive.sha256,
                        size=manifest.archive.size,
                        progress=progress,
                        cancel=cancel,
                        headers=headers,
                    )
                    last_error = None
                    break
                except DownloadCancelled:
                    raise
                except Exception as exc:
                    last_error = exc
                    continue
            if last_error is not None:
                raise ComponentError(f'组件下载失败: {last_error}')

            _safe_extract_zip(archive_path, extract_root, manifest)
            status = verify_component(
                extract_root, manifest, full=True, strict_extra=True
            )
            if not status.complete:
                raise ComponentError(f'组件校验失败: {status.summary()}')

            # 写清单副本，便于离线识别目录内容。
            (extract_root / '.component.json').write_text(
                json.dumps(manifest.to_dict(), ensure_ascii=False, indent=2),
                encoding='utf-8',
            )

            root.parent.mkdir(parents=True, exist_ok=True)
            if backup.exists():
                shutil.rmtree(backup, ignore_errors=True)
            if backup.exists():
                # 旧组件插件已在本进程加载时 .bak 可能无法删除，使用唯一
                # 备份目录，保证“重新下载”可以再次完成替换。
                backup = root.with_name(
                    root.name + '.bak-' + uuid.uuid4().hex[:8]
                )
            if root.exists():
                _replace_with_retry(root, backup)
            try:
                _replace_with_retry(extract_root, root)
            except Exception:
                if backup.exists() and not root.exists():
                    try:
                        _replace_with_retry(backup, root)
                    except Exception:
                        # 旧组件仍在 .bak 中，不能静默删除。
                        raise ComponentError(
                            f'组件替换失败，旧版本保留在: {backup}'
                        )
                raise
            shutil.rmtree(backup, ignore_errors=True)
            return self.check(manifest, full=True)
        finally:
            try:
                http.close()
            except Exception:
                pass
            shutil.rmtree(temp_root, ignore_errors=True)


__all__ = [
    'ComponentArchive',
    'ComponentError',
    'ComponentFile',
    'ComponentManifest',
    'ComponentManager',
    'ComponentStatus',
    'runtime_component_target',
    'verify_component',
]
