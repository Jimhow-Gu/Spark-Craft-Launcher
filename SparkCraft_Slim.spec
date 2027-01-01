# -*- mode: python ; coding: utf-8 -*-
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

hiddenimports = [
    "PySide6.QtMultimedia",
    "PySide6.QtNetwork",
    "core.java_download",
    "core.forge_artifacts",
    "core.single_instance",
    "core.memory",
    "core.update",
    "core.components",
    "core.seasonal",
    "core.hotload",
    "core._hotload_impl",
    "core.resources",
    "ui.pages",
    "ui.pages.home_page",
    "ui.pages.version_page",
    "ui.pages.account_page",
    "ui.pages.settings_page",
    "ui.pages.about_page",
    "ui.pages.download_manager_page",
    "ui.pages.pcl_home_host",
    "ui.pages.news_page",
    "ui.pages.news_detail",
    "ui.pages.game_settings_page",
    "ui.pages.loader_modify_page",
    "ui.pages.mod_browser_page",
    "ui.pages.mod_manager_dialog",
    "ui.pages.modpack_import_page",
    "ui.pages.version_detail_page",
    "ui.widgets.page_host",
    "ui.widgets.safe_window",
    "ui.widgets.java_download_dialog",
    "ui.pcl_home",
    "ui.pcl_home.downloads",
    "ui.pages.pcl_home_host",
    "defusedxml.ElementTree",
]
hiddenimports += collect_submodules("minecraft_launcher_lib")

# 只打包界面实际使用的可选依赖，避免把 OpenSSL/cryptography 等带入安装包
excludes = [
    "OpenSSL",
    "cryptography",
    "urllib3.contrib.pyopenssl",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickWidgets",
    "PySide6.QtQuickControls2",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtVirtualKeyboard",
    # 未直接使用的可选压缩/日期库；移除避免把 pytz 时区库、ephem 等打进包内。
    "lunarcalendar",
    "pytz",
    "ephem",
    "dateutil",
    "zstandard",
    "brotli",
    "brotlicffi",
    "_brotli",
    # requests.help 才会用到 chardet；启动器不调用它。
    "chardet",
    "winsound",
    "pip",
    "pydoc",
    "pydoc_data",
    "win32con",
    "win32api",
    "win32",
    "win32evtlog",
    "pywintypes",
    "pythoncom",
    "decimal",
    "_decimal",
    "bz2",
    "_bz2",
    # 共享 CurseForge Key 会被 exe 提取，已改为用户自填；禁止再打包。
    "core._curseforge_key",
    "core.curseforge_builtin",
]

