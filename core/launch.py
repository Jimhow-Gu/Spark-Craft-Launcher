'''
启动核心模块 - 完整 LaunchManager 和安全终止的 LaunchWorker
修正：避免 _process 为 None 时调用 wait
'''

import subprocess
import os
import platform
import re
import shutil
import sys
import json
import math
import logging
import threading
import time
from pathlib import Path
from datetime import datetime
from PySide6.QtCore import QThread, Signal
from core.config import ConfigManager
logger = logging.getLogger('LaunchManager')
HOTLOAD_MARKER = 'builtin'
_SHARED_JAVA_LIST = None
_JAVA_LIST_LOCK = threading.Lock()


def apply_high_performance_gpu_preference(java_path: str, enabled: bool=True):
    '''按 exe 路径写入 Windows 显卡首选项，避免 Java 被分到核显。'''

    if platform.system() != 'Windows':
        return
    try:
        exe = str(Path(java_path).resolve())
    except (OSError, ValueError):
        return
    if not exe.lower().endswith('.exe') or not Path(exe).is_file():
        return
    try:
        import winreg
        key_path = r'Software\Microsoft\DirectX\UserGpuPreferences'
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(key, exe, 0, winreg.REG_SZ, 'GpuPreference=2;')
            else:
                try:
                    winreg.DeleteValue(key, exe)
                except FileNotFoundError:
                    pass
    except Exception as exc:
        logger.debug(f'写入显卡首选项失败（{java_path}）：{exc}')

def _library_applies(lib: dict) -> bool:
    '''按当前系统/架构判断 library 是否可用。

    合并 inheritsFrom 链时必须先过滤不适用于当前系统的条目，
    否则 osx 专用同名库会覆盖 windows 可用的 lwjgl 条目。
    '''

    rules = lib.get('rules')
    if not rules:
        return True
    os_name = 'windows' if platform.system() == 'Windows' else 'osx' if platform.system() == 'Darwin' else 'linux'
    is_64 = platform.architecture()[0] == '64bit'
    allowed = False
    def matches(rule: dict) -> bool:
        for key, value in (rule.get('os') or {}).items():
            if key == 'name' and value != os_name:
                return False
            if key == 'arch' and value == 'x86' and is_64:
                return False
            if key == 'arch' and value in ('x86_64', 'amd64') and not is_64:
                return False
        return True

    for rule in rules:
        if not matches(rule):
            continue
        if rule.get('action') == 'disallow':
            return False
        if rule.get('action') == 'allow':
            allowed = True
    return allowed

def _existing_classpath(classpath):
    '''过滤 classpath 中不存在的路径。

    minecraft_launcher_lib 会为只有 natives 分类器的库生成一个并不存在的
    artifact 路径（例如 jinput-platform）。部分 Forge 模组会遍历
    java.class.path，遇到不存在的条目会直接抛 NoSuchFileException；
    过滤后既不影响类加载，也避免这类启动崩溃。
    '''

    kept = []
    for entry in str(classpath or '').split(os.pathsep):
        if not entry:
            continue
        try:
            if Path(entry).exists():
                kept.append(entry)
            else:
                logger.debug(f'忽略不存在的 classpath 条目: {entry}')
        except OSError:
            logger.debug(f'无法访问的 classpath 条目已忽略: {entry}')
    return os.pathsep.join(kept)


def normalize_java_executable(java_path) -> str:
    '''统一使用 java.exe：传入 javaw.exe 时自动换成同目录的 java.exe。'''

    path = str(java_path or '').strip()
    if not path:
        return ''
    try:
        path_obj = Path(path)
        if path_obj.name.lower() == 'javaw.exe':
            console_java = path_obj.with_name('java.exe')
            if console_java.is_file():
                return str(console_java)
    except Exception:
        pass
    return path


def pretty_java_version(version) -> str:
    '''把 Java 8 的 1.8.0_xxx 显示成 8.0.xxx，其余版本保持原样。'''

    text = str(version or '').strip()
    match = re.match(r'^1\.8\.0[._-]?(\d+)', text)
    if match:
        return f'8.0.{match.group(1)}'
    if text == '1.8.0':
        return '8.0.0'
    return text


def java_major_version(version):
    text = pretty_java_version(version)
    match = re.match(r'^(\d+)', text)
    try:
        return int(match.group(1)) if match else None
    except (AttributeError, ValueError):
        return None


def format_java_label(version, java_path) -> str:
    '''格式化 Java 列表项：Java 25 (25.0.2): C:\\...\\bin\\'''

    exe = Path(normalize_java_executable(java_path))
    bindir = exe.parent
    bindir_text = str(bindir).rstrip('\\/') + os.sep
    full = pretty_java_version(version)
    major = java_major_version(full)
    if major is None:
        return f'Java: {bindir_text}'
    return f'Java {major} ({full}): {bindir_text}'


def unique_java_entries(java_list):
    '''只保留 java.exe，并按可执行文件路径去重。'''

    entries = []
    seen = set()
    for version, path in (java_list or []):
        exe = normalize_java_executable(path)
        try:
            if Path(exe).name.lower() != 'java.exe' or not os.path.isfile(exe):
                continue
            key = os.path.normcase(os.path.abspath(exe))
        except Exception:
            continue
        if key in seen:
            continue
        seen.add(key)
        entries.append((str(version or ''), exe))
    return entries


def chinese_lang_code(base_version) -> str:
    '''返回当前 Minecraft 版本使用的简体中文语言代码。

    1.13+ 的 options.txt 使用小写 zh_cn；旧版本仍然认 zh_CN。
    高版本首次启动时如果写成 zh_CN，游戏会回退到英文。
    '''

    match = re.search(r'(\d+)\.(\d+)', str(base_version or '').strip())
    if match:
        try:
            if (int(match.group(1)), int(match.group(2))) >= (1, 13):
                return 'zh_cn'
        except ValueError:
            pass
    return 'zh_CN'

def parse_mem_to_mb(mem_str):
    '''把内存文本转换为整数 MB；Java 的 -Xmx/-Xms 不接受小数。'''

    match = re.match(
        r'^\s*(\d+(?:\.\d+)?)\s*([GMK]?)\s*$',
        str(mem_str or ''),
        re.I,
    )
    if not match:
        return 2048
    try:
        val = float(match.group(1))
    except (TypeError, ValueError):
        return 2048
    if not math.isfinite(val) or val <= 0:
        return 2048
    unit = match.group(2).upper()
    if unit == 'G':
        return int(round(val * 1024))
    if unit == 'K':
        return max(1, int(round(val / 1024)))
    return int(round(val))


_BATCH_SPECIAL = ' \t&|<>^()'


def _batch_arg(value) -> str:
    '''序列化 cmd 参数：转义 %，并对空格/特殊字符加引号。'''

    text = str(value).replace('%', '%%')
    if not text:
        return '""'
    if any(ch in text for ch in _BATCH_SPECIAL) or '"' in text:
        text = text.replace('"', '\\"')
        return f'"{text}"'
    return text


def _batch_title_text(value) -> str:
    '''title 命令保留空格，只转义 cmd 元字符。'''

    text = str(value).replace('%', '%%')
    for ch in '^&|<>()':
        text = text.replace(ch, '^' + ch)
    return text


def _classpath_set_lines(classpath: str) -> list:
    '''把长 classpath 拆到 set "CP=..." 多行，避免 cmd 单行上限。'''

    remaining = str(classpath)
    chunks = []
    while len(remaining) > 3000:
        cut = remaining.rfind(';', 0, 3000)
        if cut < 0:
            cut = 3000
        else:
            cut += 1
        chunks.append(remaining[:cut])
        remaining = remaining[cut:]
    chunks.append(remaining)
    lines = []
    for index, chunk in enumerate(chunks):
        escaped = chunk.replace('%', '%%')
        if index == 0:
            lines.append(f'set "CP={escaped}"')
        else:
            separator = '' if chunks[index - 1].endswith(';') else ';'
            lines.append(f'set "CP=%CP%{separator}{escaped}"')
    return lines


def _serialize_batch_command(command: list, version: str, game_dir) -> list:
    '''把完整 Java 命令行序列化为 PCL 风格的 bat 行。'''

    command = [str(arg) for arg in command]
    if command:
        java_exe = Path(command[0])
        if java_exe.name.lower() in ('javaw.exe', 'javaw'):
            command[0] = str(java_exe.with_name('java.exe'))
    # 长 classpath 改为 set CP 后再引用，避免超过 cmd 行长度限制。
    cp_value = ''
    cp_index = None
    legacy_index = None
    for index, arg in enumerate(command):
        if arg == '-cp' and index + 1 < len(command):
            if cp_index is None:
                cp_index = index + 1
                cp_value = command[index + 1]
        elif arg.startswith('-DlegacyClassPath='):
            if legacy_index is None:
                legacy_index = index
                if not cp_value:
                    cp_value = arg.split('=', 1)[1]
    total_length = sum(len(arg) + 3 for arg in command)
    use_cp_var = bool(cp_value) and (len(cp_value) > 5000 or total_length > 7000)
    set_lines = []
    cp_token = '@@SCL_CP_VALUE@@'
    cp_prop_token = '@@SCL_CP_PROPERTY@@'
    if use_cp_var:
        set_lines = _classpath_set_lines(cp_value)
        if cp_index is not None:
            command[cp_index] = cp_token
        if legacy_index is not None:
            command[legacy_index] = cp_prop_token
    java_line = ' '.join(_batch_arg(arg) for arg in command)
    if use_cp_var:
        java_line = java_line.replace(cp_token, '"%CP%"')
        java_line = java_line.replace(
            cp_prop_token, '"-DlegacyClassPath=%CP%"'
        )
    version_text = _batch_title_text(version)
    game_text = str(game_dir).replace('%', '%%')
    lines = [
        'chcp 936>nul',
        '@echo off',
        'setlocal DisableDelayedExpansion',
        f'title 启动 - {version_text}',
        'echo 游戏正在启动，请稍候。',
        f'cd /D "{game_text}"',
    ]
    if set_lines:
        lines.extend(set_lines)
    lines.extend(['', java_line, '', 'echo 游戏已退出。', 'pause'])
    return lines


def parse_placeholder(text: str, ctx: dict) -> str:
    if not text:
        return ''
    now = datetime.now()
    time_ctx = {'{date}': now.strftime('%Y/%m/%d'), '{time}': now.strftime('%H:%M:%S')}
    full_ctx = {**time_ctx, **ctx}
    result = text
    for tag, value in full_ctx.items():
        result = result.replace(tag, str(value))
    return result

