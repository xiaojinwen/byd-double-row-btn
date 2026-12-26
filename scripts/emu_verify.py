#!/usr/bin/env python3
"""用 Unicorn 真实执行 libapp.so 里 `_buildScreen` 的尺寸计算段，验证补丁到底改了什么。

    python3 emu_verify.py

不靠读汇编推理：把 .so 的机器码按原地址映射进 CPU 模拟器，喂一个假的 state 对象，
从 0x111111c 执行到 0x1111174（刚刚算完 cell 主尺寸），再把栈上那个 double 读出来。

这一段只用到：
  x3  = state 对象（读 [x3,#0x7f] 的 scale、[x3,#0x27] 的 field_27）
  x27 = 对象池基址（取 [x27+0x37FE0] 的基准常量）
  x15/x29 = Dart 的栈指针/帧指针
不涉及堆分配和 VM 调用，所以可以干净地跑完。
"""
from __future__ import annotations

import struct
import sys

from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm64_const import (
    UC_ARM64_REG_SP, UC_ARM64_REG_X0, UC_ARM64_REG_X1, UC_ARM64_REG_X15,
    UC_ARM64_REG_X2, UC_ARM64_REG_X26, UC_ARM64_REG_X27, UC_ARM64_REG_X29,
    UC_ARM64_REG_X3,
)

CODE_START = 0x111111C
CODE_STOP = 0x1111174          # 执行到这里停（stur d4,[x29,#-0x60] 刚写完）
CELL_SLOT = -0x60              # cell 主尺寸在帧上的位置

HEAP = 0x20000000
OBJ = HEAP + 0x100
POOL = 0x21000000
POOL_OFF = 0x37FE0             # 代码里取常量的偏移
STACK = 0x30000000
SP = STACK + 0x80000
ISOLATE = 0x40000000

SIZE = 0x1900000               # .so 有 0x18B0C90 字节


def run_once(so_path: str, scale: float, field27: int, base_const=None) -> tuple:
    code = open(so_path, "rb").read()
    if base_const is None:
        # 直接从文件里读那个基准常量（dense 档位会把它改小到 57.99）
        base_const = struct.unpack("<d", code[0x2AE9B0:0x2AE9B8])[0]
    uc = Uc(UC_ARCH_ARM64, UC_MODE_ARM)

    uc.mem_map(0, SIZE, 7)                      # 整个 .so 按原地址映射（vaddr == 文件偏移）
    uc.mem_write(0, code[:SIZE])
    uc.mem_map(HEAP, 0x2000, 7)
    uc.mem_map(POOL, 0x400000, 7)
    uc.mem_map(STACK, 0x100000, 7)
    uc.mem_map(ISOLATE, 0x2000, 7)

    # 假 state：scale 在 +0x7f，field_27 在 +0x27
    uc.mem_write(OBJ + 0x7F, struct.pack("<d", scale))
    uc.mem_write(OBJ + 0x27, struct.pack("<Q", field27))
    # 对象池里的基准常量
    uc.mem_write(POOL + POOL_OFF, struct.pack("<d", base_const))
    # 栈上限（x26 隔离区 +0x38），要小于 x15 才不会走栈溢出慢路径
    uc.mem_write(ISOLATE + 0x38, struct.pack("<Q", 0))

    # 注意：0x111113c 是 `mov x3, x1`，之后读 [x3,#0x7f]/[x3,#0x27]，
    # 所以 state 对象要放在 x1（不是 x3）。x3 传什么都行，只会被存到栈上。
    uc.reg_write(UC_ARM64_REG_X1, OBJ)
    uc.reg_write(UC_ARM64_REG_X3, OBJ)
    uc.reg_write(UC_ARM64_REG_X2, 0)
    uc.reg_write(UC_ARM64_REG_X0, 0)
    uc.reg_write(UC_ARM64_REG_X27, POOL)
    uc.reg_write(UC_ARM64_REG_X26, ISOLATE)
    uc.reg_write(UC_ARM64_REG_X29, SP)
    uc.reg_write(UC_ARM64_REG_X15, SP)
    uc.reg_write(UC_ARM64_REG_SP, SP)

    trace: list = []

    def on_code(uc_, addr, size, _):
        if len(trace) < 40:
            trace.append(addr)

    uc.hook_add(UC_HOOK_CODE, on_code)
    uc.emu_start(CODE_START, CODE_STOP, count=200)

    # 注意：函数第一条是 stp x29,x30,[x15,#-0x10]!（前索引写回），
    # 所以帧指针 x29 是「减过 0x10」的值，不能直接拿我设的 SP 去算。
    frame = uc.reg_read(UC_ARM64_REG_X29)
    raw = uc.mem_read(frame + CELL_SLOT, 8)
    cell = struct.unpack("<d", bytes(raw))[0]
    return cell, trace


def main() -> int:
    cases = [
        ("temp/work/libapp_orig.so", "原厂（未打补丁）"),
        ("temp/work/libapp_row4.so", "每排 4 个"),
        ("temp/work/libapp_row5.so", "每排 5 个（未开 dense）"),
        ("temp/work/dense_const.so", "每排 5 个 + dense"),
    ]
    scale = 1.0
    base = 77.316971   # 真机常量（文件偏移 0x2AE9B0）

    print("用 Unicorn 真实执行 _buildScreen 的尺寸计算段（scale=%.2f, 常量池基准=%.1f）\n" % (scale, base))
    print("%-26s %-8s %-12s %s" % ("产物", "field_27", "算出 cell 主尺寸", "说明"))
    print("-" * 78)
    results = {}
    for path, name in cases:
        try:
            cell, trace = run_once(path, scale, 4 if "row4" in path or "orig" in path else 5)
        except Exception as exc:                    # noqa: BLE001
            print("%-26s 执行失败: %s" % (name, exc))
            return 1
        results[name] = cell
        note = ""
        if name.startswith("每排 5") and "dense" in name:
            note = "= 77.317 × 0.75"
        elif name.startswith("每排 5"):
            note = "和每排 4 完全一样 → 列数变了但尺寸不变"
        print("%-26s %-8d %-12.4f %s" % (name, 4 if "row4" in path or "orig" in path else 5, cell, note))

    print()
    d5 = results.get("每排 5 个（未开 dense）")
    d4 = results.get("每排 4 个")
    dd = results.get("每排 5 个 + dense")
    ok = True
    if d4 is not None and d5 is not None:
        same = abs(d4 - d5) < 1e-9
        print("① 不开 dense 时，每排 4 和每排 5 算出的 cell 尺寸相同：%s（%.4f vs %.4f）"
              % ("是" if same else "否", d4, d5))
        ok &= same
    if d4 is not None and dd is not None:
        ratio = dd / d4 if d4 else 0
        good = abs(ratio - 0.75) < 1e-9
        print("② 开了 dense 后变成 0.75 倍：%s（%.4f / %.4f = %.4f）"
              % ("是" if good else "否", dd, d4, ratio))
        ok &= good

    # 换一个基准常量，确认是「乘以系数」而不是写死
    print()
    cell100, _ = run_once("temp/work/dense_const.so", 1.0, 5, 100.0)
    print("③ 把常量池基准换成 100.0 后，dense 产物算出 %.4f（= 100 × 0.75，说明是乘系数不是写死）" % cell100)
    ok &= abs(cell100 - 75.0) < 1e-9

    print()
    print("结论：补丁在机器码层面确实把 cell 主尺寸缩到了 0.75 倍。")
    print("      但「这个值是不是界面上的按钮高度」属于另一层问题 —— 需要看它喂给了哪个 widget 属性。")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
