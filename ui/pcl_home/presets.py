"""PCL 主页预设表。

PCL 的预设编号（UiCustomPreset）是稳定的外部契约，SCL 不能只抄一份写死的
UI 列表：这里把编号、显示名、作者、内容来源拆成数据，设置页和加载器共用。

后续新增预设时，只需在表里加一条；如果启用远程 manifest，也可以在不发版
的情况下追加（见 service.py 的 manifest 逻辑）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable


@dataclass(frozen=True)
class PclHomePreset:
    """一个 PCL 主页预设。"""

    key: str
    pcl_index: int
    title: str
    author: str = ""
    url: str = ""
    fallback_urls: tuple[str, ...] = ()
    builtin_xaml: str = ""
    enabled: bool = True

    @property
    def display_name(self) -> str:
        if self.author:
            return f"{self.title}（作者：{self.author}）"
        return self.title

    @property
    def is_builtin(self) -> bool:
        return bool(self.builtin_xaml)


# PCL 的 1 号是内置回声洞；其余为联网 XAML。
# 这里保留 PCL 的 UiCustomPreset 编号，方便导入/导出 PCL 配置。
_REFRESH_LOGO = (
    "M512.0 838.3c-80.2 0-153.4-29.3-210.2-77.4l75.5-75.5c11.5-11.5 "
    "25.8-22.0 25.8-37.0a27.2 27.2 0 0 0-27.1-27.1H104.0c-27.1 0-27.1 "
    "23.9-27.1 27.1v271.9a27.1 27.1 0 0 0 27.1 27.1c15.0 0 27.8-16.6 "
    "42.5-31.2l77.9-77.9c76.6 67.7 177.1 108.9 287.4 108.9 221.7 0 "
    "404.5-166.0 431.2-380.6h-109.8c-25.9 154.2-159.7 271.9-321.3 "
    "271.9zM919.9 76.6c-15.0 0-27.8 16.6-42.5 31.3L799.5 185.8c-76.5-67.7-"
    "177.1-108.9-287.4-108.9-221.8 0-404.5 166.1-431.3 380.6H190.6c25.9-"
    "154.2 159.7-271.9 321.4-271.9 80.2 0 153.4 29.3 210.1 77.4l-75.5 "
    "75.5c-11.6 11.5-25.8 22.0-25.8 37.1a27.2 27.2 0 0 0 27.1 27.1h271.9"
    "c27.1 0 27.1-23.9 27.1-27.1V103.8a27.1 27.1 0 0 0-27.1-27.1z"
)

_BUILTIN_CAVE = f"""
<local:MyCard Title="回声洞" Margin="0,0,0,15">
  <TextBlock Margin="25,38,23,15" FontSize="13.5" IsHitTestVisible="False"
             Text="{{cave}}" TextWrapping="Wrap"
             Foreground="{{DynamicResource ColorBrush1}}" />
  <local:MyIconButton Height="22" Width="22" Margin="9"
      VerticalAlignment="Top" HorizontalAlignment="Right"
      EventType="刷新文本" EventData="cave" ToolTip="换一条回声"
      Logo="{_REFRESH_LOGO}" />