class LaunchManager:
    def __init__(self):
        self.config = ConfigManager()
        self._auth_manager = None
        self._cached_java_list = None
        self.LAUNCHER_NAME = 'SCL'
        self.LAUNCHER_VERSION = '1.1.0'
        self.last_window_title = ''

    @property
    def auth(self):
        '''账号模块包含网络/微软登录依赖，首屏不启动游戏时不需要。'''

        if self._auth_manager is None:
            from core.auth import AuthManager
            self._auth_manager = AuthManager()
        return self._auth_manager

    def detect_java(self) -> str:
        user_java = self.config.get('java_path', '')
        if user_java and os.path.isfile(user_java):
            return user_java
        try:
            import minecraft_launcher_lib
            java_path = minecraft_launcher_lib.utils.get_java_executable()
            if java_path:
                return java_path
            return ''
        except Exception:
            return ''

    def validate_java(self, java_path: str) -> tuple[bool, str]:
        if not java_path or not os.path.isfile(java_path):
            return (False, 'Java 路径无效')
        try:
            result = subprocess.run(
                [java_path, '-version'], capture_output=True, text=True, timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0,
            )
            if result.returncode == 0:
                version_info = result.stderr or result.stdout
                if version_info:
                    return True, version_info.split('\n')[0]
                return True, '可用'
            return (False, 'Java 执行失败')
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return (False, 'Java 无法执行')

    def get_cached_java_list(self):
        global _SHARED_JAVA_LIST
        if self._cached_java_list is not None:
            return self._cached_java_list
        with _JAVA_LIST_LOCK:
            shared = _SHARED_JAVA_LIST
        if shared is None:
            # 扫描不持锁进行：扫描过程中会调用 _get_java_version → 读取缓存，
            # 若持锁会导致扫描线程自锁、界面永久卡死
            shared = self._detect_all_java()
            with _JAVA_LIST_LOCK:
                _SHARED_JAVA_LIST = shared
        self._cached_java_list = shared
        return self._cached_java_list

    def peek_cached_java_list(self):
        '''不触发扫描，返回当前已检测到的 Java 列表；尚未完成时返回 None。'''

        with _JAVA_LIST_LOCK:
            if _SHARED_JAVA_LIST is None:
                return None
            self._cached_java_list = list(_SHARED_JAVA_LIST)
            return list(_SHARED_JAVA_LIST)

    def refresh_java_list(self):
        global _SHARED_JAVA_LIST
        result = self._detect_all_java()
        with _JAVA_LIST_LOCK:
            _SHARED_JAVA_LIST = result
            self._cached_java_list = result
        return result

    def _get_required_java_version(self, minecraft_version):
        from core.java_requirements import (
            java_requirement_bounds, recommended_java_major,
        )
        try:
            context = self._get_java_context(minecraft_version)
            low, _high = java_requirement_bounds(
                context['base'],
                loader=context['loader'],
                loader_version=context['loader_version'],
                release_time=context['release_time'],
                has_optifine=context['has_optifine'],
                java_major=context['java_major'],
            )
            return int(low)
        except Exception:
            pass
        mc_dir = Path(self.config.get_mc_dir())
        version_root = mc_dir / 'versions'
        try:
            pack = json.loads((version_root / minecraft_version / 'pmgl_pack.json').read_text(encoding='utf-8'))
            base = str(pack.get('mc_version') or '').strip()
            if base:
                recommended = recommended_java_major(base)
                if recommended:
                    return recommended
        except (OSError, ValueError, TypeError):
            pass
        chain = []
        current = minecraft_version
        seen = set()
        while current and current not in seen and len(chain) < 10:
            seen.add(current)
            data = {}
            try:
                data = json.loads((version_root / current / f'{current}.json').read_text(encoding='utf-8'))
            except (OSError, ValueError, TypeError):
                data = {}
            chain.append((current, data))
            parent = data.get('inheritsFrom')
            if not parent:
                break
            current = parent
        majors = []
        for _version_id, data in chain:
            try:
                major = (data.get('javaVersion') or {}).get('majorVersion')
                if major:
                    majors.append(int(major))
            except (TypeError, ValueError):
                continue
        if majors:
            return max(majors)
        if chain:
            recommended = recommended_java_major(chain[-1][0])
            if recommended:
                return recommended
        recommended = recommended_java_major(minecraft_version)
        if recommended:
            return recommended
        parts = minecraft_version.split('.')
        if len(parts) >= 1:
            try:
                major = int(parts[0])
                if major >= 26:
                    return 25
                if major >= 21:
                    return 21
                if major >= 18:
                    return 17
                if major >= 17:
                    return 16
            except ValueError:
                pass
        return 8

    def _detect_all_java(self):
        java_list = []
        seen_paths = set()

        def add_candidate(full):
            if not full:
                return
            full = normalize_java_executable(full)
            if Path(str(full)).name.lower() != 'java.exe':
                return
            try:
                key = os.path.normcase(os.path.abspath(str(full)))
            except Exception:
                return
            if key in seen_paths or not os.path.isfile(full):
                return
            seen_paths.add(key)
            ver = self._get_java_version(full)
            if ver:
                java_list.append((ver, str(full)))

        # 1) `where java` / PATH
        for exe_name in ('java.exe', 'javaw.exe'):
            found = shutil.which(exe_name)
            if found:
                add_candidate(found)
                javaw = os.path.join(os.path.dirname(found), 'javaw.exe')
                if os.path.isfile(javaw):
                    add_candidate(javaw)
        for d in os.environ.get('PATH', '').split(os.pathsep):
            for exe in ('javaw.exe', 'java.exe'):
                add_candidate(os.path.join(d, exe))

        # 2) 常见安装目录（所有固定盘符）
        # 即使 PATH 已命中也要继续扫描：PATH 通常只指向一个 Java（往往是过新的版本），
        # 找不到旧版本 Minecraft/Forge 需要的 Java 17。
        sub_dirs = (
            'Program Files\\Java',
            'Program Files (x86)\\Java',
            'Program Files\\Eclipse Adoptium',
            'Program Files\\Eclipse Foundation',
            'Program Files\\AdoptOpenJDK',
            'Program Files\\Microsoft',
            'Program Files\\Zulu',
            'Program Files\\BellSoft',
            'Program Files\\Amazon Corretto',
            'Program Files\\Semeru',
            'Program Files\\IBM\\Semeru',
            'Program Files\\GraalVM',
            'Program Files\\Android\\Android Studio\\jbr',
            'Program Files\\JetBrains',
            'Java',
            '.jdks',
            'Environment\\Java',
        )
        drive_roots = []
        java_home = os.environ.get('JAVA_HOME', '')
        if java_home:
            drive_roots.append(java_home)
        drives = self._fixed_drive_letters()
        for drive in drives:
            # 全盘符根目录：有些机器把 Java 放在 E:\java、D:\tools\jdk 等
            # 非标准目录，不能只扫描 Program Files。
            drive_roots.append(f'{drive}:\\')
            for sub in sub_dirs:
                drive_roots.append(f'{drive}:\\{sub}')
        skip_root_dirs = {
            'windows', '$recycle.bin', 'system volume information',
            'recovery', 'perflogs', 'config.msi', 'msocache',
            'node_modules', '.git', '__pycache__', 'site-packages',
            'venv', '.venv',
        }
        for base in drive_roots:
            if not os.path.isdir(base):
                continue
            is_drive_root = (
                len(base) <= 3 and len(base) >= 2 and base[1:2] == ':'
            )
            max_depth = 3 if is_drive_root else 4
            walked = 0
            try:
                for root, dirs, files in os.walk(base):
                    walk = root[len(base):]
                    depth = walk.count(os.sep)
                    if is_drive_root:
                        dirs[:] = [
                            name for name in dirs
                            if name.lower() not in skip_root_dirs
                        ]
                    if depth >= max_depth:
                        dirs[:] = []
                    if 'javaw.exe' in files:
                        add_candidate(os.path.join(root, 'javaw.exe'))
                    elif 'java.exe' in files:
                        add_candidate(os.path.join(root, 'java.exe'))
                    walked += 1
                    if walked % 32 == 0:
                        # 全盘查找时定期让出 GIL，避免后台扫描拖慢界面。
                        time.sleep(0)
            except OSError:
                continue
        # 3) 启动器自带/官方自动下载的运行时
        try:
            runtime_dir = Path(self.config.get_mc_dir()) / 'runtime'
            if runtime_dir.is_dir():
                for exe_name in ('java.exe', 'javaw.exe'):
                    for exe in runtime_dir.rglob(exe_name):
                        add_candidate(str(exe))
        except Exception:
            pass
        try:
            from core.paths import scl_dir
            launcher_runtime = scl_dir() / 'runtime'
            if launcher_runtime.is_dir():
                for exe_name in ('java.exe', 'javaw.exe'):
                    for exe in launcher_runtime.rglob(exe_name):
                        add_candidate(str(exe))
        except Exception:
            pass
        return java_list

    @staticmethod
    def _fixed_drive_letters():
        '''返回本机可枚举的本地盘符（固定盘/可移动盘，跳过网络盘/光驱）。'''

        if sys.platform != 'win32':
            return []
        try:
            import ctypes
            bitmask = ctypes.windll.kernel32.GetLogicalDrives()
            drive_type = ctypes.windll.kernel32.GetDriveTypeW
            letters = []
            for i in range(26):
                if not (bitmask >> i) & 1:
                    continue
                letter = chr(ord('A') + i)
                # 2=可移动盘，3=固定盘，6=RAM 盘；跳过网络盘(4)/光驱(5)。
                if drive_type(f'{letter}:\\') in (2, 3, 6):
                    letters.append(letter)
            return letters
        except Exception:
            return []

    def _get_java_version(self, java_path):
        cached = self._cached_java_version(java_path)
        if cached is not None:
            return cached
        candidates = [str(java_path)]
        try:
            path_obj = Path(str(java_path))
            if path_obj.name.lower() == 'javaw.exe':
                console_java = path_obj.with_name('java.exe')
                if console_java.is_file():
                    candidates.append(str(console_java))
        except Exception:
            pass
        for candidate in candidates:
            try:
                result = subprocess.run(
                    [candidate, '-version'],
                    capture_output=True, text=True, timeout=2,
                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0,
                )
                output = result.stderr + result.stdout
                # 兼容 27、27-ea、17.0.9、1.8.0_402 等不同 JDK 版本格式。
                for line in output.splitlines():
                    if 'version' not in line.lower():
                        continue
                    match = re.search(r'version\s+"?([0-9][^"\s]*)', line, re.I)
                    if match:
                        return match.group(1)
                match2 = re.search(r'(?<![\d.])(\d+(?:\.\d+)*(?:[_-][0-9A-Za-z+._-]+)?)', output)
                if match2:
                    return match2.group(1)
            except Exception:
                continue
        return ''

    def register_java_path(self, java_path):
        '''把手动导入的 Java 加入当前会话的全局候选列表。'''

        global _SHARED_JAVA_LIST
        path = normalize_java_executable(str(java_path or '').strip())
        if (not path or not os.path.isfile(path)
                or Path(path).name.lower() != 'java.exe'):
            return self.peek_cached_java_list() or []
        try:
            key = os.path.normcase(os.path.abspath(path))
        except Exception:
            key = os.path.normcase(path)
        version = self._get_java_version(path) or '自定义'
        with _JAVA_LIST_LOCK:
            entries = list(_SHARED_JAVA_LIST or self._cached_java_list or [])
            if not any(os.path.normcase(os.path.abspath(str(p))) == key for _v, p in entries):
                entries.append((version, path))
            _SHARED_JAVA_LIST = entries
        self._cached_java_list = list(entries)
        return list(entries)

    def _cached_java_version(self, java_path):
        '''从已完成的 Java 扫描缓存里取版本，避免同步运行 java -version 卡界面。'''

        if not java_path:
            return None
        try:
            key = os.path.normcase(os.path.abspath(str(java_path)))
        except Exception:
            return None
        # 直接读取全局列表引用（CPython 原子），不能走加锁接口：
        # 扫描线程自身正是通过这里查询缓存，加锁会死锁
        shared = list(_SHARED_JAVA_LIST or [])
        for ver, path in shared:
            try:
                if os.path.normcase(os.path.abspath(str(path))) == key:
                    return str(ver)
            except Exception:
                continue
        return None

    @staticmethod
    def _parse_java_major(version_text) -> int | None:
        text = str(version_text or '').strip()
        if not text:
            return None
        # 支持 1.8 / 17.0.9 / 27-ea / 27+12 等格式。
        match = re.match(r'^(?:1\.)?(\d+)', text)
        if match:
            return int(match.group(1))
        match = re.search(r'(?:version\s*"?)(\d+)', text, re.I)
        return int(match.group(1)) if match else None

    @staticmethod
    def _java_arch_rank(java_path) -> int:
        '''0=64 位，1=未知，2=32 位；用于优先选择 64 位 Java。'''

        try:
            with open(java_path, 'rb') as fh:
                if fh.read(2) != b'MZ':
                    return 1
                fh.seek(60)
                offset = int.from_bytes(fh.read(4), 'little')
                fh.seek(offset)
                if fh.read(4) != b'PE\x00\x00':
                    return 1
                machine = int.from_bytes(fh.read(2), 'little')
            if machine in (34404, 43620):
                return 0
            if machine == 332:
                return 2
            return 1
        except OSError:
            return 1

    def _select_best_java(self, required_version, max_version=None):
        # 后台 Java 扫描完成后会更新全局共享列表；不能继续使用本实例的旧缓存，
        # 否则新装的 Java 要重启启动器才能被识别。
        fresh = self.peek_cached_java_list()
        if fresh is not None:
            self._cached_java_list = fresh
        elif self._cached_java_list is None:
            self._cached_java_list = self.get_cached_java_list()
        java_list = self._cached_java_list or []
        candidates = []
        for ver_str, path in java_list:
            path = normalize_java_executable(path)
            major = self._parse_java_major(ver_str)
            if major is None or major < required_version:
                continue
            if max_version is not None and major > max_version:
                continue
            candidates.append((major, self._java_arch_rank(path), 0 if str(path).lower().endswith('javaw.exe') else 1, ver_str, path))
        if not candidates:
            return (None, None)
        candidates.sort(key=(lambda x: (x[0], x[1], x[2])))
        return candidates[0][3], candidates[0][4]

    def _get_version_chain(self, final_id: str):
        '''读取实例及其 inheritsFrom 链，供基础版本/加载器/Java 元数据复用。'''

        version_root = Path(self.config.get_mc_dir()) / 'versions'
        chain = []
        current = final_id
        seen = set()
        while current and current not in seen and len(chain) < 10:
            seen.add(current)
            data = {}
            try:
                data = json.loads(
                    (version_root / current / f'{current}.json').read_text(
                        encoding='utf-8'
                    )
                )
            except (OSError, ValueError, TypeError):
                data = {}
            chain.append((current, data if isinstance(data, dict) else {}))
            parent = data.get('inheritsFrom') if isinstance(data, dict) else ''
            if not parent:
                break
            current = parent
        return chain

    def _get_base_mc_version(self, final_id: str) -> str:
        '''取得用于查询 Java 要求的原版 MC 版本号。'''

        version_root = Path(self.config.get_mc_dir()) / 'versions'
        try:
            pack = json.loads(
                (version_root / final_id / 'pmgl_pack.json').read_text(
                    encoding='utf-8'
                )
            )
            base = str(pack.get('mc_version') or '').strip()
            if base:
                return base
        except (OSError, ValueError, TypeError):
            pass
        chain = self._get_version_chain(final_id)
        if chain:
            base = str(chain[-1][0] or '').strip()
            if re.match('^\\d+\\.\\d+', base):
                return base
        return final_id

    def _get_java_context(self, final_id: str) -> dict:
        '''汇总 MC 基础版本、加载器、OptiFine、releaseTime 与 JSON Java 要求。'''

        version_root = Path(self.config.get_mc_dir()) / 'versions'
        version_dir = version_root / final_id
        pack_data = {}
        try:
            pack_data = json.loads(
                (version_dir / 'pmgl_pack.json').read_text(encoding='utf-8')
            )
            if not isinstance(pack_data, dict):
                pack_data = {}
        except (OSError, ValueError, TypeError):
            pack_data = {}
        chain = self._get_version_chain(final_id)
        data = chain[0][1] if chain else {}
        base = str(pack_data.get('mc_version') or '').strip()
        if not base:
            for name, entry in reversed(chain):
                if re.match(r'^\d+\.\d+', str(name or '')):
                    base = str(name)
                    break
        base = base or final_id
        try:
            from core.version import detect_version_loader
            loader = detect_version_loader(
                final_id, data, version_dir, pack_data=pack_data
            )
        except Exception:
            loader = str(pack_data.get('loader') or '').lower()
        loader = str(loader or '').lower()
        loader_version = str(
            pack_data.get('loader_version')
            or pack_data.get('loaderVersion')
            or ''
        ).strip()

        blob = ' '.join(
            json.dumps(entry, ensure_ascii=False).lower()
            for _name, entry in chain
        )
        if not loader_version:
            patterns = {
                'forge': (
                    r'(?:minecraftforge:forge|net\.minecraftforge:forge):'
                    r'([^:@,\s"\']+)'
                ),
                'neoforge': (
                    r'(?:neoforged:neoforge|net\.neoforged:neoforge):'
                    r'([^:@,\s"\']+)'
                ),
                'fabric': (
                    r'(?:fabric-loader|net\.fabricmc:fabric-loader):'
                    r'([^:@,\s"\']+)'
                ),
                'quilt': (
                    r'(?:quilt-loader|org\.quiltmc:quilt-loader):'
                    r'([^:@,\s"\']+)'
                ),
            }
            pattern = patterns.get(loader)
            if pattern:
                match = re.search(pattern, blob, re.I)
                if match:
                    loader_version = match.group(1)
        if loader == 'forge' and loader_version.startswith(base + '-'):
            loader_version = loader_version[len(base) + 1:]
        has_optifine = bool(
            loader == 'optifine'
            or pack_data.get('optifine')
            or pack_data.get('has_optifine')
            or 'optifine' in blob
        )
        java_major = 0
        for _name, entry in chain:
            try:
                value = int(
                    (entry.get('javaVersion') or {}).get('majorVersion') or 0
                )
            except (TypeError, ValueError):
                value = 0
            java_major = max(java_major, value)
        release_time = ''
        for _name, entry in chain:
            release_time = str(entry.get('releaseTime') or '').strip()
            if release_time:
                break
        return {
            'base': base,
            'loader': loader,
            'loader_version': loader_version,
            'has_optifine': has_optifine,
            'release_time': release_time,
            'java_major': java_major or None,
        }

    def _get_java_bounds(self, final_id: str, required: int):
        '''返回 (最低主版本, 最高主版本或 None, 是否有明确上限)。'''

        from core.java_requirements import java_requirement_bounds
        context = self._get_java_context(final_id)
        bounds = java_requirement_bounds(
            context['base'],
            loader=context['loader'],
            loader_version=context['loader_version'],
            release_time=context['release_time'],
            has_optifine=context['has_optifine'],
            java_major=context['java_major'],
        )
        if bounds:
            low, high = int(bounds[0]), bounds[1]
            if high is None:
                return low, None, False
            return low, int(high), True
        return int(required), None, False

    def preflight_java(self, version_id: str) -> dict:
        '''启动前检查 Java，不修改任何设置，供主线程弹窗使用。'''

        mc_dir = self.config.get_mc_dir()
        actual_id, _version_dir = self._resolve_version_id(version_id, mc_dir)
        final_id = actual_id or version_id
        required = self._get_required_java_version(final_id)
        min_major, max_major, has_max = self._get_java_bounds(final_id, required)
        auto_max = max_major if has_max else None
        version_settings = self.get_version_settings(version_id)
        candidates = [version_settings.get('java_path', ''), self.config.get('java_path', '')]
        selected_path = ''
        selected_major = None
        for candidate in candidates:
            candidate = str(candidate or '').strip()
            if not candidate or not os.path.isfile(candidate):
                continue
            major = self._parse_java_major(self._get_java_version(candidate))
            if major is None:
                continue
            selected_path = candidate
            selected_major = major
        def auto_choice():
            version_text, path = self._select_best_java(required, auto_max)
            major = self._parse_java_major(version_text)
            return version_text, path, major

        result = {'version_id': version_id, 'final_id': final_id, 'required': required, 'min_major': min_major, 'max_major': max_major, 'has_max': has_max, 'selected_path': selected_path, 'selected_major': selected_major, 'auto_path': '', 'auto_major': None, 'using_auto': False}
        if selected_major is not None:
            too_low = selected_major < min_major
            too_high = bool(has_max and selected_major > max_major)
            if too_low or too_high:
                auto_version, auto_path, auto_major = auto_choice()
                result.update({'status': 'mismatch', 'auto_path': auto_path, 'auto_major': auto_major, 'auto_version': auto_version})
                return result
            result['status'] = 'ok'
            return result
        auto_version, auto_path, auto_major = auto_choice()
        if auto_path:
            result.update({'status': 'ok', 'selected_path': auto_path, 'selected_major': auto_major, 'auto_path': auto_path, 'auto_major': auto_major, 'auto_version': auto_version, 'using_auto': True})
            return result
        result['status'] = 'missing'
        return result

    def apply_auto_java(self, version_id: str, java_path: str) -> bool:
        if not java_path or not os.path.isfile(java_path):
            return False
        version_settings = dict(self.get_version_settings(version_id) or {})
        version_settings['java_path'] = java_path
        self.save_version_settings(version_id, version_settings)
        return True

    def get_version_settings(self, version_id: str) -> dict:
        version_settings = self.config.get('version_settings', {})
        return version_settings.get(version_id, {})

    def get_pre_launch_command(self, version_id: str) -> str:
        settings = self.get_version_settings(version_id)
        value = settings.get('pre_launch_command')
        if value is None or value == '':
            value = self.config.get('pre_launch_command', '')
        return str(value or '').strip()

    def is_version_isolated(self, version_id: str) -> bool:
        settings = self.get_version_settings(version_id)
        if 'isolated' in settings:
            return bool(settings.get('isolated'))
        # 与 PCL/HMCL 互通：本地无显式设置时，读取外部启动器的隔离标记
        try:
            from core.interop import read_external_isolation
            version_dir = Path(self.config.get_mc_dir()) / 'versions' / version_id
            external = read_external_isolation(version_dir)
            if external is not None:
                return external
        except Exception:
            pass
        policy = str(self.config.get('default_isolation', 'off') or 'off').lower()
        if policy in ('', 'off', 'none'):
            return False
        if policy == 'all':
            return True
        version_dir = Path(self.config.get_mc_dir()) / 'versions' / version_id
        data = {}
        try:
            data = json.loads((version_dir / f'{version_id}.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            pass
        name = version_id.lower()
        is_modded = any((key in name for key in ('forge', 'fabric', 'neoforge', 'quilt', 'optifine'))) or (version_dir / 'pmgl_pack.json').exists()
        if not is_modded:
            try:
                blob = json.dumps(data, ensure_ascii=False).lower()
                is_modded = any((marker in blob for marker in ('fabric-loader', 'net.fabricmc', 'quilt-loader', 'org.quiltmc', 'minecraftforge', 'net.minecraftforge', 'bootstraplauncher', 'net.neoforged', 'neoforge', 'optifine')))
            except Exception:
                pass
        is_release = str(data.get('type', 'release')).lower() == 'release'
        if policy == 'modded':
            return is_modded
        if policy == 'non_release':
            return not is_release
        if policy == 'modded_non_release':
            return is_modded or not is_release
        return False

    def _migrate_legacy_isolated_dir(self, version_id: str):
        '''把旧版隔离目录 versions/<id>/game 的内容迁移到 versions/<id>。'''

        version_dir = Path(self.config.get_mc_dir()) / 'versions' / version_id
        legacy = version_dir / 'game'
        if not legacy.is_dir():
            return
        def merge(src: Path, dst: Path):
            if not dst.exists():
                try:
                    shutil.move(str(src), str(dst))
                    return
                except OSError:
                    pass
            if src.is_dir():
                if dst.is_dir():
                    for child in list(src.iterdir()):
                        merge(child, dst / child.name)
                    try:
                        src.rmdir()
                    except OSError:
                        pass

        for child in list(legacy.iterdir()):
            merge(child, version_dir / child.name)
        try:
            legacy.rmdir()
        except OSError:
            pass

    def get_game_dir(self, version_id: str) -> Path:
        '''获取版本实际使用的游戏目录（与启动参数保持一致）。'''

        mc_dir = Path(self.config.get_mc_dir())
        if not version_id:
            return mc_dir
        if self.is_version_isolated(version_id):
            self._migrate_legacy_isolated_dir(version_id)
            return mc_dir / 'versions' / version_id
        return mc_dir

    def get_mods_dir(self, version_id: str) -> Path:
        return self.get_game_dir(version_id) / 'mods'

    def get_resourcepacks_dir(self, version_id: str) -> Path:
        return self.get_game_dir(version_id) / 'resourcepacks'

    def get_shaderpacks_dir(self, version_id: str) -> Path:
        return self.get_game_dir(version_id) / 'shaderpacks'

    def get_saves_dir(self, version_id: str) -> Path:
        return self.get_game_dir(version_id) / 'saves'

    def save_version_settings(self, version_id: str, settings: dict):
        version_settings = self.config.get('version_settings', {})
        version_settings[version_id] = settings
        self.config.set('version_settings', version_settings)
        self.config.save()

    def _format_mem(self, mem_str):
        text = str(mem_str or '').strip().upper()
        match = re.match(r'^([\d.]+)([GMK]?)$', text)
        if not match:
            return '2G'
        value, unit = match.groups()
        try:
            amount = float(value)
        except (TypeError, ValueError):
            amount = 2.0
        if amount <= 0:
            return '2G'
        if unit == 'G':
            mb = amount * 1024
        elif unit == 'K':
            mb = amount / 1024
        elif unit == 'M' or not unit:
            mb = amount
        else:
            mb = amount
        if mb < 512:
            return '512M'
        mb = min(mb, 20 * 1024)
        gb = mb / 1024
        if gb == int(gb):
            return f'{int(gb)}G'
        return f'{int(round(mb))}M'

    def _resolve_version_id(self, version_id, mc_dir):
        versions_path = Path(mc_dir) / 'versions'
        if not versions_path.exists():
            return (None, None)
        target_dir = versions_path / version_id
        if target_dir.exists():
            if not self._fix_json(target_dir, version_id, mc_dir):
                return (None, None)
            return version_id, target_dir
        for item in versions_path.iterdir():
            if item.is_dir() and item.name.startswith(version_id):
                if not self._fix_json(item, item.name, mc_dir):
                    continue
                return item.name, item
        return (None, None)

    @staticmethod
    def _looks_like_version_json(data) -> bool:
        if not isinstance(data, dict):
            return False
        return any((key in data for key in ('libraries', 'mainClass', 'inheritsFrom', 'assetIndex', 'jar', 'clientVersion', 'downloads', 'minecraftArguments')))

    def _fix_json(self, version_dir, expected_id, mc_dir):
        if not version_dir.exists():
            return False
        expected_path = version_dir / f'{expected_id}.json'
        json_path = None
        data = None
        if expected_path.exists():
            try:
                candidate = json.loads(expected_path.read_text(encoding='utf-8'))
                if self._looks_like_version_json(candidate):
                    json_path = expected_path
                    data = candidate
            except (OSError, ValueError):
                pass
        if json_path is None:
            for candidate_path in version_dir.glob('*.json'):
                if candidate_path == expected_path:
                    continue
                try:
                    candidate = json.loads(candidate_path.read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    pass
                else:
                    if not self._looks_like_version_json(candidate):
                        continue
                    json_path = candidate_path
                    data = candidate
        if json_path is None or data is None:
            return False
        inherit_id = data.get('inheritsFrom')
        if inherit_id:
            inherit_dir = Path(mc_dir) / 'versions' / inherit_id
            if not inherit_dir.exists():
                logger.error(f'依赖原版目录 {inherit_id} 不存在，请检查安装是否完整。')
                return False
        try:
            if data.get('id') != expected_id:
                logger.info(f'修正 JSON id: {data.get("id")} -> {expected_id}')
                data['id'] = expected_id
                with open(json_path, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
            if json_path.name != expected_path.name:
                if expected_path.exists():
                    logger.error(f'版本 JSON 目标已存在且不是有效版本文件，已停止覆盖: {expected_path.name}')
                    return False
                logger.info(f'重命名 JSON: {json_path.name} -> {expected_path.name}')
                json_path.rename(expected_path)
            return True
        except Exception as e:
            logger.error(f'修正 JSON 失败: {e}')
            return False

    def _load_merged_version(self, version_id: str, mc_dir: str) -> dict:
        '''递归合并 inheritsFrom 链，Forge/整合包别名也能拿到原版库和参数。'''

        versions_dir = Path(mc_dir) / 'versions'
        chain = []
        current = version_id
        seen = set()
        while current and current not in seen and len(chain) < 10:
            seen.add(current)
            json_path = versions_dir / current / f'{current}.json'
            if not json_path.is_file():
                raise FileNotFoundError(f'缺少版本 JSON: {json_path}')
            data = json.loads(json_path.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                raise ValueError(f'版本 JSON 无效: {json_path}')
            chain.append((current, data))
            parent = str(data.get('inheritsFrom') or '')
            if not parent:
                break
            current = parent
        if not chain:
            raise FileNotFoundError(f'版本 {version_id} 不存在')
        merged = {}
        libraries = {}
        jvm_args = []
        game_args = []
        legacy_tokens = []
        for _dir_id, data in reversed(chain):
            for key, value in data.items():
                if key in ('libraries', 'arguments', 'minecraftArguments', 'inheritsFrom', 'id', 'jar', 'mainClass'):
                    continue
                merged[key] = value
            for lib in data.get('libraries') or []:
                if not (isinstance(lib, dict) and lib.get('name')):
                    continue
                if not _library_applies(lib):
                    continue
                name = str(lib['name'])
                parts = name.split('@', 1)[0].split(':')
                key = ':'.join(parts[:2])
                if len(parts) > 3:
                    key += ':' + parts[3]
                if key in libraries:
                    libraries.pop(key)
                libraries[key] = lib
            arguments = data.get('arguments')
            if isinstance(arguments, dict):
                jvm_args.extend(arguments.get('jvm') or [])
                game_args.extend(arguments.get('game') or [])
            if data.get('minecraftArguments'):
                # 链上各层的 legacy 参数拼接去重（父版本在前），
                # 避免 OptiFine 这类子版本覆盖掉 Forge 的 FMLTweaker 参数
                for token in str(data['minecraftArguments']).split():
                    if token not in legacy_tokens:
                        legacy_tokens.append(token)
            if data.get('mainClass'):
                merged['mainClass'] = data['mainClass']
            if data.get('jar'):
                merged['jar'] = data['jar']
        merged['id'] = version_id
        merged['libraries'] = list(libraries.values())
        if jvm_args or game_args:
            merged['arguments'] = {'jvm': jvm_args, 'game': game_args}
        if legacy_tokens:
            merged['minecraftArguments'] = ' '.join(legacy_tokens)
        if not merged.get('jar'):
            merged['jar'] = chain[-1][0]
        # classpath 上的客户端 jar 必须真实存在；
        # jar 指向缺失时沿继承链回退（老版 Forge 目录可能没有 jar）
        versions_dir = Path(mc_dir) / 'versions'
        jar_id = str(merged.get('jar') or '')
        if jar_id and not (versions_dir / jar_id / f'{jar_id}.jar').is_file():
            for dir_id, _data in reversed(chain):
                if (versions_dir / dir_id / f'{dir_id}.jar').is_file():
                    merged['jar'] = dir_id
                    break
        return merged

    def build_launch_command(self, version_id: str, prompt_java: bool=True, force_java_path: str='') -> tuple[list[str] | None, str]:
        if not version_id:
            return (None, '请先选择一个版本')
        mc_dir = self.config.get_mc_dir()
        actual_id, version_dir = self._resolve_version_id(version_id, mc_dir)
        if actual_id is None:
            return None, f'未找到有效的版本目录: {version_id}'
        final_id = actual_id
        version_settings = self.get_version_settings(version_id)
        version_java = str(version_settings.get('java_path', '') or '').strip()
        global_java = str(self.config.get('java_path', '') or '').strip()
        java_path = ''
        for candidate in version_java, global_java:
            candidate = normalize_java_executable(candidate)
            if candidate and os.path.isfile(candidate):
                java_path = candidate
                break
        required = self._get_required_java_version(final_id)
        min_java, max_java, has_max = self._get_java_bounds(final_id, required)
        forced = normalize_java_executable(str(force_java_path or '').strip())
        if forced and os.path.isfile(forced):
            java_path = forced
        elif java_path:
            configured_major = self._parse_java_major(self._get_java_version(java_path))
            if configured_major is not None and configured_major < min_java:
                logger.warning(f'版本 {final_id} 需要至少 Java {min_java}，但配置的 Java 是 {configured_major}，自动改用合适版本')
                java_path = ''
        if not java_path:
            best_ver, best_path = self._select_best_java(required, max_java if has_max else None)
            if best_path:
                java_path = normalize_java_executable(best_path)
                expected = (
                    f'Java {min_java} ~ {max_java}'
                    if has_max else f'Java {min_java} 或更高'
                )
                logger.info(
                    f'版本 {final_id} 预期 {expected}，已选择 Java {best_ver}'
                )
            else:
                if prompt_java:
                    from PySide6.QtWidgets import QMessageBox
                    range_text = f'Java {min_java} ~ {max_java}' if has_max else f'Java {required} 或更高版本'
                    reply = QMessageBox.question(None, 'Java 未找到', f'Minecraft {final_id} 需要 {range_text}，但系统中未找到。\n是否打开官方下载页面？', QMessageBox.Yes | QMessageBox.No)
                    if reply == QMessageBox.Yes:
                        import webbrowser
                        webbrowser.open(f'https://adoptium.net/temurin/releases/?version={min_java}')
                if has_max:
                    return None, f'未找到合适的 Java（需要 JAVA{min_java} ~ JAVA{max_java}）'
                return None, f'未找到合适的 Java（需要 JAVA{required} 或更高版本）'
        if not java_path:
            return (None, '未检测到 Java，请在设置中配置 Java 路径')
        java_ok, java_info = self.validate_java(java_path)
        if not java_ok:
            return None, f'Java 不可用：{java_info}'
        apply_high_performance_gpu_preference(
            java_path,
            enabled=bool(self.config.get('use_high_performance_gpu', True)),
        )
        login_mode = version_settings.get('login_mode', 'global')
        try:
            login_opts = self.auth.get_login_options(None if login_mode in ('', 'global') else login_mode)
        except Exception as exc:
            return None, str(exc)
        if login_opts.get('login_type') == 'offline' and not login_opts.get('username'):
            return (None, '请先在「账号设置」中填写离线昵称')
        mem_mode = str(version_settings.get('mem_mode') or 'global').lower()
        auto_memory = (
            mem_mode in ('', 'global')
            and str(self.config.get('mem_mode', 'auto')).lower() == 'auto'
        )
        if auto_memory:
            try:
                from core.memory import count_mods, recommended_ram_mb
                from ui.version_meta import detect_installed_loader
                loader = detect_installed_loader(self.config.get_mc_dir(), final_id)
                mod_count = count_mods(self.config.get_mc_dir(), final_id)
                auto_mb = recommended_ram_mb(self.config.get_mc_dir(), final_id, loader, mod_count)
                mem_max = f'{max(512, int(auto_mb))}M'
                logger.info(
                    f'PCL 动态内存分配: {mem_max}（版本 {final_id}，'
                    f'加载器 {loader or "原版"}，Mod 数量 {mod_count}）'
                )
            except Exception as exc:
                logger.warning(f'动态内存分配失败，回退配置值: {exc}')
                auto_memory = False
                mem_max = self._format_mem(version_settings.get('memory_max') or self.config.get('memory_max', '4G'))
        else:
            mem_max = self._format_mem(version_settings.get('memory_max') or self.config.get('memory_max', '4G'))
        mem_min = self._format_mem(version_settings.get('memory_min') or self.config.get('memory_min', '512M'))

        max_mb = int(parse_mem_to_mb(mem_max))
        min_mb = int(parse_mem_to_mb(mem_min))
        # 过大的 Xmx 会挤压系统内存并让超大堆的 GC 停顿更明显。
        try:
            from core.memory import safe_memory_limit_mb
            safe_mb = int(round(safe_memory_limit_mb()))
            if max_mb > safe_mb:
                logger.warning(
                    f'内存分配 {max_mb}M 超过稳定上限，已限制为 {safe_mb}M'
                )
                max_mb = safe_mb
                mem_max = f'{safe_mb}M'
        except Exception:
            pass
        if min_mb > max_mb:
            logger.warning(f'最小内存 {min_mb}M > 最大内存 {max_mb}M，自动调整')
            min_mb = max_mb
            mem_min = f'{min_mb}M'
            if not auto_memory:
                version_settings['memory_max'] = f'{max_mb}M'
                version_settings['memory_min'] = f'{min_mb}M'
                self.save_version_settings(version_id, version_settings)
        # -Xms 严格跟随用户设置的最小内存，不再自动取最大值的一半。
        initial_mb = max(1, min(int(min_mb), int(max_mb)))
        max_mb = int(round(max_mb))
        initial_mb = int(round(initial_mb))
        logger.info(f'内存参数: -Xmx{max_mb}m -Xms{initial_mb}m')
        jvm_args = [f'-Xmx{max_mb}m', f'-Xms{initial_mb}m']
        from core.jvm import (DEFAULT_JVM_ARGS, gc_arguments, split_arguments)
        def advanced(key, default=None):
            value = version_settings.get(key)
            if value is None or value == '':
                value = self.config.get(key, default)
            return value

        jvm_text = str(advanced('jvm_args', DEFAULT_JVM_ARGS) or '').strip()
        if jvm_text:
            jvm_args.extend(split_arguments(jvm_text))
        gc_key = str(advanced('memory_gc', 'auto') or 'auto')
        if gc_key.strip().lower() != 'none':
            # 清理用户参数里已有的 GC 冲突项；保留 Xmx/Xms 和其它自定义参数。
            gc_pattern = re.compile(
                r'^-XX:[+-]?(?:Use\w+GC|ZGenerational|UseCompactObjectHeaders|'
                r'G1\w+Percent|G1\w+Size|(?:Max|Min)(?:GCPauseMillis|HeapFreeRatio))'
            )
            jvm_args = [arg for arg in jvm_args if not gc_pattern.match(str(arg))]
        try:
            java_major = self._parse_java_major(self._get_java_version(java_path))
        except Exception:
            java_major = None
        gc_args = gc_arguments(gc_key, java_major)
        if gc_args:
            logger.info(f'GC 参数（Java {java_major or "未知"}）: ' + ' '.join(gc_args))
        jvm_args.extend(gc_args)
        # 不再强制 allowSoftwareOpenGL=false：该参数会在部分驱动/远程桌面
        # 环境下直接导致 GLFW 65542，且并不能真正切换到高性能显卡。
        login_type = login_opts.get('login_type', 'offline')
        if login_type == 'thirdparty':
            try:
                agent = self.auth.ensure_authlib_injector()
                api = login_opts.get('authlib_api') or ''
                if not api:
                    return (None, '第三方账号缺少认证服务器地址，请重新登录')
                jvm_args.append(f'-javaagent:{agent}={api}')
                logger.info(f'已启用第三方登录: {api}')
            except Exception as exc:
                return None, f'第三方登录需要 authlib-injector：{exc}'
        elif login_type == 'offline':
            skin_settings = self.config.get('offline_skin', {}) or {}
            skin_mode = skin_settings.get('mode', 'random')
            if skin_mode not in ('', 'none', None):
                try:
                    from core.skin import SkinManager
                    skin = SkinManager().prepare_offline_skin(login_opts.get('username', ''), login_opts.get('uuid', ''))
                    if skin:
                        agent = self.auth.ensure_authlib_injector()
                        jvm_args.append(f'-javaagent:{agent}={skin["api"]}')
                        logger.info(f'已启用离线皮肤: {skin.get("skin")} ({skin.get("model")})')
                except Exception as exc:
                    logger.warning(f'离线皮肤启用失败，将使用默认皮肤: {exc}')
        raw_title_template = version_settings.get('window_title', '').strip()
        if not raw_title_template:
            raw_title_template = self.config.get('game_window_title', '').strip()
        static_ctx = {'{version}': final_id, '{username}': login_opts.get('username', 'Steve'), '{ram}': mem_max, '{launcher_name}': self.LAUNCHER_NAME, '{launcher_version}': self.LAUNCHER_VERSION}
        if raw_title_template:
            final_window_title = parse_placeholder(raw_title_template, static_ctx)
            jvm_args.append(f'-Dpcl.window.title={final_window_title}')
            logger.info(f'解析后自定义标题: {final_window_title}')
        else:
            final_window_title = ''
        self.last_window_title = final_window_title
        extra_args = []
        options = {**login_opts, 'jvmArguments': jvm_args, 'executablePath': java_path, 'launcherName': self.LAUNCHER_NAME, 'launcherVersion': self.LAUNCHER_VERSION, 'extraArguments': extra_args}
        try:
            from minecraft_launcher_lib.command import (get_arguments, get_arguments_string, get_libraries)
            merged = self._load_merged_version(final_id, mc_dir)
            options['nativesDirectory'] = str(Path(mc_dir) / 'versions' / final_id / 'natives')
            options['gameDirectory'] = str(self.get_game_dir(final_id))
            classpath = _existing_classpath(get_libraries(merged, mc_dir))
            if not classpath.strip():
                return (
                    None,
                    '版本依赖库/客户端 JAR 缺失，无法生成有效 classpath；'
                    '请先运行游戏修复或重新安装该版本',
                )
            command = [java_path] + jvm_args
            arguments = merged.get('arguments') if isinstance(merged.get('arguments'), dict) else {}
            main_class = str(merged.get('mainClass') or '')
            if not main_class:
                return None, f'版本 {final_id} 缺少 mainClass'
            bootstrap = main_class == 'cpw.mods.bootstraplauncher.BootstrapLauncher'
            if bootstrap:
                game_jar_id = str(merged.get('jar') or '')
                if game_jar_id:
                    game_jar = Path(mc_dir) / 'versions' / game_jar_id / f'{game_jar_id}.jar'
                    game_jar_key = os.path.normcase(str(game_jar))
                    entries = [entry for entry in classpath.split(os.pathsep) if entry if os.path.normcase(entry) != game_jar_key]
                    classpath = os.pathsep.join(entries)
            if arguments.get('jvm'):
                jvm_from_json = get_arguments(arguments['jvm'], merged, mc_dir, options, classpath)
                if bootstrap:
                    cleaned = []
                    skip_classpath = False
                    for arg in jvm_from_json:
                        if skip_classpath:
                            skip_classpath = False
                            continue
                        if arg == '-cp':
                            skip_classpath = True
                            continue
                        cleaned.append(arg)
                    command.extend(cleaned)
                    command.append(f'-DlegacyClassPath={classpath}')
                else:
                    command.extend(jvm_from_json)
            else:
                command.append(f'-Djava.library.path={options["nativesDirectory"]}')
                if bootstrap:
                    command.append(f'-DlegacyClassPath={classpath}')
                else:
                    command.extend(['-cp', classpath])
            command.append(main_class)
            if merged.get('minecraftArguments'):
                command.extend(get_arguments_string(merged, mc_dir, options, classpath))
            else:
                command.extend(get_arguments(arguments.get('game') or [], merged, mc_dir, options, classpath))
            try:
                force_chinese = bool(self.config.get('auto_set_chinese', True))
            except Exception:
                force_chinese = True
            if force_chinese:
                try:
                    lang_code = chinese_lang_code(
                        self._get_base_mc_version(final_id)
                    )
                except Exception:
                    lang_code = 'zh_cn'
                lang_fixed = False
                for i, arg in enumerate(command):
                    if arg == '--lang' and i + 1 < len(command):
                        command[i + 1] = lang_code
                        lang_fixed = True
                        break
                if not lang_fixed:
                    for i, arg in enumerate(command):
                        if arg == '--username' and i + 1 < len(command):
                            command.insert(i + 2, '--lang')
                            command.insert(i + 3, lang_code)
                            break
            if self.is_version_isolated(final_id):
                self._migrate_legacy_isolated_dir(final_id)
                isolated_dir = Path(mc_dir) / 'versions' / final_id
                isolated_dir.mkdir(parents=True, exist_ok=True)
                found = False
                for i, arg in enumerate(command):
                    if arg == '--gameDir':
                        if i + 1 < len(command):
                            command[i + 1] = str(isolated_dir)
                        found = True
                        break
                if not found:
                    command.append('--gameDir')
                    command.append(str(isolated_dir))
            filtered_command = []
            skip_next = False
            for arg in command:
                if arg.startswith('--sun-misc-unsafe-memory-access='):
                    continue
                if arg == '--sun-misc-unsafe-memory-access':
                    skip_next = True
                    continue
                if skip_next:
                    skip_next = False
                    continue
                filtered_command.append(arg)
            command = filtered_command
            game_args = split_arguments(str(advanced('game_args', '') or ''))
            if game_args:
                command.extend(game_args)
            window_mode = str(self.config.get('game_window_size', 'default') or 'default')
            if window_mode != 'default':
                cleaned = []
                skip = False
                for arg in command:
                    if skip:
                        skip = False
                        continue
                    if arg in ('--width', '--height'):
                        skip = True
                        continue
                    if arg == '--fullscreen':
                        continue
                    cleaned.append(arg)
                command = cleaned
                if window_mode == 'fullscreen':
                    command.append('--fullscreen')
                else:
                    win_size = None
                    if window_mode == 'launcher':
                        win_size = int(self.config.get('launcher_window_width', 1152) or 1152), int(self.config.get('launcher_window_height', 648) or 648)
                    elif window_mode == 'custom':
                        win_size = int(self.config.get('game_window_width', 854) or 854), int(self.config.get('game_window_height', 480) or 480)
                    elif window_mode == 'maximized':
                        win_size = _screen_size()
                    if win_size:
                        command.extend(['--width', str(max(320, win_size[0])), '--height', str(max(240, win_size[1]))])
            auto_server = str(
                version_settings.get('auto_server')
                or login_opts.get('auto_server')
                or ''
            ).strip()
            if auto_server:
                host = auto_server
                port = ''
                if ':' in auto_server:
                    host, port = auto_server.rsplit(':', 1)
                command.extend(['--server', host])
                if port.isdigit():
                    command.extend(['--port', port])
            return command, ''
        except Exception as e:
            return None, f'构造启动命令失败：{str(e)}'

    def build_launch_script(self, version_id: str) -> tuple[str, str]:
        '''生成 PCL 风格的可双击启动脚本。

        使用完整 Java 命令行，不再二次启动启动器；脚本本身包含当前账号
        的登录令牌，和 PCL 导出的脚本一样应视为私密文件。
        '''

        command, err = self.build_launch_command(
            version_id, prompt_java=False
        )
        if not command:
            return '', err
        game_dir = self.get_game_dir(version_id)
        try:
            game_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        lines = _serialize_batch_command(command, version_id, game_dir)
        newline = chr(13) + chr(10)
        content = newline.join(lines) + newline
        return content, ''

    def pre_launch_check(self, version_id: str) -> tuple[bool, str]:
        mc_dir = self.config.get_mc_dir()
        ok, msg = self.config.validate_mc_dir(mc_dir)
        if not ok:
            return False, msg
        if not version_id:
            return (False, '请选择游戏版本')
        actual_id, version_dir = self._resolve_version_id(version_id, mc_dir)
        if actual_id is None:
            return False, f'版本 {version_id} 未安装'
        version_settings = self.get_version_settings(version_id)
        java_path = str(version_settings.get('java_path') or '').strip() or str(self.config.get('java_path') or '').strip()
        java_path = normalize_java_executable(java_path)
        if not java_path:
            required = self._get_required_java_version(actual_id)
            _min_java, max_java, has_max = self._get_java_bounds(actual_id, required)
            best_ver, best_path = self._select_best_java(required, max_java if has_max else None)
            if not best_path:
                return False, f'未找到满足要求的 Java (需要 >= {required})'
            return (True, '')
        if not os.path.isfile(java_path):
            return (False, 'Java 路径无效')
        return (True, '')


def _screen_size() -> tuple:
    try:
        if sys.platform == 'win32':
            import ctypes
            user32 = ctypes.windll.user32
            return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
        return (1280, 720)
    except Exception:
        return (1280, 720)

def set_process_priority(pid: int, level: str) -> bool:
    '''设置游戏进程优先级（Windows）。'''

    if sys.platform != 'win32' or not pid:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        PROCESS_SET_INFORMATION = 512
        handle = kernel32.OpenProcess(PROCESS_SET_INFORMATION, False, int(pid))
        if not handle:
            return False
        classes = {'high': 128, 'normal': 32, 'low': 64}
        try:
            return bool(kernel32.SetPriorityClass(handle, classes.get(level, 32)))
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        return False

def _process_tree_pids(pid: int) -> set:
    '''返回进程自身及所有子进程 PID。Java 8 的 Oracle 启动器会再开子进程，窗口属于子进程。'''

    if not pid:
        return set()
    pids = {int(pid)}
    if sys.platform != 'win32':
        return pids
    try:
        import ctypes
        from ctypes import wintypes

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [
                ('dwSize', wintypes.DWORD),
                ('cntUsage', wintypes.DWORD),
                ('th32ProcessID', wintypes.DWORD),
                ('th32DefaultHeapID', ctypes.c_void_p),
                ('th32ModuleID', wintypes.DWORD),
                ('cntThreads', wintypes.DWORD),
                ('th32ParentProcessID', wintypes.DWORD),
                ('pcPriClassBase', ctypes.c_long),
                ('dwFlags', wintypes.DWORD),
                ('szExeFile', wintypes.WCHAR * 260),
            ]

        kernel32 = ctypes.windll.kernel32
        TH32CS_SNAPPROCESS = 0x00000002
        INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
        snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snapshot or snapshot == INVALID_HANDLE_VALUE:
            return pids
        children = {}
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(entry)
            ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
            while ok:
                children.setdefault(int(entry.th32ParentProcessID), []).append(int(entry.th32ProcessID))
                ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snapshot)
        stack = [int(pid)]
        while stack:
            parent = stack.pop()
            for child in children.get(parent, ()):
                if child not in pids:
                    pids.add(child)
                    stack.append(child)
    except Exception:
        pass
    return pids


_GAME_WINDOW_CLASSES = ('lwjgl', 'glfw30', 'glfw', 'sunawtframe', 'minecraft', 'sdl_app')
_BLOCKED_WINDOW_CLASSES = ('ime', 'msctfime ui', 'nvoglpbuffer', 'tooltips_class32')
_GAME_TITLE_HINTS = ('minecraft', 'forge', 'fabric', 'neoforge', 'quilt', 'spark craft')


def _process_windows(pid: int) -> list[dict]:
    '''枚举进程树的所有顶层窗口（包含隐藏/最小化窗口）。'''

    if sys.platform != 'win32' or not pid:
        return []
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        pids = _process_tree_pids(pid)
        windows = []
        EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def callback(hwnd, _lparam):
            proc_id = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_id))
            if proc_id.value not in pids:
                return True
            rect = wintypes.RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            class_buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, class_buf, 256)
            title_len = user32.GetWindowTextLengthW(hwnd)
            title_buf = ctypes.create_unicode_buffer(title_len + 2)
            user32.GetWindowTextW(hwnd, title_buf, title_len + 2)
            windows.append({
                'hwnd': int(hwnd),
                'pid': int(proc_id.value),
                'visible': bool(user32.IsWindowVisible(hwnd)),
                'iconic': bool(user32.IsIconic(hwnd)),
                'class_name': (class_buf.value or '').strip().lower(),
                'title': title_buf.value or '',
                'width': rect.right - rect.left,
                'height': rect.bottom - rect.top,
            })
            return True

        user32.EnumWindows(EnumProc(callback), 0)
        return windows
    except Exception:
        return []


def _window_looks_like_game(window: dict) -> bool:
    '''过滤掉 IME、OpenGL 辅助窗口等，避免把隐藏工具窗口当成游戏窗口。'''

    width = int(window.get('width') or 0)
    height = int(window.get('height') or 0)
    if width < 200 or height < 120:
        return False
    title = str(window.get('title') or '').strip().lower()
    class_name = str(window.get('class_name') or '').strip().lower()
    if not title and class_name not in _GAME_WINDOW_CLASSES:
        return False
    if 'hidden utility window' in title:
        return False
    if class_name in _BLOCKED_WINDOW_CLASSES:
        return False
    if class_name in _GAME_WINDOW_CLASSES:
        return True
    if any(hint in title for hint in _GAME_TITLE_HINTS):
        return True
    # Java 的报错/崩溃弹窗也可能是隐藏的，需要拉出来让用户看到。
    if class_name in ('sunawtdialog', '#32770') and any(
        hint in title for hint in ('java', 'minecraft', 'error', '错误')
    ):
        return True
    return False


def _game_window_handle(pid: int):
    """按进程树查找可见游戏窗口；兼容 Java 启动代理子进程和低版本无标题 LWJGL 窗口。"""

    best = None
    for window in _process_windows(pid):
        if not window.get('visible') or window.get('iconic'):
            continue
        if not _window_looks_like_game(window):
            continue
        if best is None or window['width'] * window['height'] > best['width'] * best['height']:
            best = window
    return int(best['hwnd']) if best else 0


def _reveal_hidden_game_window(pid: int) -> int:
    '''如果游戏窗口被隐藏/最小化，恢复到桌面并置前；返回可见窗口句柄。'''

    if sys.platform != 'win32' or not pid:
        return 0
    try:
        import ctypes
        user32 = ctypes.windll.user32
        SW_SHOW = 5
        SW_RESTORE = 9
        candidates = [
            window for window in _process_windows(pid)
            if _window_looks_like_game(window)
            and (not window.get('visible') or window.get('iconic'))
        ]
        candidates.sort(key=lambda item: item['width'] * item['height'], reverse=True)
        for window in candidates:
            hwnd = window['hwnd']
            user32.ShowWindow(hwnd, SW_RESTORE if window.get('iconic') else SW_SHOW)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
            if user32.IsWindowVisible(hwnd):
                logger.info(f'检测到隐藏的游戏窗口并已恢复: hwnd={hwnd}')
                return int(hwnd)
    except Exception as exc:
        logger.debug(f'恢复隐藏游戏窗口失败: {exc}')
    return 0


def _activate_game_window(pid: int) -> bool:
    '''把已经出现的游戏窗口提到前台，避免窗口被启动器/其他程序遮住。'''

    hwnd = _game_window_handle(pid)
    if not hwnd:
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _center_game_window(pid: int, move: bool=True):
    """查找并居中游戏窗口；兼容低版本无标题窗口。"""

    if sys.platform != 'win32' or not pid:
        return False, None
    try:
        import ctypes
        from ctypes import wintypes
        hwnd = _game_window_handle(pid)
        if not hwnd:
            return False, None
        user32 = ctypes.windll.user32
        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return False, None
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        if width <= 0 or height <= 0:
            return False, None
        screen_w = user32.GetSystemMetrics(0)
        screen_h = user32.GetSystemMetrics(1)
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 2)
        if move:
            SWP_NOSIZE = 0x0001
            SWP_NOZORDER = 0x0004
            user32.SetWindowPos(hwnd, 0, x, y, 0, 0, SWP_NOSIZE | SWP_NOZORDER)
        return True, (x, y, width, height)
    except Exception:
        return False, None


