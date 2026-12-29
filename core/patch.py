'''零第三方依赖的 exe 二进制补丁应用器（纯标准库 lzma）。

补丁格式（SCLPEXE1）：
  magic 8 字节 + old_size u64 + new_size u64 + old_sha256 32 字节
  + new_sha256 32 字节 + lzma 压缩的操作码流。
操作码流：0=从旧文件复制 (u32 offset,u32 length)；
          1=插入新字节 (u32 length,bytes)。
应用前校验当前 exe 的 sha256，应用后校验输出 sha256，最后原子写出
``.new`` 文件；任何一步失败都不会留下半成品。
'''

from __future__ import annotations

import hashlib
import lzma
import os
import struct
from pathlib import Path

MAGIC = b'SCLPEXE1'
HEADER = struct.Struct('<8sQQ32s32s')
MAX_EXE_BYTES = 512 * 1024 * 1024
_OP_COPY = 0
_OP_LITERAL = 1


class PatchError(RuntimeError):
    pass


def sha256_bytes(data) -> str:
    return hashlib.sha256(bytes(data or b'')).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_header(patch_data: bytes):
    if len(patch_data) < HEADER.size:
        raise PatchError('补丁文件过短')
    magic, old_size, new_size, old_sha, new_sha = HEADER.unpack_from(
        patch_data, 0
    )
    if magic != MAGIC:
        raise PatchError('补丁格式不正确')
    if new_size <= 0 or new_size > MAX_EXE_BYTES:
        raise PatchError('补丁目标大小异常')
    if old_size > MAX_EXE_BYTES:
        raise PatchError('补丁源文件大小异常')
    return old_size, new_size, old_sha, new_sha


def _decompress_ops(blob: bytes, limit: int) -> bytes:
    if not blob:
        return b''
    decompressor = lzma.LZMADecompressor()
    chunks = []
    total = 0
    data = blob
    try:
        while True:
            remaining = limit - total
            if remaining <= 0:
                raise PatchError('补丁操作流过大')
            out = decompressor.decompress(data, max_length=remaining)
            chunks.append(out)
            total += len(out)
            if decompressor.eof:
                break
            if decompressor.needs_input:
                data = b''
                if total >= limit:
                    raise PatchError('补丁操作流过大')
                # 数据已耗尽但仍未结束，说明补丁被截断或已损坏。
                raise PatchError('补丁操作流损坏')
            data = b''
            if not out:
                raise PatchError('补丁操作流损坏')
    except lzma.LZMAError as exc:
        raise PatchError(f'补丁解压失败：{exc}') from exc
    return b''.join(chunks)


def bspatch(old: bytes, patch_data: bytes) -> bytes:
    '''根据补丁数据还原新 exe 字节，并校验前后 sha256。'''

    old = bytes(old or b'')
    patch_data = bytes(patch_data or b'')
    old_size, new_size, old_sha, new_sha = _parse_header(patch_data)
    if len(old) != old_size:
        raise PatchError(
            f'本地文件大小与补丁不匹配（期望 {old_size}，实际 {len(old)}）'
        )
    if hashlib.sha256(old).digest() != old_sha:
        raise PatchError('本地 exe 与补丁版本不匹配（sha256 不一致）')
    # 操作流的理论上限：每个操作最多约 9 字节头部 + 新字节数据。
    op_limit = new_size * 2 + 1024 * 1024
    ops = _decompress_ops(patch_data[HEADER.size:], op_limit)
    output = bytearray()
    pos = 0
    op_count = 0
    while pos < len(ops):
        tag = ops[pos]
        pos += 1
        if tag == _OP_COPY:
            if pos + 8 > len(ops):
                raise PatchError('补丁复制操作损坏')
            source_offset, length = struct.unpack_from('<II', ops, pos)
            pos += 8
            if source_offset + length > old_size:
                raise PatchError('补丁复制范围越界')
            if len(output) + length > new_size:
                raise PatchError('补丁输出超过声明大小')
            output.extend(old[source_offset:source_offset + length])
        elif tag == _OP_LITERAL:
            if pos + 4 > len(ops):
                raise PatchError('补丁插入操作损坏')
            length = struct.unpack_from('<I', ops, pos)[0]
            pos += 4
            if length > len(ops) - pos:
                raise PatchError('补丁插入数据不完整')
            if len(output) + length > new_size:
                raise PatchError('补丁输出超过声明大小')
            output.extend(ops[pos:pos + length])
            pos += length
        else:
            raise PatchError('补丁操作码无效')
        op_count += 1
        if op_count > new_size + 1024:
            raise PatchError('补丁操作数量异常')
    if len(output) != new_size:
        raise PatchError(
            f'补丁输出大小不正确（期望 {new_size}，实际 {len(output)}）'
        )
    if hashlib.sha256(output).digest() != new_sha:
        raise PatchError('补丁输出 sha256 校验失败')
    return bytes(output)


def apply_exe(patch_path: Path, target_exe: Path, out: Path | None = None) -> dict:
    '''把补丁应用到 target_exe，写出 .new；失败抛 RuntimeError/PatchError。'''

    patch_path = Path(patch_path)
    target_exe = Path(target_exe)
    if not target_exe.is_file():
        raise PatchError('当前启动器文件不存在')
    try:
        patch_data = patch_path.read_bytes()
    except OSError as exc:
        raise PatchError(f'无法读取补丁文件：{exc}') from exc
    try:
        old = target_exe.read_bytes()
    except OSError as exc:
        raise PatchError(f'无法读取当前启动器文件：{exc}') from exc
    new_data = bspatch(old, patch_data)
    out_path = (
        Path(out) if out is not None
        else target_exe.with_name(target_exe.name + '.new')
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(
        f'.{out_path.name}.{os.getpid()}.tmp'
    )
    try:
        tmp.write_bytes(new_data)
        # 写入后再读回校验一次，防止磁盘写入不完整。
        if tmp.stat().st_size != len(new_data):
            raise PatchError('补丁输出写入大小不一致')
        os.replace(tmp, out_path)
    except PatchError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            out_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    except OSError as exc:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise PatchError(f'无法写入更新文件：{exc}') from exc
    return {'out': str(out_path), 'size': len(new_data)}


__all__ = [
    'HEADER', 'MAGIC', 'MAX_EXE_BYTES', 'PatchError', 'apply_exe',
    'bspatch', 'sha256_bytes',
]