</local:MyCard>
"""

PRESETS: tuple[PclHomePreset, ...] = (
    PclHomePreset("cave", 1, "回声洞", builtin_xaml=_BUILTIN_CAVE),
    # SCL 已有 Minecraft 新闻的专用解析器；这里给通用加载器一个可用的
    # XAML 源。PCL 原版是 https://mcnews.meloong.com，但 SCL 现有默认
    # 新闻源是 news.bugjump.net，二者可以按配置切换。
    PclHomePreset("mcnews", 2, "Minecraft 新闻", "最亮的信标",
                  url="https://news.bugjump.net"),
    PclHomePreset("simple", 3, "简单主页", "MFn233",
                  url="https://pclhomeplazaoss.lingyunawa.top:26994/d/Homepages/MFn233/Custom.xaml",
                  enabled=False),
    PclHomePreset("modpack_daily", 4, "每日整合包推荐", "wkea",
                  url="https://pclsub.sodamc.com/"),
    PclHomePreset("skin_daily", 5, "Minecraft 皮肤推荐", "wkea",
                  url="https://forgepixel.com/pcl_sub_file"),
    PclHomePreset("openbmclapi", 6, "OpenBMCLAPI 仪表盘 Lite", "Silverteal、Mxmilu666",
                  url="https://pcl-bmcl.milu.ink/"),
    PclHomePreset("home_market", 7, "主页市场", "凌云",
                  url="https://pclhomeplazaoss.lingyunawa.top:26994/p/Homepages/Homepage.Market/Custom.xaml",
                  enabled=False),
    PclHomePreset("news_flash", 8, "PCL 新闻速报", "Joker2184",
                  url="https://pclhomeplazaoss.lingyunawa.top:26994/d/Homepages/Joker2184/UpdateHomepage.xaml",
                  enabled=False),
    # 列表隐藏标题/页面带 PCL 专属字样的内容，仍保留编号兼容读取。
    PclHomePreset("whats_new", 9, "PCL 新功能说明书", "WForst-Breeze",
                  url="https://raw.gitcode.com/WForst-Breeze/WhatsNewPCL/raw/main/Custom.xaml",
                  enabled=False),
    PclHomePreset("openmcim", 10, "OpenMCIM Dashboard", "SALTWOOD",
                  url="https://files.mcimirror.top/PCL",
                  enabled=False),
    PclHomePreset("magazine", 11, "杂志主页", "正源 Neclyon",
                  # 2026-11 上游把构建产物移到了 output 分支；旧 main/output
                  # 地址会 404。保留两个镜像作为回退。
                  url="https://gh-proxy.com/https://raw.githubusercontent.com/Neclyon/Magazine-Homepage-PCL/output/Custom.xaml",
                  fallback_urls=(
                      "https://raw.githubusercontent.com/Neclyon/Magazine-Homepage-PCL/output/Custom.xaml",
                      "https://cdn.jsdelivr.net/gh/Neclyon/Magazine-Homepage-PCL@output/Custom.xaml",
                  )),
    PclHomePreset("github_dashboard", 12, "PCL GitHub 仪表盘", "Deep-Dark-Forest",
                  url="https://ddf.pcl-community.top/Custom.xaml",
                  enabled=False),
    PclHomePreset("mc_summary", 13, "Minecraft 更新摘要", "pynickle",
                  url="https://raw.gitcode.com/ENC_Euphony/PCL-AI-Summary-HomePage/raw/master/Custom.xaml"),
    PclHomePreset("today_news", 14, "今日新闻热点", "EYicheng",
                  url="https://pcl.wyc-w.top/index.xaml"),
    PclHomePreset("cheese", 15, "Minecraft 芝士站", "awaEric233",
                  url="https://mkss-services.awaeric.xyz"),
    PclHomePreset("mod_engine", 16, "整合包推荐引擎", "CHMYGZ",
                  url="https://qawsedrftgyhujiko.fun/pcl2/Custom.xaml"),
    PclHomePreset("bangumi", 17, "Bangumi 番剧主页", "wzyaeu",
                  url="https://bangumi.p.kaphia.top"),
    PclHomePreset("bilibili", 18, "Bilibili 热门", "wzyaeu",
                  url="https://bilibili.p.kaphia.top"),
    PclHomePreset("cloudmusic", 19, "Music 云音乐热门", "wzyaeu",
                  url="https://cloudmusic.p.kaphia.top"),
    PclHomePreset("mod_recommend", 20, "模组推荐", "llsgllsg",
                  url="https://pcl.xn--9iq209asnop94b.top/download/ModPage.xaml"),
    PclHomePreset("game_recommend", 21, "每日游戏推荐", "llsgllsg",
                  url="https://pcl.xn--9iq209asnop94b.top/download/GamePage.xaml"),
    PclHomePreset("wallpaper", 22, "Wallpaper 每日壁纸", "wzyaeu",
                  url="https://wallpaper.p.kaphia.top"),
    PclHomePreset("weather", 23, "Weather 天气预报", "wzyaeu",
                  url="https://weather-p.kaphia.top/{variable:PCLDailyWeatherPage:choose}.xaml"),
    PclHomePreset("goupiwang", 24, "新一代狗屁王大杂烩主页", "llsgllsg",
                  url="https://end.g-fish.dpdns.org/Custom.xaml"),
)


def visible_presets() -> list[PclHomePreset]:
    """设置页展示的预设；隐藏项仍可按 PCL 编号加载。"""
    return [p for p in PRESETS if p.enabled]


def by_key(key: str) -> PclHomePreset | None:
    aliases = {
        "minecraft_news": "mcnews",
        "news": "mcnews",
    }
    key = aliases.get(str(key or ""), str(key or ""))
    return next((p for p in PRESETS if p.key == key), None)


def by_pcl_index(index: int) -> PclHomePreset | None:
    return next((p for p in PRESETS if p.pcl_index == index), None)


def by_key_or_pcl(value: str | int | None) -> PclHomePreset:
    """兼容旧配置：key 或 PCL 数字编号。"""
    if isinstance(value, int):
        found = by_pcl_index(value)
    else:
        found = by_key(str(value or ""))
        if found is None:
            try:
                found = by_pcl_index(int(str(value)))
            except (TypeError, ValueError):
                pass
    if found is not None:
        return found
    return by_key("mcnews") or PRESETS[2]


def normalize_enabled(items: Iterable[PclHomePreset]) -> list[PclHomePreset]:
    return [p for p in items if p.enabled]
