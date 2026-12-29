'''压缩包内元数据读取上限（mod 扫描与整合包导入共用）。'''

from __future__ import annotations

MAX_METADATA_JSON_BYTES = 8 * 1024 * 1024

__all__ = ['MAX_METADATA_JSON_BYTES']