a = Analysis(
    ["main.py"],
    pathex=["."],
    binaries=[],
    datas=[
        ("data/default_resources.zip", "data"),
        ("data/fool_versions.json", "data"),
        # Plan A：不打包字体，运行时优先使用系统雅黑/Segoe UI。
        # QSS / 中文文案 / 图标默认包在运行期释放到 SCL/theme、i18n、assets。
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=2,
)

# PySide6 hook 会收集一些未使用的 Qt 模块/插件；这里剔除，减小体积。
_drop_prefixes = (
    "qt6qml", "qt6quick", "qt6pdf", "qt6virtualkeyboard",
)
_drop_names = {
    "qtvirtualkeyboardplugin.dll", "qpdf.dll",
    # 软件 OpenGL 回退（约 20 MB）和未使用的平台/图片插件。
    # 注意：Python 3.10 的 _ssl/_hashlib 依赖 OpenSSL 1.1，必须保留；
    # 未被 Python/Qt 使用的 OpenSSL 3 运行库则移除。
    "opengl32sw.dll", "libssl-3-x64.dll", "libcrypto-3-x64.dll",
    "qdirect2d.dll", "qminimal.dll", "qoffscreen.dll",
    "qicns.dll", "qtga.dll", "qtiff.dll", "qwbmp.dll",
    "qcertonlybackend.dll",
    # Windows 默认使用 Schannel；OpenSSL TLS 插件未使用。
    "qopensslbackend.dll",
    # Fusion 是强制基础样式；原生 Windows 样式插件未使用。
    "qmodernwindowsstyle.dll",
    # 网络状态监听插件未使用。
    "qnetworklistmanager.dll",
    # 界面只使用 PNG/ICO/GIF，不包含 SVG；去掉未使用的 SVG 模块和插件。
    "qt6svg.dll", "qsvg.dll", "qsvgicon.dll",
    # QtMultimedia/Gui 均不依赖 OpenGL 模块，且启动器使用光栅绘制。
    "qt6opengl.dll",
    # 触摸屏插件未使用。
    "qtuiotouchplugin.dll",
    # Plan A：媒体走系统 Media Foundation，完整移除 FFmpeg 栈。
    "ffmpegmediaplugin.dll",
    "pywintypes310.dll",
    "win32evtlog.pyd",
    "_bz2.pyd",
    "winsound.pyd",
    "avcodec-61.dll", "avformat-61.dll", "avutil-59.dll",
    "swscale-8.dll", "swresample-5.dll",
}


def _keep_binary(entry):
    name = str(entry[0]).replace(chr(92), "/").lower()
    base = name.rsplit("/", 1)[-1]
    if "/translations/" in name:
        return False
    if base.startswith(("avcodec-", "avformat-", "avutil-", "swscale-", "swresample-")):
        return False
    return not base.startswith(_drop_prefixes) and base not in _drop_names


a.binaries = [entry for entry in a.binaries if _keep_binary(entry)]
# translations 也可能被收集进 datas；启动器界面全部自带文本，不需要 Qt 翻译包。
# Loading.gif 是旧版备用图，实际使用 Loading_small.gif；打包时去掉大图。
_drop_datas = {
    "ui/imgs/loading.gif",
    # neutral 只用于编译期 PE 图标；运行时任务栏使用 light/dark。
    "ui/imgs/sparkler.ico",
    "ui/imgs/sparkler_neutral.ico",
    "ui/imgs/sparkler_neutral.png",
    "ui/imgs/sparkler.ico",
}
a.datas = [
    entry for entry in a.datas
    if "/translations/" not in str(entry[0]).replace(chr(92), "/").lower()
    and str(entry[0]).replace(chr(92), "/").lower() not in _drop_datas
]

# Plan A 只保留 Windows Media Foundation，FFmpeg 一旦漏进构建列表就失败。
_media_plugins = {
    os.path.basename(str(entry[0])).lower()
    for entry in a.binaries
}
if "windowsmediaplugin.dll" not in _media_plugins:
    raise SystemExit("Windows Media Foundation 多媒体插件未被收集")
if "ffmpegmediaplugin.dll" in _media_plugins:
    raise SystemExit("Plan A 不应包含 FFmpeg 多媒体插件")
for _entry in a.binaries:
    _base = os.path.basename(str(_entry[0])).lower()
    if _base.startswith(("avcodec-", "avformat-", "avutil-", "swscale-", "swresample-")):
        raise SystemExit(f"Plan A 不应包含 FFmpeg 运行库: {_base}")

# PyInstaller 会在 PySide6/shiboken6 下重复收集同一份 VC 运行时。
# 同名只保留一份，并统一放到解包根目录，避免 onefile 多解压约 1.2 MB。
_msvc_names = {
    "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
    "vcruntime140.dll", "vcruntime140_1.dll", "concrt140.dll",
}
_seen_msvc = set()
_deduped_binaries = []
for _entry in a.binaries:
    _base = os.path.basename(str(_entry[0])).lower()
    if _base in _msvc_names:
        if _base in _seen_msvc:
            continue
        _seen_msvc.add(_base)
        _entry = (_base, _entry[1], _entry[2])
    _deduped_binaries.append(_entry)
a.binaries = _deduped_binaries


pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="Spark Craft Launcher",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # 不使用 UPX：避免杀软误报并保持 Qt DLL 加载稳定。
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="ui/imgs/sparkler_neutral.ico",
)