def _set_window_title_for_pid(pid: int, title: str) -> bool:
    """Windows 下按进程 ID 修改游戏窗口标题；低版本窗口也适用。"""

    if sys.platform != 'win32' or not title:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        hwnd = _game_window_handle(pid)
        if not hwnd:
            return False
        user32 = ctypes.windll.user32
        user32.SetWindowTextW(hwnd, str(title))
        return True
    except Exception:
        return False


_FATAL_GRAPHICS_MARKERS = (
    'glfw error 65542',
    'wgl: the driver does not appear to support opengl',
    'pixel format not accelerated',
    'could not initialize glfw',
    'failed to create window:',
    'opengl is not supported',
    'no supported graphics backend was found',
    'driver does not support opengl',
    'failed to create backend opengl',
    'failed to create backend vulkan',
    'failed to find graphics adapters',
    'no context is current',
    'device missing capabilities',
)


def graphics_adapter_names():
    '''返回 Windows 显示适配器名称，用于启动失败提示。'''

    if platform.system() != 'Windows':
        return []
    try:
        import ctypes
        from ctypes import wintypes
        class DISPLAY_DEVICEW(ctypes.Structure):
            _fields_ = [
                ('cb', wintypes.DWORD),
                ('DeviceName', wintypes.WCHAR * 32),
                ('DeviceString', wintypes.WCHAR * 128),
                ('StateFlags', wintypes.DWORD),
                ('DeviceID', wintypes.WCHAR * 128),
                ('DeviceKey', wintypes.WCHAR * 128),
            ]
        user32 = ctypes.windll.user32
        result = []
        index = 0
        while index < 16:
            device = DISPLAY_DEVICEW()
            device.cb = ctypes.sizeof(device)
            if not user32.EnumDisplayDevicesW(None, index, ctypes.byref(device), 0):
                break
            name = str(device.DeviceString or '').strip()
            if name and name not in result:
                result.append(name)
            index += 1
        return result
    except Exception:
        return []


