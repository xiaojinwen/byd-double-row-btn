#!/usr/bin/env python3
"""libapp.so 反汇编 / 检索小工具（需要 capstone：pip install capstone）。

    python3 disasm.py <libapp.so> dump 0x1118a08 --len 0x60
    python3 disasm.py <libapp.so> func 0x1111164        # 自动找函数边界
    python3 disasm.py <libapp.so> find-double 74.0      # 找常量是否以 double 存在
    python3 disasm.py <libapp.so> refs-pool 0xfe0       # 找读某个对象池偏移的地方
    python3 disasm.py <libapp.so> scan-window 0x113b5a0 # 只看浮点算术

留给后续定位「按钮自身尺寸」「编辑弹窗布局」用。
"""
from __future__ import annotations

import argparse
import struct
import sys

try:
    from capstone import CS_ARCH_ARM64, CS_MODE_ARM, Cs
except ImportError:
    print("需要 capstone：pip install capstone", file=sys.stderr)
    raise SystemExit(2)


def load(path: str) -> bytes:
    with open(path, "rb") as fp:
        return fp.read()


def dump(data: bytes, start: int, length: int) -> None:
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    end = min(len(data), start + length)
    for ins in md.disasm(data[start:end], start):
        raw = int.from_bytes(ins.bytes, "little")
        tag = "   <-- ret" if raw == 0xD65F03C0 else ""
        print("  0x%08x  %08x  %-9s %s%s" % (ins.address, raw, ins.mnemonic, ins.op_str, tag))


def func_bounds(data: bytes, addr: int):
    """往前找函数序言、往后找 ret，粗略圈出函数范围。"""
    prologues = (0xA9BF7BFD, 0xA9BF79FD, 0xA9BF7BFF, 0xA9BE7BFD, 0xA9BF7BF3,
                 0xA9BA7BFD, 0xA9B97BFD, 0xA9B87BFD)
    start = None
    for off in range(addr & ~3, max(0, addr - 0x1000), -4):
        w = struct.unpack_from("<I", data, off)[0]
        if w in prologues or (w >> 22) == 0x3B4 or w == 0xD10043FF:  # stp/sub sp
            start = off
            break
    if start is None:
        start = max(0, addr - 0x200)
    end = None
    for off in range(addr, min(len(data) - 4, addr + 0x4000), 4):
        if struct.unpack_from("<I", data, off)[0] == 0xD65F03C0:
            end = off + 4
            break
    if end is None:
        end = min(len(data), addr + 0x400)
    return start, end


def find_double(data: bytes, value: float) -> None:
    pat = struct.pack("<d", value)
    hits, i = [], data.find(pat)
    while i != -1:
        hits.append(i)
        i = data.find(pat, i + 1)
    print("%r 的 double 字节 %s 出现 %d 次" % (value, pat.hex(), len(hits)))
    for h in hits[:20]:
        print("   0x%08x" % h)


def refs_pool(data: bytes, pool_off: int) -> None:
    """找 `add xN, x27, ...` 之后读池子某偏移的 ldr。

    libapp.so 里取常量是 `add x17, x27, #0x37, lsl#12` + `ldr dX, [x17, #0xfe0]`
    这种形式，x27 是对象池基址。
    """
    n = len(data)
    for off in range(0, n - 8, 4):
        w = struct.unpack_from("<I", data, off)[0]
        if not (0x9140DF60 <= w <= 0x9140DF7F):
            continue
        reg = w & 0x1F
        for k in range(1, 17):
            a = off + 4 * k
            if a + 4 > n:
                break
            w2 = struct.unpack_from("<I", data, a)[0]
            if (w2 & 0xFFC00000) == 0xFD400000:
                imm12 = (w2 >> 10) & 0xFFF
                if ((w2 >> 5) & 0x1F) == reg and imm12 * 8 == pool_off:
                    print("  基址 0x%08x  取值 0x%08x -> d%d" % (off, a, w2 & 0x1F))
                    break


def scan_window(data: bytes, addr: int) -> None:
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    s, e = func_bounds(data, addr)
    print("函数 0x%x - 0x%x（%d 字节）" % (s, e, e - s))
    want = ("fdiv", "fmul", "fadd", "fsub", "scvtf", "ucvtf", "fcvtps", "fcvtms",
            "fcvtzs", "fmov", "fmadd", "fmsub", "movz")
    for ins in md.disasm(data[s:e], s):
        if ins.mnemonic.startswith(want):
            print("  0x%08x  %-8s %s" % (ins.address, ins.mnemonic, ins.op_str))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="libapp.so 反汇编/检索")
    p.add_argument("so")
    p.add_argument("cmd", choices=("dump", "func", "find-double", "refs-pool", "scan-window"))
    p.add_argument("arg", nargs="?", default="0")
    p.add_argument("--len", default="0x80")
    a = p.parse_args(argv)
    data = load(a.so)

    if a.cmd == "find-double":
        find_double(data, float(a.arg))
    elif a.cmd == "refs-pool":
        refs_pool(data, int(a.arg, 0))
    elif a.cmd == "dump":
        dump(data, int(a.arg, 0), int(a.len, 0))
    elif a.cmd == "func":
        s, e = func_bounds(data, int(a.arg, 0))
        dump(data, s, e - s)
    else:
        scan_window(data, int(a.arg, 0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
