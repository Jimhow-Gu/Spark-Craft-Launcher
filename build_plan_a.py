#!/usr/bin/env python3
"""Build the Plan A onefile: system fonts + Windows Media Foundation.

This is the zero-risk size comparison against the full-content onedir
installer.  It removes FFmpeg and the bundled HarmonyOS font, so HEVC
videos that need FFmpeg on Windows 10 will no longer play.

Usage:
    python build_plan_a.py
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SPEC = ROOT / "SparkCraft_Slim.spec"
DIST = ROOT / "dist_plan_a"
WORK = ROOT / "build_plan_a"
EXE = DIST / "Spark Craft Launcher.exe"
IMAGE_PLUGINS = ("qgif.dll", "qico.dll", "qjpeg.dll", "qwebp.dll")
try:
    from build_slim import KEY_MARKERS
except Exception:
    KEY_MARKERS = ()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fail(message: str) -> None:
    raise SystemExit("PLAN A BUILD FAILED: " + message)


def build() -> None:
    DIST.mkdir(parents=True, exist_ok=True)
    cmd = [
        sys.executable, "-m", "PyInstaller", str(SPEC),
        "--noconfirm", "--clean",
        "--distpath", str(DIST), "--workpath", str(WORK),
    ]
    print("running:", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=str(ROOT), check=True)


def inspect() -> Path:
    if not EXE.is_file():
        fail(f"没有生成 {EXE}")
    data = EXE.read_bytes()
    if b"UPX!" in data:
        fail("检测到 UPX 标记")
    for marker in KEY_MARKERS:
        if marker.encode() in data:
            fail("构建中仍含旧 CurseForge Key")
    try:
        from PyInstaller.archive.readers import CArchiveReader
        names = [str(name).replace("/", "\\").lower() for name in CArchiveReader(str(EXE)).toc]
    except ImportError:
        fail("当前环境缺少 PyInstaller archive reader")
    if not any(name.endswith("\\windowsmediaplugin.dll") for name in names):
        fail("Windows Media Foundation 插件丢失")
    if any(name.endswith("\\ffmpegmediaplugin.dll") for name in names):
        fail("Plan A 不应包含 FFmpeg 插件")
    if any(Path(name).name.startswith(("avcodec-", "avformat-", "avutil-", "swscale-", "swresample-")) for name in names):
        fail("Plan A 不应包含 FFmpeg 运行库")
    if any("\\font\\harmonyos" in name for name in names):
        fail("Plan A 不应包含内置字体")
    for plugin in IMAGE_PLUGINS:
        if not any(name.endswith("\\imageformats\\" + plugin) for name in names):
            fail(f"图片插件丢失: {plugin}")
    for asset in ("data\\default_resources.zip", "data\\fool_versions.json"):
        if not any(name.endswith(asset) for name in names):
            fail(f"资源丢失: {asset}")
    if any(name.startswith("ui\\imgs\\") or name.startswith("ui\\pcl_home\\assets\\") for name in names):
        fail("旧版展开资源仍被打进 exe，应只保留默认资源包")
    if any(name.endswith("\\loading_small.gif") for name in names):
        fail("Loading_small.gif 不应再打进 exe")
    size = EXE.stat().st_size
    if size > 27501034:
        fail(f"exe 体积超过基线 27,501,034: {size}")
    import marshal
    hotload_src = ROOT / "core" / "hotload.py"
    hotload_pyc = len(marshal.dumps(compile(
        hotload_src.read_text(encoding="utf-8"),
        str(hotload_src), "exec", optimize=2,
    ))) + 16
    if hotload_pyc > 8 * 1024:
        fail(f"hotload.pyc 超过 8 KB 门禁: {hotload_pyc}")
    return EXE


def make_zip(exe: Path) -> Path:
    out = DIST / "Spark.Craft.Launcher.Slim.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.write(exe, exe.name)
    return out


def main() -> None:
    build()
    exe = inspect()
    archive = make_zip(exe)
    print("\n=== PLAN A ONEFILE OK ===")
    print(f"exe:          {exe.stat().st_size:,} bytes")
    print(f"exe sha256:   {sha256(exe)}")
    print(f"zip:          {archive.stat().st_size:,} bytes")
    print(f"zip sha256:   {sha256(archive)}")
    print(f"output:       {exe}")


if __name__ == "__main__":
    main()
