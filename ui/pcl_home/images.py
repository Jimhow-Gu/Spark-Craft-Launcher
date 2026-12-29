"""主页图片加载：本地/网络/内置方块图。"""
from __future__ import annotations

import hashlib
import os
from collections import deque
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QObject, Qt, QUrl
from PySide6.QtGui import QColor, QImageReader, QPainter, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest


MAX_IMAGE_BYTES = 12 * 1024 * 1024
# 超高分主页图片按展示上限等比缩小解码，避免 4K 原图在主线程解码/缩放
# 造成明显卡顿，同时保证 1080p/2K 窗口下卡片仍然清晰。
MAX_DECODE_DIMENSION = 1920
PCL_USER_AGENT = 'PCL2/2.99.0.1.50'
# 图片 CDN 对并发连接很敏感：PCL 页面经常把同一 URL 重复用于列表图标，
# 一次性放 10+ 个请求会全部超时/被拒。限制并发并合并重复 URL。
MAX_CONCURRENT_IMAGE_DOWNLOADS = 4
IMAGE_TRANSFER_TIMEOUT_MS = 15000


def _color_block(text: str, size: int = 64) -> QPixmap:
    """没有内置素材时的占位方块，避免页面出现空白洞。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    color = QColor("#7a9e55")
    p.setBrush(color)
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(1, 1, size - 2, size - 2, 6, 6)
    p.setPen(QColor("#2f4520"))
    p.drawLine(size * 0.18, size * 0.35, size * 0.82, size * 0.35)
    p.drawLine(size * 0.35, size * 0.18, size * 0.35, size * 0.82)
    p.end()
    return pm


class ImageLoader(QObject):
    """共享的异步图片加载器，按 URL 缓存。"""

    def __init__(self, cache_dir: Path, parent: QObject | None = None):
        super().__init__(parent)
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.nam = QNetworkAccessManager(self)
        self._queue: deque[tuple[str, str, Path | None]] = deque()
        self._pending: dict[str, list[Callable[[QPixmap], None]]] = {}
        self._active = 0

    def load(self, source: str, callback: Callable[[QPixmap], None],
             fallback: str = "", base_dir: Path | None = None) -> None:
        source = (source or "").strip()
        if not source:
            callback(QPixmap())
            return

        if source.startswith("pack://application:,,,/images/Blocks/"):
            name = source.rsplit("/", 1)[-1]
            local = self._asset(name)
            if local:
                pm = QPixmap(str(local))
                if not pm.isNull():
                    callback(pm)
                    return
            callback(_color_block(name))
            return

        if source.startswith("http://") or source.startswith("https://"):
            cached = self._cache_path(source)
            if cached.is_file():
                pm = QPixmap(str(cached))
                if not pm.isNull():
                    callback(pm)
                    return
            waiting = self._pending.get(source)
            if waiting is not None:
                # 同一页面可能把同一个图标 URL 用在多个列表项上，只发一次
                # 请求，完成后统一回调，避免重复连接把 CDN 打满。
                waiting.append(callback)
                return
            self._pending[source] = [callback]
            self._queue.append((source, fallback, base_dir))
            self._pump()
            return

        path = self._local_path(source, base_dir)
        pm = QPixmap(str(path)) if path else QPixmap()
        if pm.isNull() and fallback:
            fb = self._local_path(fallback, base_dir)
            pm = QPixmap(str(fb)) if fb else QPixmap()
        callback(pm)

    def _asset(self, name: str) -> Path | None:
        here = Path(__file__).resolve().parent
        folders = []
        try:
            from core.resources import asset_root
            ext = asset_root() / 'pcl_home'
            folders.extend((ext / 'blocks', ext, ext / 'Icons', ext / 'Heads'))
        except Exception:
            pass
        folders.extend((here / "assets" / "blocks", here / "assets"))
        for folder in folders:
            p = folder / name
            if p.is_file():
                return p
            # PCL 页面里 Cobblestone.png / CobbleStone.png 等大小写并不
            # 完全统一；Windows 大小写不敏感，但打包/测试环境不应依赖它。
            try:
                lowered = name.lower()
                for candidate in folder.iterdir():
                    if candidate.is_file() and candidate.name.lower() == lowered:
                        return candidate
            except OSError:
                continue
        return None

    def _cache_path(self, url: str) -> Path:
        digest = hashlib.sha1(url.encode("utf-8", "ignore")).hexdigest()
        return self.cache_dir / f"{digest}.img"

    def _local_path(self, source: str, base_dir: Path | None) -> Path | None:
        if source.startswith("file://"):
            source = QUrl(source).toLocalFile()
        if not source:
            return None
        roots = [self.cache_dir]
        if base_dir:
            roots.append(Path(base_dir) / "SCL")
        try:
            roots = [root.resolve() for root in roots]
        except OSError:
            return None

        def allowed(path: Path) -> bool:
            try:
                target = path.resolve()
            except OSError:
                return False
            return any(
                target == root or root in target.parents
                for root in roots
                if root is not None
            )

        p = Path(source)
        if p.is_absolute():
            if p.is_file() and allowed(p):
                return p
            return None
        if base_dir:
            for root in (Path(base_dir) / "SCL", self.cache_dir):
                candidate = (root / source.replace("\\", "/")).resolve()
                if candidate.is_file() and allowed(candidate):
                    return candidate
        return None

    def _pump(self) -> None:
        while self._active < MAX_CONCURRENT_IMAGE_DOWNLOADS and self._queue:
            url, fallback, base_dir = self._queue.popleft()
            if not self._pending.get(url):
                continue
            self._active += 1
            self._download(url, fallback, base_dir)

    @staticmethod
    def _deliver(
        callbacks: list[Callable[[QPixmap], None]], pixmap: QPixmap
    ) -> None:
        for callback in callbacks:
            try:
                callback(pixmap)
            except RuntimeError:
                # 页面已切换，控件被销毁；其余等待者仍应收到结果。
                pass

    @staticmethod
    def _decode_pixmap(data: bytes) -> QPixmap:
        """解码主页图片；超大图片直接按上限缩放解码，降低主线程峰值耗时。"""

        if not data:
            return QPixmap()
        buffer = QBuffer()
        try:
            buffer.setData(QByteArray(data))
            if not buffer.open(QIODevice.ReadOnly):
                return QPixmap()
            reader = QImageReader(buffer)
            reader.setAutoTransform(True)
            size = reader.size()
            if (
                size.isValid()
                and max(size.width(), size.height()) > MAX_DECODE_DIMENSION
            ):
                reader.setScaledSize(
                    size.scaled(
                        MAX_DECODE_DIMENSION, MAX_DECODE_DIMENSION,
                        Qt.KeepAspectRatio,
                    )
                )
            image = reader.read()
            if not image.isNull():
                pixmap = QPixmap.fromImage(image)
                if not pixmap.isNull():
                    return pixmap
        except Exception:
            pass
        finally:
            try:
                buffer.close()
            except Exception:
                pass
        pixmap = QPixmap()
        pixmap.loadFromData(QByteArray(data))
        return pixmap

    def _download(self, url: str, fallback: str,
                  base_dir: Path | None) -> None:
        req = QNetworkRequest(QUrl(url))
        req.setHeader(QNetworkRequest.UserAgentHeader, PCL_USER_AGENT)
        # 图片 CDN 与主页源的反盗链策略不同：pcl.wyc-w.top 的图片
        # 带 PCL 的 Referer 反而返回 403，因此图片请求只发送 UA。
        req.setAttribute(QNetworkRequest.RedirectPolicyAttribute,
                         QNetworkRequest.NoLessSafeRedirectPolicy)
        try:
            req.setTransferTimeout(IMAGE_TRANSFER_TIMEOUT_MS)
        except (AttributeError, TypeError):
            pass
        reply = self.nam.get(req)

        def done() -> None:
            data = b""
            pixmap = QPixmap()
            try:
                if reply.error() == QNetworkReply.NoError:
                    raw = bytes(reply.readAll())
                    if 0 < len(raw) <= MAX_IMAGE_BYTES:
                        data = raw
                reply.deleteLater()
                if data:
                    pixmap = self._decode_pixmap(data)
                    if not pixmap.isNull():
                        try:
                            cache = self._cache_path(url)
                            temp = cache.with_name(cache.name + ".tmp")
                            temp.write_bytes(data)
                            os.replace(temp, cache)
                        except OSError:
                            pass
            except RuntimeError:
                pass
            finally:
                callbacks = self._pending.pop(url, [])
                self._active = max(0, self._active - 1)
                if not pixmap.isNull():
                    self._deliver(callbacks, pixmap)
                elif fallback:
                    for callback in callbacks:
                        self.load(fallback, callback, "", base_dir)
                else:
                    self._deliver(callbacks, QPixmap())
                self._pump()

        reply.finished.connect(done)
