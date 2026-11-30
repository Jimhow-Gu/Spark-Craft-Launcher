"""下载线路：和启动器自动更新共用同一套 GitHub Release 候选规则。

更新包和组件包都不应该各自维护一份加速线路；这里把“页面地址 + API
地址 + 加速镜像”的生成逻辑收在一起，任何调用方拿到的顺序都一致。
"""

from __future__ import annotations

REPO = 'Jimhow-Gu/Spark-Craft-Launcher'
API_LATEST = f'https://api.github.com/repos/{REPO}/releases/latest'
API_KGGITHUB = f'https://api.kkgithub.com/repos/{REPO}/releases/latest'
API_ACCELERATED = f'https://gh-proxy.com/{API_LATEST}'

# 不同机房对镜像的连通性差异很大，尽量多留回退。
DOWNLOAD_ACCELERATORS = (
    'https://gh-proxy.com/',
    'https://ghfast.top/',
    'https://ghproxy.cc/',
    'https://ghproxy.net/',
)


def asset_candidates(
    asset_url: str = '',
    asset_api_url: str = '',
    extra_urls: tuple[str, ...] | list[str] = (),
) -> list[tuple[str, dict]]:
    """生成更新附件/组件包的候选地址，保持 (url, headers) 结构。

    - `asset_url`：浏览器的 `releases/download/...` 页面；
    - `asset_api_url`：GitHub API 的 asset 接口，返回二进制流；
    - `extra_urls`：清单里显式写的自定义源，排在官方路线之后。
    """

    browser_url = str(asset_url or '').strip()
    api_url = str(asset_api_url or '').strip()
    candidates: list[tuple[str, dict]] = []
    seen: set[str] = set()

    def add(url: str, headers: dict | None = None) -> None:
        url = str(url or '').strip()
        if not url or url in seen:
            return
        seen.add(url)
        candidates.append((url, dict(headers or {})))

    # releases/download 页面通常由镜像直接缓存，先走这条路线；随后再用
    # GitHub API 的 asset 接口兜底（它返回二进制流而不是 HTML 错误页）。
    if browser_url.startswith(
        (
            'https://github.com/',
            'http://github.com/',
            'https://objects.githubusercontent.com/',
        )
    ):
        for prefix in DOWNLOAD_ACCELERATORS:
            add(prefix + browser_url)

    if api_url:
        add('https://gh-proxy.com/' + api_url, {'Accept': 'application/octet-stream'})
        if api_url.startswith('https://api.github.com/'):
            add(
                api_url.replace(
                    'https://api.github.com/',
                    'https://api.kkgithub.com/',
                    1,
                ),
                {'Accept': 'application/octet-stream'},
            )
        add(api_url, {'Accept': 'application/octet-stream'})

    if browser_url:
        add(browser_url)

    for url in extra_urls or ():
        add(url)
    return candidates


__all__ = [
    'API_ACCELERATED',
    'API_KGGITHUB',
    'API_LATEST',
    'DOWNLOAD_ACCELERATORS',
    'asset_candidates',
]