def graphics_preflight_message():
    '''启动前的轻量显卡预检；只拦截明确不可用的基础显示适配器。'''

    if platform.system() != 'Windows':
        return ''
    adapters = graphics_adapter_names()
    if not adapters:
        return (
            '未能读取到显示适配器信息。请确认显卡驱动已安装；'
            '如果游戏仍无法创建 OpenGL/Vulkan 窗口，请更新驱动后重试。'
        )
    if all('microsoft basic display' in name.lower() for name in adapters):
        return (
            '检测到当前只使用 Microsoft Basic Display Adapter，'
            '没有可用的显卡驱动。请安装显卡厂商驱动并重启后再启动游戏。'
        )
    return ''


def fatal_launch_message(text) -> str:
    '''识别无法创建 OpenGL/Vulkan 窗口的致命日志；返回可执行提示。'''

    lowered = str(text or '').lower()
    if not any(marker in lowered for marker in _FATAL_GRAPHICS_MARKERS):
        return ''
    adapters = graphics_adapter_names()
    adapter_text = '、'.join(adapters[:3]) if adapters else '未检测到显示适配器'
    lines = [
        '游戏无法创建 OpenGL/Vulkan 窗口（GLFW 65542）。',
        '',
        f'检测到的显卡：{adapter_text}',
        '',
        '当前显卡/驱动没有提供游戏需要的图形能力，这不是启动器可以直接修复的问题。',
        '请依次尝试：',
        '1. 更新显卡驱动，并重启电脑；',
        '2. 在 Windows「设置 → 系统 → 显示 → 图形」中把对应的 java.exe 设为「高性能」；',
        '3. 如果正在使用远程桌面或虚拟机，请改用本机显示器和显卡后重试；',
        '4. Radeon 520 等较老显卡若驱动无法支持游戏要求的 OpenGL/Vulkan 版本，请更换显卡或使用兼容的 Minecraft 版本。',
    ]
    return chr(10).join(lines)



