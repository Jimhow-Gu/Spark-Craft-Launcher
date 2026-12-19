"""按真实下载速度选择候选源。

这个模块只做一件事：用 Range 读取一小段数据，测出 TTFB 和吞吐，
把“当前网络下最快”的源排到前面。它不负责下载完整文件，也不改变
业务层的重试逻辑；下载失败时仍由调用方切到下一个候选。
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Iterable, Sequence
from urllib.parse import urlparse

from core.net import HttpClient, network_available

logger = logging.getLogger('SourceRace')

# 探测只取 256KB：足够区分慢源，又不会浪费太多流量。
DEFAULT_SAMPLE_BYTES = 256 * 1024
# 同一 URL 的测速结果缓存 5 分钟；避免每个文件都重新探测。
DEFAULT_TTL = 300.0
# 单次探测总超时；慢源不应拖住整个下载。
DEFAULT_TIMEOUT = (3.0, 6.0)
# 少于这个字节数视为“没有真正读到内容”，通常是错误页/空响应。
MIN_SAMPLE_BYTES = 4096


@dataclass
class ProbeResult:
    url: str
    score: float = 0.0
    ttfb: float = 0.0
    speed: float = 0.0
    sample_bytes: int = 0
    status: int = 0
    content_type: str = ''
    error: str = ''
    measured_at: float = field(default_factory=time.monotonic)

    @property
    def healthy(self) -> bool:
        return self.score > 0 and not self.error


class SourceRanker:
    """线程安全的候选源测速器。

    用法：
        ranked = SourceRanker().rank(urls)
        ranked = SourceRanker().rank_candidates([(url, headers), ...])
    """

    def __init__(
        self,
        *,
        ttl: float = DEFAULT_TTL,
        sample_bytes: int = DEFAULT_SAMPLE_BYTES,
        timeout: tuple[float, float] = DEFAULT_TIMEOUT,
        max_workers: int = 4,
        cache: bool = True,
    ):
        self.ttl = max(30.0, float(ttl))
        self.sample_bytes = max(64 * 1024, int(sample_bytes))
        self.timeout = timeout
        self.max_workers = max(1, min(8, int(max_workers)))
        self.cache = bool(cache)
        self._lock = threading.Lock()
        self._cache: dict[str, ProbeResult] = {}
        self.last_offline = False

    # ------------------------------------------------------------------
    def clear(self) -> None:
        with self._lock:
            self._cache.clear()

    @staticmethod
    def _host_key(url: str) -> str:
        return (urlparse(str(url)).hostname or str(url)).lower()

    def _lookup(self, key: str) -> ProbeResult | None:
        with self._lock:
            item = self._cache.get(key)
        if item is None:
            return None
        if time.monotonic() - item.measured_at > self.ttl:
            with self._lock:
                self._cache.pop(key, None)
            return None
        return item

    def cached(self, url: str) -> ProbeResult | None:
        # 先查这个 URL 自己的失败记录，再查同主机的健康记录。
        # 不能把某个路径的 404 缓存成整台主机失败，否则同一 CDN 上
        # 其他可用文件会被一起判死。
        url_key = 'url:' + str(url)
        item = self._lookup(url_key)
        if item is not None:
            return item
        return self._lookup('host:' + self._host_key(url))

    def _remember(self, result: ProbeResult) -> None:
        if not self.cache:
            return
        # 成功结果按主机共享，失败结果只记具体 URL。
        key = (
            'host:' + self._host_key(result.url)
            if result.healthy
            else 'url:' + str(result.url)
        )
        with self._lock:
            self._cache[key] = result

    # ------------------------------------------------------------------
    def probe(self, url: str, headers: dict | None = None) -> ProbeResult:
        """测一个 URL；失败返回 score=0 的结果，不抛异常。"""

        url = str(url or '').strip()
        result = ProbeResult(url=url)
        if not url:
            result.error = '空地址'
            return result

        client = None
        resp = None
        started = time.monotonic()
        try:
            client = HttpClient(timeout=max(self.timeout), retries=1)
            request_headers = dict(headers or {})
            request_headers.setdefault('Range', f'bytes=0-{self.sample_bytes - 1}')
            request_headers.setdefault('Accept-Encoding', 'identity')
            resp = client.session.get(
                url,
                headers=request_headers,
                stream=True,
                timeout=self.timeout,
                verify=client._verify_certs,
                allow_redirects=True,
            )
            result.status = int(resp.status_code)
            result.content_type = str(resp.headers.get('Content-Type') or '').lower()
            if resp.status_code not in (200, 206):
                result.error = f'HTTP {resp.status_code}'
                return result

            # GitHub API 的错误页、镜像的验证页经常是 HTML/JSON；这类
            # 响应即使“下载很快”也不能当有效源。
            if (
                'text/html' in result.content_type
                or 'application/json' in result.content_type
                or 'text/plain' in result.content_type
            ):
                result.error = f'非二进制响应: {result.content_type}'
                return result

            # 分块读到 sample_bytes，分别记录首字节时间和读取耗时；
            # 这样慢握手和低带宽不会被混成一个数。
            chunks: list[bytes] = []
            total_bytes = 0
            ttfb = 0.0
            read_start = 0.0
            while total_bytes < self.sample_bytes:
                chunk = resp.raw.read(
                    min(16384, self.sample_bytes - total_bytes),
                    decode_content=True,
                ) or b''
                if not chunk:
                    break
                now = time.monotonic()
                if not chunks:
                    ttfb = max(0.001, now - started)
                    read_start = now
                chunks.append(chunk)
                total_bytes += len(chunk)
            data = b''.join(chunks)
            result.ttfb = ttfb
            result.sample_bytes = len(data)
            if len(data) < MIN_SAMPLE_BYTES:
                result.error = f'样本过小: {len(data)} bytes'
                return result
            elapsed = max(0.001, time.monotonic() - read_start)
            result.speed = len(data) / elapsed

            head = data[:64].lstrip().lower()
            if head.startswith(b'<!doctype') or head.startswith(b'<html'):
                result.error = '返回 HTML 错误页'
                return result

            # 吞吐为主，TTFB 作为小幅加权：大文件更看持续速度，
            # 小文件/更新包也不想选一个“带宽高但握手很慢”的源。
            result.score = result.speed / (1.0 + min(result.ttfb, 3.0) / 3.0)
            return result
        except Exception as exc:
            result.error = f'{type(exc).__name__}: {exc}'
            return result
        finally:
            try:
                if resp is not None:
                    resp.close()
            except Exception:
                pass
            try:
                if client is not None:
                    client.close()
            except Exception:
                pass

    # ------------------------------------------------------------------
    def rank(
        self,
        urls: Sequence[str],
        *,
        headers_by_url: dict[str, dict] | None = None,
        force: bool = False,
    ) -> list[str]:
        """按速度返回候选；失败/未测到的源保留原顺序垫底。"""

        unique_urls = []
        seen = set()
        for url in urls or []:
            url = str(url or '').strip()
            if url and url not in seen:
                seen.add(url)
                unique_urls.append(url)
        if len(unique_urls) <= 1:
            return unique_urls

        # 断网/被强制代理时不做测速，避免每个下载都等超时。
        if not network_available():
            self.last_offline = True
            return unique_urls
        self.last_offline = False

        cached: dict[str, ProbeResult] = {}
        pending: list[str] = []
        for url in unique_urls:
            item = None if force else self.cached(url)
            if item is not None:
                cached[url] = item
            else:
                pending.append(url)

        if pending:
            results: dict[str, ProbeResult] = {}
            with ThreadPoolExecutor(
                max_workers=min(self.max_workers, len(pending))
            ) as pool:
                futures = {
                    pool.submit(
                        self.probe, url, (headers_by_url or {}).get(url)
                    ): url
                    for url in pending
                }
                for future in as_completed(futures):
                    url = futures[future]
                    try:
                        item = future.result()
                    except Exception as exc:
                        item = ProbeResult(url=url, error=str(exc))
                    results[url] = item
                    # 失败结果也要缓存：否则同一台主机的每个小文件都会
                    # 重新探测一次，几千个 assets 会平白多出大量请求。
                    self._remember(item)
            cached.update(results)

        healthy = [u for u in unique_urls if cached.get(u) and cached[u].healthy]
        failed = [u for u in unique_urls if u not in healthy]
        healthy.sort(
            key=lambda u: (
                cached[u].score,
                -cached[u].ttfb,
                cached[u].sample_bytes,
            ),
            reverse=True,
        )
        logger.info(
            '源测速: %s',
            ', '.join(
                f'{urlparse(u).hostname}={cached[u].score / 1024:.1f}KB/s'
                for u in healthy[:4]
            ) or '无可用源，回退原顺序',
        )
        return healthy + failed

    def rank_candidates(
        self,
        candidates: Iterable[tuple[str, dict]],
        *,
        force: bool = False,
    ) -> list[tuple[str, dict]]:
        """保持 (url, headers) 结构；给更新下载等调用方使用。"""

        pairs = [(str(url), dict(headers or {})) for url, headers in candidates]
        ranked = self.rank(
            [url for url, _ in pairs],
            headers_by_url={url: headers for url, headers in pairs},
            force=force,
        )
        header_map = {url: headers for url, headers in pairs}
        return [(url, header_map.get(url, {})) for url in ranked]

_SHARED_DOWNLOAD_RANKER = None
_SHARED_RANKER_LOCK = threading.Lock()


def rank_download_sources(urls, *, force: bool = False) -> list[str]:
    """按实际下载速度重排候选源；同一主机只探测一个代表地址。

    探测失败或未返回结果的地址仍保留在末尾作为回退，不丢弃任何源。
    """

    global _SHARED_DOWNLOAD_RANKER
    values = []
    seen = set()
    for raw in urls or ():
        url = str(raw or '').strip()
        if url and url not in seen:
            seen.add(url)
            values.append(url)
    if len(values) <= 1:
        return values
    host_order = []
    host_groups = {}
    for url in values:
        host = (urlparse(url).hostname or url).lower()
        if host not in host_groups:
            host_order.append(host)
            host_groups[host] = []
        host_groups[host].append(url)
    if len(host_order) <= 1:
        return values
    with _SHARED_RANKER_LOCK:
        if _SHARED_DOWNLOAD_RANKER is None:
            _SHARED_DOWNLOAD_RANKER = SourceRanker()
        ranker = _SHARED_DOWNLOAD_RANKER
    probes = [host_groups[host][0] for host in host_order]
    try:
        ranked = ranker.rank(probes, force=force)
    except Exception:
        ranked = probes
    rank_index = {}
    for index, url in enumerate(ranked or ()):
        host = (urlparse(str(url)).hostname or str(url)).lower()
        if host not in rank_index:
            rank_index[host] = index
    ordered_hosts = sorted(
        host_order, key=lambda host: rank_index.get(host, len(host_order))
    )
    result = []
    for host in ordered_hosts:
        result.extend(host_groups[host])
    return result
