"""四种主页来源：空白 / 预设 / 本地 Custom.xaml / 联网更新。

联网逻辑对齐 PCL：
* URL 以 .xaml 结尾时，版本检查地址是 .xaml.ini；
* 否则版本检查地址是 目录/version（保留原 query）；
* 版本相同则直接用缓存；版本检查失败则仍然下载；
* 下载后写内容缓存和版本号。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QThread, Signal, QTimer

from .presets import PclHomePreset, by_key_or_pcl, visible_presets
from .xaml import replace_variables

MAX_XAML_BYTES = 10 * 1024 * 1024
# 与 PCL 的 ModSecret 请求头一致：部分主页源会校验 UA 和 Referer，
# 例如 pcl.wyc-w.top 对普通浏览器 UA 直接返回 403。
PCL_USER_AGENT = 'PCL2/2.99.0.1.50'
PCL_REFERER = 'http://415.open.pcl2.server/'
# 旧版本用 requests.Response.text 缓存过 ISO-8859-1 乱码正文；升级后
# schema 不一致的缓存必须重新下载，不能被版本号相同命中。
CACHE_SCHEMA = 2


class HomeMode(str, Enum):
    BLANK = "blank"
    PRESET = "preset"
    LOCAL = "local"
    ONLINE = "online"


@dataclass
class HomeSettings:
    mode: HomeMode = HomeMode.PRESET
    preset: str = "mcnews"          # key 或 PCL 数字编号
    online_url: str = "https://news.bugjump.net"
    custom_path: str = ""           # 留空则用 launcher/SCL/Custom.xaml
    verify_ssl: bool = True
    allow_unsafe_events: bool = False
    variables: dict[str, str] = field(default_factory=dict)
    setup: dict[str, str] = field(default_factory=dict)


@dataclass
class HomeContent:
    text: str
    source: str
    mode: HomeMode
    preset: PclHomePreset | None = None
    error: str = ""
    from_cache: bool = False
    version: str = ""


def home_dir(launcher_dir: Path) -> Path:
    """主页文件目录：统一放在 SCL 下，不再创建 PCL 文件夹。"""
    return Path(launcher_dir) / "SCL"


def custom_xaml_path(launcher_dir: Path, configured: str = "") -> Path:
    default = home_dir(launcher_dir) / "Custom.xaml"
    if not configured:
        return default
    path = Path(configured).expanduser()
    try:
        # 更新后直接识别新路径；旧版指向 launcher/PCL/Custom.xaml 的配置
        # 不再读取旧文件，统一重定向到 SCL/Custom.xaml。
        if (
            path.name.lower() == "custom.xaml"
            and path.parent.name.lower() == "pcl"
            and path.parent.parent.resolve() == Path(launcher_dir).resolve()
        ):
            return default
    except OSError:
        pass
    return path


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest()


def _decode_bytes(raw: bytes) -> str:
    """PCL 页面绝大多数是 UTF-8；GBK 页面做一次兜底。

    不能使用 requests 的 ``Response.text``：当服务端返回
    ``application/octet-stream`` 或缺少 charset 时，requests 会按
    ISO-8859-1 解码，中文会变成 ``æ•°æ®`` 这类乱码。
    """

    raw = bytes(raw or b"")
    if not raw:
        return ""
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _response_text(response) -> str:
    raw = getattr(response, "content", None)
    if isinstance(raw, (bytes, bytearray)) and raw:
        return _decode_bytes(raw)
    return str(getattr(response, "text", "") or "")


def _read_text_file(path: Path, max_bytes: int = 0) -> str:
    raw = Path(path).read_bytes()
    if max_bytes and len(raw) > max_bytes:
        raise ValueError(f"文件超过 {max_bytes // (1024 * 1024)} MB")
    return _decode_bytes(raw)


def _repair_mojibake(text: str) -> str:
    """修复旧缓存中“UTF-8 被按 Latin-1 解码”的正文。"""

    text = str(text or "")
    if not any(ord(char) > 127 for char in text):
        return text
    raw = None
    for encoding in ('latin-1', 'cp1252'):
        try:
            raw = text.encode(encoding)
            break
        except UnicodeEncodeError:
            continue
    if raw is None:
        return text
    try:
        repaired = raw.decode('utf-8')
    except UnicodeDecodeError:
        return text
    cjk = lambda value: len(re.findall(r'[\u3400-\u9fff]', value))
    return repaired if cjk(repaired) > cjk(text) else text


def _version_url(url: str) -> str:
    """完全按 PCL 的规则推导版本检查地址。"""
    if ".xaml" in url:
        return url.replace(".xaml", ".xaml.ini")
    base, _, query = url.partition("?")
    if not base.endswith("/"):
        base += "/"
    version = base + "version"
    if query:
        version += "?" + query
    return version


def _is_non_xaml(text: str) -> bool:
    """识别网页拦截页，而不是让 HTML 进入 XAML 渲染器。

    Cloudflare 的挑战页有时会在 ``<!DOCTYPE html>`` 前带空白/BOM，
    直接判断 ``text.startswith('<html')`` 会漏掉，最后被 ElementTree
    当成未知标签，页面上出现一屏黑字。
    """

    head = str(text or "").lstrip("\ufeff \t\r\n").lower()
    if not head:
        return True
    if head.startswith(("<!doctype", "<html", "<head", "<body", "<script")):
        return True
    sample = head[:1200]
    return any(token in sample for token in (
        "cf-chl", "challenge-platform", "enable javascript and cookies",
        "just a moment", "verify you are human",
    ))


class _Worker(QThread):
    done = Signal(object)

    def __init__(self, settings: HomeSettings, launcher_dir: Path, cache_dir: Path,
                 parent: QObject | None = None, force: bool = False):
        super().__init__(parent)
        self.settings = settings
        self.launcher_dir = Path(launcher_dir)
        self.cache_dir = Path(cache_dir)
        self.force = bool(force)
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        try:
            result = self._run()
        except Exception as exc:
            result = HomeContent("", "", self.settings.mode, error=str(exc))
        if not self._cancelled:
            self.done.emit(result)

    def _run(self) -> HomeContent:
        s = self.settings
        if s.mode == HomeMode.BLANK:
            return HomeContent("", "blank", HomeMode.BLANK)

        if s.mode == HomeMode.LOCAL:
            path = custom_xaml_path(self.launcher_dir, s.custom_path)
            if not path.is_file():
                return HomeContent("", str(path), HomeMode.LOCAL,
                                   error=f"主页文件不存在：{path}")
            try:
                if path.stat().st_size > MAX_XAML_BYTES:
                    return HomeContent("", str(path), HomeMode.LOCAL,
                                       error="主页文件超过 10 MB，已拒绝加载")
                text = _read_text_file(path, MAX_XAML_BYTES)
            except (OSError, ValueError) as exc:
                return HomeContent("", str(path), HomeMode.LOCAL, error=f"读取失败：{exc}")
            return HomeContent(text, str(path), HomeMode.LOCAL)

        if s.mode == HomeMode.PRESET:
            preset = by_key_or_pcl(s.preset)
            if preset.is_builtin:
                return HomeContent(preset.builtin_xaml, f"preset:{preset.key}",
                                   HomeMode.PRESET, preset=preset)
            urls = [
                replace_variables(
                    raw_url,
                    {**s.variables, "variables": s.variables, "setup": s.setup},
                    url_mode=True,
                )
                for raw_url in (preset.url, *preset.fallback_urls)
                if raw_url
            ]
            return self._online_many(
                urls, HomeMode.PRESET, preset, force=self.force
            )

        if s.mode == HomeMode.ONLINE:
            url = replace_variables(
                s.online_url,
                {**s.variables, "variables": s.variables, "setup": s.setup},
                url_mode=True,
            )
            return self._online(
                url, HomeMode.ONLINE, None, force=self.force
            )

        return HomeContent("", "", s.mode, error=f"未知主页模式：{s.mode}")

    # ------------------------------------------------------------------
    # 网络
    # ------------------------------------------------------------------
    def _online_many(self, urls: list[str], mode: HomeMode,
                     preset: PclHomePreset | None,
                     force: bool = False) -> HomeContent:
        """按顺序尝试主地址与镜像；全部失败时返回最后一个错误。"""

        last: HomeContent | None = None
        cached_fallback: HomeContent | None = None
        errors: list[str] = []
        for url in urls:
            result = self._online(url, mode, preset, force=force)
            if result.text and not result.error:
                return result
            if result.text and result.error:
                # 当前源失败时优先继续尝试后面的镜像；所有源都失败才用
                # 这份缓存回退，避免镜像可用却显示旧页面。
                cached_fallback = result
            last = result
            if result.error:
                errors.append(result.error)
            if self._cancelled:
                break
        if cached_fallback is not None:
            return cached_fallback
        if last is None:
            return HomeContent(
                "", "", mode, preset=preset, error="没有可用的下载地址"
            )
        if len(urls) > 1:
            detail = "；".join(errors[-2:])
            last.error = f"{detail}（已尝试 {len(urls)} 个源）"
        return last

    def _online(self, url: str, mode: HomeMode,
                preset: PclHomePreset | None,
                force: bool = False) -> HomeContent:
        if not url:
            return HomeContent("", url, mode, preset=preset, error="下载地址为空")
        if not url.startswith(("http://", "https://")):
            return HomeContent("", url, mode, preset=preset,
                               error="下载地址必须以 http:// 或 https:// 开头")

        import requests

        session = requests.Session()
        session.headers.update({
            "User-Agent": PCL_USER_AGENT,
            "Referer": PCL_REFERER,
            "Accept": "*/*",
        })
        try:
            return self._online_with_session(
                session, url, mode, preset, force=force
            )
        finally:
            try:
                session.close()
            except Exception:
                pass

    def _online_with_session(self, session, url: str, mode: HomeMode,
                             preset: PclHomePreset | None,
                             force: bool = False) -> HomeContent:
        cache = self._cache_path(url)
        meta_path = self._meta_path(url)
        meta: dict[str, Any] = {}
        try:
            if meta_path.is_file():
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}

        version = ""
        if force:
            # 手动刷新 / 预设页「刷新」直接重新下载正文，不能因为版本号
            # 未变就命中缓存，否则页面内容更新后刷新看起来像没反应。
            if meta.get("url") == url:
                version = str(meta.get("version", "") or "")
        else:
            try:
                r = session.get(_version_url(url), timeout=12, verify=self.settings.verify_ssl)
                if r.ok:
                    version = (r.text or "").strip()
                    if len(version) > 1000:
                        version = ""
            except Exception:
                # PCL 在版本检查失败时仍然下载正文，这是它可用性的关键。
                version = ""

        if (not force and cache.is_file() and version
                and meta.get("url") == url
                and meta.get("version") == version
                and meta.get("cache_schema") == CACHE_SCHEMA):
            try:
                text = _repair_mojibake(
                    _read_text_file(cache, MAX_XAML_BYTES)
                )
                if (text.strip() and not _is_non_xaml(text)
                        and len(text.encode("utf-8", "ignore")) <= MAX_XAML_BYTES):
                    return HomeContent(text, url, mode, preset=preset,
                                       from_cache=True, version=version)
            except OSError:
                pass

        try:
            r = session.get(url, timeout=20, verify=self.settings.verify_ssl)
            r.raise_for_status()
            text = _response_text(r)
        except Exception as exc:
            from core.net import summarize_network_error
            reason = summarize_network_error(exc) or '无法连接到主页服务器'
            if cache.is_file():
                try:
                    cached = _repair_mojibake(
                        _read_text_file(cache, MAX_XAML_BYTES)
                    )
                    if (cached.strip() and not _is_non_xaml(cached)
                            and len(cached.encode("utf-8", "ignore")) <= MAX_XAML_BYTES):
                        return HomeContent(
                            cached, url, mode, preset=preset, from_cache=True,
                            version=str(meta.get("version", "")),
                            error=f"联网失败，已显示缓存：{reason}",
                        )
                except OSError:
                    pass
            return HomeContent("", url, mode, preset=preset, error=f"联网失败：{reason}")

        text = text.lstrip("\ufeff")
        if len(text.encode("utf-8", "ignore")) > MAX_XAML_BYTES:
            return HomeContent("", url, mode, preset=preset,
                               error="服务器返回的主页超过 10 MB，已拒绝加载")
        if _is_non_xaml(text):
            return HomeContent("", url, mode, preset=preset,
                               error="服务器返回了人机验证页/网页，不是 PCL 主页 XAML（可能是 Cloudflare 拦截）")

        try:
            self._cache_path(url).parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(text, encoding="utf-8")
            meta_path.write_text(json.dumps({
                "url": url,
                "version": version,
                "cache_schema": CACHE_SCHEMA,
                "hash": _hash(text),
                "fetched_at": int(time.time()),
            }, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

        return HomeContent(text, url, mode, preset=preset, version=version)

    def _cache_path(self, url: str) -> Path:
        digest = hashlib.sha1(url.encode("utf-8", "ignore")).hexdigest()
        return self.cache_dir / "homepages" / f"{digest}.xaml"

    def _meta_path(self, url: str) -> Path:
        return self._cache_path(url).with_suffix(".json")


class HomeContentService(QObject):
    """异步加载主页内容；同一时间只接受最后一次请求。"""

    content_ready = Signal(object, str)  # HomeContent, request_id
    started = Signal(str)

    def __init__(self, launcher_dir: Path, cache_dir: Path | None = None,
                 parent: QObject | None = None):
        super().__init__(parent)
        self.launcher_dir = Path(launcher_dir)
        self.cache_dir = (
            Path(cache_dir) if cache_dir is not None
            else self.launcher_dir / "SCL" / "cache" / "pcl_home"
        )
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._generation = 0
        self._worker: _Worker | None = None

    def load(self, settings: HomeSettings, request_id: str = "",
             force: bool = False) -> None:
        self._generation += 1
        gen = self._generation
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
        self.started.emit(request_id)
        worker = _Worker(
            settings, self.launcher_dir, self.cache_dir, self,
            force=force,
        )
        self._worker = worker

        def on_done(result: HomeContent) -> None:
            if gen != self._generation:
                return
            self.content_ready.emit(result, request_id)

        def on_finished() -> None:
            if self._worker is worker:
                self._worker = None
            worker.deleteLater()

        worker.done.connect(on_done)
        worker.finished.connect(on_finished)
        worker.start()

    def shutdown(self) -> None:
        self._generation += 1
        worker = self._worker
        self._worker = None
        if worker:
            worker.cancel()
            if worker.isRunning():
                worker.wait(3000)
            if worker.isRunning():
                worker.terminate()
                worker.wait(500)

    def clear_cache(self) -> None:
        for p in (self.cache_dir / "homepages").glob("*"):
            try:
                p.unlink()
            except OSError:
                pass


def presets_for_ui() -> list[PclHomePreset]:
    return visible_presets()