def build_command(version_id: str, *args, **kwargs):
    '''模块级启动命令入口，方便热补丁替换 core.launch:build_command。'''
    return LaunchManager().build_launch_command(version_id, *args, **kwargs)


class LaunchWorker(QThread):
    launch_success = Signal()
    window_ready = Signal()
    window_missing = Signal()
    launch_error = Signal(str)
    launch_fatal = Signal(str)
    process_exited = Signal(int)
    output_received = Signal(str)
    NO_WINDOW_WARN_SECONDS = 120.0
    GRAPHICS_WINDOW_STABLE_SECONDS = 5.0

    def __init__(self, command: list[str], mc_dir: str, pre_launch_command: str='', window_title: str=''):
        super().__init__()
        self.command = command
        self.mc_dir = mc_dir
        self.pre_launch_command = (pre_launch_command or '').strip()
        self.window_title = (window_title or '').strip()
        self._process = None
        self.version_id = None
        self._stop_flag = False
        self._stop_lock = threading.Lock()
        self._exited_emitted = False
        self._window_ready_emitted = False
        self._window_missing_emitted = False
        self._fatal_emitted = False
        self._graphics_error_seen = False
        self._graphics_error_message = ''
        self._graphics_error_time = 0.0
        self._watch_done = threading.Event()
        for i, arg in enumerate(command):
            if arg == '--version' and i + 1 < len(command):
                self.version_id = command[i + 1]
                break

    def _working_directory(self):
        '''以 --gameDir 为工作目录启动，保证 Forge 的相对 mods 路径可用。'''

        for index, arg in enumerate(self.command):
            if arg == '--gameDir' and index + 1 < len(self.command):
                game_dir = self.command[index + 1]
                try:
                    if Path(game_dir).is_dir():
                        return game_dir
                except OSError:
                    pass
                break
        return self.mc_dir

    def _ensure_chinese_options(self):
        config = ConfigManager()
        if not config.get('auto_set_chinese', True):
            return
        if not self.version_id:
            logger.warning('无法获取版本 ID，跳过自动设置中文')
            return
        launch_mgr = LaunchManager()
        try:
            lang_code = chinese_lang_code(
                launch_mgr._get_base_mc_version(self.version_id)
            )
        except Exception:
            lang_code = 'zh_cn'
        game_dir = None
        for i, arg in enumerate(self.command):
            if arg == '--gameDir' and i + 1 < len(self.command):
                game_dir = self.command[i + 1]
                break
        if not game_dir:
            if LaunchManager().is_version_isolated(self.version_id):
                game_dir = str(Path(self.mc_dir) / 'versions' / self.version_id)
            else:
                game_dir = self.mc_dir
        options_path = Path(game_dir) / 'options.txt'
        marker_path = Path(game_dir) / '.scl_auto_chinese_once'
        try:
            options_path.parent.mkdir(parents=True, exist_ok=True)
            current_lang = ''
            lines = []
            if options_path.exists():
                lines = options_path.read_text(
                    encoding='utf-8', errors='replace'
                ).splitlines()
                for line in lines:
                    if line.split(':', 1)[0].strip() == 'lang':
                        current_lang = line.split(':', 1)[1].strip()
                        break
            if marker_path.exists() and current_lang == lang_code:
                return
            found = False
            for index, line in enumerate(lines):
                if line.split(':', 1)[0].strip() == 'lang':
                    lines[index] = f'lang:{lang_code}'
                    found = True
                    break
            if not found:
                lines.append(f'lang:{lang_code}')
            options_path.write_text(chr(10).join(lines) + chr(10), encoding='utf-8')
            marker_path.write_text('1', encoding='utf-8')
            logger.info(f'已设置/校正中文语言: {options_path}')
        except Exception as e:
            logger.warning(f'设置 options.txt 中文语言失败: {e}')
            return

    def stop_game(self):
        '''强制终止进程树，阻塞等待进程完全退出'''

        with self._stop_lock:
            if self._stop_flag:
                return
            self._stop_flag = True
        proc = self._process
        if proc is not None:
            try:
                pid = proc.pid
                if sys.platform == 'win32':
                    # Java 启动包装器可能把真正游戏放在子进程里；
                    # 根进程已退出时也要继续清理仍存活的子进程。
                    pids = _process_tree_pids(pid)
                    if proc.poll() is not None:
                        pids.discard(pid)
                    for child_pid in sorted(pids, reverse=True):
                        subprocess.run(['taskkill', '/F', '/PID', str(child_pid)], capture_output=True, check=False, creationflags=subprocess.CREATE_NO_WINDOW)
                    if proc.poll() is None:
                        proc.wait(timeout=3)
                elif proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=3)
            except Exception as e:
                logger.error(f'终止进程等待异常: {e}')
        with self._stop_lock:
            if not self._exited_emitted:
                self._exited_emitted = True
                exit_code = proc.poll() if proc is not None else -1
                self.process_exited.emit(exit_code)
            return

    def _check_fatal_output(self, line):
        '''只记录 OpenGL 报错，不立刻杀进程。

        部分整合包/LWJGL 版本会先打印 GLFW 警告，随后仍能成功创建窗口；
        旧逻辑听到关键字就结束进程并弹“升级驱动”，会误杀 PCL/HMCL 能正常
        启动的版本。真正失败由“进程退出且没有窗口”或长时间无窗口来判定。
        '''

        if self._fatal_emitted or self._graphics_error_seen:
            return False
        message = fatal_launch_message(line)
        if not message:
            return False
        self._graphics_error_seen = True
        self._graphics_error_message = message
        self._graphics_error_time = time.monotonic()
        logger.warning('检测到 OpenGL 错误日志，继续等待游戏窗口以确认是否可恢复')
        return False

    def _read_output(self, proc):
        '''持续读取游戏 stdout；读取线程与进程退出检测解耦，避免管道被子进程占用时永远收不到退出。'''

        stream = getattr(proc, 'stdout', None)
        if stream is None:
            return
        batch = []
        last_emit = time.monotonic()

        def flush_batch():
            if not batch:
                return
            text = '\n'.join(batch)
            batch.clear()
            try:
                self.output_received.emit(text)
            except RuntimeError:
                self._stop_flag = True

        try:
            for raw_line in iter(stream.readline, ''):
                if self._stop_flag:
                    break
                line = raw_line.rstrip()
                if not line:
                    continue
                batch.append(line)
                if self._check_fatal_output(line):
                    break
                now = time.monotonic()
                # 游戏窗口出现时日志会瞬间暴涨；合并后再发给 UI，
                # 避免每个日志行都触发一次主线程事件和一次日志刷新。
                if len(batch) >= 24 or now - last_emit >= 0.06:
                    flush_batch()
                    last_emit = now
        except (ValueError, OSError):
            pass
        finally:
            flush_batch()
            try:
                stream.close()
            except Exception:
                pass

    def _emit_graphics_fatal(self, message=''):
        '''图形后端已明确失败时只发一次 fatal，并结束仍存活的进程。'''

        if self._fatal_emitted:
            return
        self._fatal_emitted = True
        text = (
            str(message or '').strip()
            or self._graphics_error_message
            or fatal_launch_message('glfw error 65542')
        )
        logger.error('图形后端初始化失败: %s', text.replace(chr(10), ' '))
        self.launch_fatal.emit(text)
        proc = self._process
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass

    def _post_launch_window_loop(self, pid: int, proc):
        '''等待游戏窗口；恢复被隐藏/最小化的窗口，并在窗口出现后置前、居中、改标题。'''

        if sys.platform != 'win32':
            return
        try:
            center_enabled = bool(ConfigManager().get('game_window_center', True))
        except Exception:
            center_enabled = True
        started = time.monotonic()
        title_done = not self.window_title
        activated = False
        last_rect = None
        stable = 0
        graphics_window_since = None
        graphics_window_seen = False
        for _ in range(360):
            if self._stop_flag or self._watch_done.is_set():
                return
            if proc.poll() is not None and len(_process_tree_pids(pid)) <= 1:
                if (
                    self._graphics_error_seen
                    and not self._window_ready_emitted
                    and not self._fatal_emitted
                ):
                    self._emit_graphics_fatal(
                        self._graphics_error_message
                        or fatal_launch_message('glfw error 65542')
                    )
                return
            elapsed = time.monotonic() - started
            hwnd = _game_window_handle(pid)
            if not hwnd and elapsed >= 5.0:
                # 有些显卡驱动/模组会把游戏窗口创建成隐藏或最小化状态，
                # 此时进程正常但用户看不到界面，需要主动恢复。
                _reveal_hidden_game_window(pid)
                hwnd = _game_window_handle(pid)
            if not hwnd:
                if self._graphics_error_seen and (
                    graphics_window_seen or elapsed >= 20.0
                ):
                    self._emit_graphics_fatal(
                        '图形后端报错后游戏窗口消失，无法继续创建 OpenGL/Vulkan 窗口。'
                        + chr(10) + chr(10)
                        + (
                            self._graphics_error_message
                            or fatal_launch_message('glfw error 65542')
                        )
                    )
                    return
                if not self._window_missing_emitted and elapsed >= self.NO_WINDOW_WARN_SECONDS:
                    self._window_missing_emitted = True
                    logger.warning(f'游戏进程已运行 {int(elapsed)} 秒，但仍未检测到游戏窗口')
                    self.window_missing.emit()
                time.sleep(0.5)
                continue
            if self._graphics_error_seen:
                graphics_window_seen = True
                if graphics_window_since is None:
                    graphics_window_since = elapsed
                    logger.warning(
                        '检测到窗口句柄，但日志已出现图形错误；'
                        '先观察窗口稳定性，暂不报告启动就绪'
                    )
                if not self._window_ready_emitted:
                    stable_for = elapsed - graphics_window_since
                    if stable_for < self.GRAPHICS_WINDOW_STABLE_SECONDS:
                        time.sleep(0.5)
                        continue
                    logger.info(
                        '图形错误后窗口稳定 %.1f 秒，继续启动',
                        stable_for,
                    )
            if not title_done and _set_window_title_for_pid(pid, self.window_title):
                logger.info(f'已修改游戏窗口标题: {self.window_title}')
                title_done = True
            if not self._window_ready_emitted:
                self._window_ready_emitted = True
                logger.info('已检测到游戏窗口')
                self.window_ready.emit()
            if not activated:
                _activate_game_window(pid)
                activated = True
            ok, rect = _center_game_window(pid, move=center_enabled)
            if not ok:
                time.sleep(0.5)
                continue
            if not center_enabled:
                return
            if rect == last_rect:
                stable += 1
                if stable >= 4 and title_done:
                    return
            else:
                stable = 0
            last_rect = rect
            time.sleep(0.5)

    def run(self):
        self._ensure_chinese_options()
        if self.pre_launch_command:
            self.output_received.emit(f'[启动前命令] {self.pre_launch_command}')
            try:
                result = subprocess.run(self.pre_launch_command, shell=True, cwd=self._working_directory(), capture_output=True, text=True, timeout=300, creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0)
                output = (result.stdout or '') + (result.stderr or '')
                for line in output.splitlines():
                    if line.strip():
                        self.output_received.emit(line.rstrip())
                if result.returncode != 0:
                    err = f'启动前命令执行失败（退出码 {result.returncode}）'
                    self.launch_error.emit(err)
                    if not self._exited_emitted:
                        self._exited_emitted = True
                        self.process_exited.emit(-2)
                return
            except Exception as exc:
                self.launch_error.emit(f'启动前命令执行失败：{exc}')
                if not self._exited_emitted:
                    self._exited_emitted = True
                    self.process_exited.emit(-2)
                return
        proc = None
        reader = None
        try:
            warning = graphics_preflight_message()
            if warning:
                self._fatal_emitted = True
                logger.error('显卡预检失败: %s', warning)
                self.launch_fatal.emit(warning)
                if not self._exited_emitted:
                    self._exited_emitted = True
                    self.process_exited.emit(-3)
                return
            try:
                # 不再使用 STARTUPINFO/SW_HIDE：部分显卡驱动或 Java 弹窗会继承隐藏状态，
                # 导致进程存在但游戏窗口永远不可见。CREATE_NO_WINDOW 已足够隐藏 java 控制台。
                creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
                proc = subprocess.Popen(self.command, cwd=self._working_directory(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, encoding='utf-8', errors='replace', creationflags=creationflags)
                self._process = proc
                adapters = graphics_adapter_names()
                if adapters:
                    logger.info('检测到显卡: %s', '、'.join(adapters[:4]))
                self.launch_success.emit()
                reader = threading.Thread(target=self._read_output, args=(proc,), daemon=True)
                reader.start()
                threading.Thread(target=self._post_launch_window_loop, args=(proc.pid, proc), daemon=True).start()
                # 以进程真正退出为准，而不是以 stdout EOF 为准：
                # 游戏若派生了继承管道的子进程，旧逻辑会永远卡在 readline，界面一直显示运行中。
                exit_code = proc.wait()
                # 少数 Java 启动包装器会先退出、把游戏留在子进程里。
                # 先给子进程一点时间创建窗口；窗口出现后一直跟踪到窗口关闭。
                if len(_process_tree_pids(proc.pid)) > 1:
                    grace_deadline = time.monotonic() + 5.0
                    while not self._stop_flag:
                        if _game_window_handle(proc.pid):
                            while not self._stop_flag and _game_window_handle(proc.pid):
                                time.sleep(0.5)
                            break
                        if time.monotonic() >= grace_deadline:
                            break
                        time.sleep(0.5)
                self._watch_done.set()
                reader.join(timeout=1.0)
                graphics_failure_recent = (
                    self._graphics_error_seen
                    and time.monotonic() - self._graphics_error_time <= 45.0
                )
                if (
                    exit_code != 0
                    and graphics_failure_recent
                    and not self._stop_flag
                    and not self._fatal_emitted
                ):
                    self._emit_graphics_fatal(
                        self._graphics_error_message
                        or fatal_launch_message('glfw error 65542')
                    )
                with self._stop_lock:
                    if not self._exited_emitted:
                        self._exited_emitted = True
                        self.process_exited.emit(exit_code)
            except FileNotFoundError:
                if not self._exited_emitted:
                    self._exited_emitted = True
                    self.process_exited.emit(-1)
            except PermissionError:
                if not self._exited_emitted:
                    self._exited_emitted = True
                    self.process_exited.emit(-1)
            except Exception as e:
                logger.error(f'游戏线程异常: {e}')
                if not self._exited_emitted:
                    self._exited_emitted = True
                    self.process_exited.emit(-1)
        finally:
            self._watch_done.set()
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait()
                except:
                    pass
            self._process = None


# WARNING: Decompyle incomplete
