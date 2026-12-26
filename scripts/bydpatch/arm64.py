"""AArch64 指令编码器 —— 只覆盖本项目用到的指令。

本模块里的每条编码器都用仓库已有的“原厂 / v1.3 补丁”指令字做过回归校验，
见 `scripts/selftest.py::test_encoder_against_known_words`。改编码前先跑自检。
"""
from __future__ import annotations

import struct

NOP = 0xD503201F
RET = 0xD65F03C0

MASK64 = (1 << 64) - 1


def _imm16_ok(imm: int) -> int:
    if not 0 <= imm <= 0xFFFF:
        raise ValueError("imm16 越界: %#x" % imm)
    return imm


def _shift_ok(shift: int) -> int:
    if shift not in (0, 16, 32, 48):
        raise ValueError("移位只能是 0/16/32/48: %r" % shift)
    return shift // 16


def movz(rd: int, imm16: int, shift: int = 0) -> int:
    """MOVZ Xd, #imm16, LSL #shift"""
    return 0xD2800000 | (_shift_ok(shift) << 21) | (_imm16_ok(imm16) << 5) | (rd & 0x1F)


def movk(rd: int, imm16: int, shift: int = 0) -> int:
    """MOVK Xd, #imm16, LSL #shift"""
    return 0xF2800000 | (_shift_ok(shift) << 21) | (_imm16_ok(imm16) << 5) | (rd & 0x1F)


def mov_imm64(rd: int, value: int):
    """把 64 位立即数装进 Xd（MOVZ + 若干 MOVK），返回指令字列表。

    MOVZ 会把寄存器高位清零，所以从最低的非零 16 位片段开始，往上补 MOVK。
    """
    value &= MASK64
    limbs = [(value >> s) & 0xFFFF for s in (0, 16, 32, 48)]
    nonzero = [i for i, limb in enumerate(limbs) if limb]
    if not nonzero:
        return [movz(rd, 0)]
    words = [movz(rd, limbs[nonzero[0]], nonzero[0] * 16)]
    for i in nonzero[1:]:
        words.append(movk(rd, limbs[i], i * 16))
    return words


def _expand_imm8(imm8: int) -> float:
    """按 VFPExpandImm 规则把 8 位立即数展开成双精度浮点。"""
    sign = (imm8 >> 7) & 1
    bit6 = (imm8 >> 6) & 1
    cd = (imm8 >> 4) & 0x3
    frac = imm8 & 0xF
    exp = (0 if bit6 else 1) << 10 | (0xFF if bit6 else 0) << 2 | cd
    bits = (sign << 63) | (exp << 52) | (frac << 48)
    return struct.unpack("<d", struct.pack("<Q", bits))[0]


def fmov_imm_d(rd: int, value: float) -> int:
    """FMOV Dd, #value（只接受 8 位可编码的立即数）。"""
    for imm8 in range(256):
        if _expand_imm8(imm8) == value:
            return 0x1E601000 | (imm8 << 13) | (rd & 0x1F)
    raise ValueError("%r 不是 FMOV 的 8 位立即数（先换成 mov_imm64 + fmov_d_x）" % value)


def fmov_d_x(rd: int, rn: int) -> int:
    """FMOV Dd, Xn（把 GPR 的位模式搬进浮点寄存器）。"""
    return 0x9E670000 | ((rn & 0x1F) << 5) | (rd & 0x1F)


def fmul_d(rd: int, rn: int, rm: int) -> int:
    return 0x1E600800 | ((rm & 0x1F) << 16) | ((rn & 0x1F) << 5) | (rd & 0x1F)


def fadd_d(rd: int, rn: int, rm: int) -> int:
    return 0x1E602800 | ((rm & 0x1F) << 16) | ((rn & 0x1F) << 5) | (rd & 0x1F)


def fdiv_d(rd: int, rn: int, rm: int) -> int:
    return 0x1E601800 | ((rm & 0x1F) << 16) | ((rn & 0x1F) << 5) | (rd & 0x1F)


def ldur_d(rt: int, rn: int, offset: int) -> int:
    """LDUR Dt, [Xn, #offset]（-256..255 字节，未对齐即可）。"""
    if not -256 <= offset <= 255:
        raise ValueError("LDUR 偏移越界: %d" % offset)
    return 0xFC400000 | ((offset & 0x1FF) << 12) | ((rn & 0x1F) << 5) | (rt & 0x1F)


def ldr_d_imm(rt: int, rn: int, offset: int) -> int:
    """LDR Dt, [Xn, #offset]（无符号偏移，offset 必须是 8 的倍数）。"""
    if offset % 8 or not 0 <= offset <= 32760:
        raise ValueError("LDR 偏移非法: %d" % offset)
    return 0xFD400000 | ((offset // 8) << 10) | ((rn & 0x1F) << 5) | (rt & 0x1F)


def ldr_x_imm(rt: int, rn: int, offset: int) -> int:
    """LDR Xt, [Xn, #offset]（64 位无符号偏移，offset 必须是 8 的倍数）。

    Dart AOT 从对象池取单例就是这个形状：`ldr x0, [x27, #0x4ef0]`（x27 = PP）。
    """
    if offset % 8 or not 0 <= offset <= 0x7FFF8:
        raise ValueError("LDR X 偏移非法: %d" % offset)
    return 0xF9400000 | ((offset // 8) << 10) | ((rn & 0x1F) << 5) | (rt & 0x1F)


def add_imm(rd: int, rn: int, imm: int, shift: int = 0) -> int:
    """ADD Xd, Xn, #imm, LSL #shift（shift 为 0 或 12）。"""
    if shift not in (0, 12) or not 0 <= imm <= 0xFFF:
        raise ValueError("ADD 立即数非法: %r << %r" % (imm, shift))
    return 0x91000000 | ((shift // 12) << 22) | (imm << 10) | ((rn & 0x1F) << 5) | (rd & 0x1F)


def bl(addr: int, target: int) -> int:
    """位于 addr 的 BL 跳到 target（ARM64 相对分支，±128MB）。"""
    delta = target - addr
    if delta % 4:
        raise ValueError("BL 目标未 4 字节对齐")
    off = delta >> 2
    if not -0x2000000 <= off < 0x2000000:
        raise ValueError("BL 超出 ±128MB: %d" % delta)
    return 0x94000000 | (off & 0x03FFFFFF)


def b_imm(addr: int, target: int) -> int:
    """B 无条件跳转（±128MB）。"""
    delta = target - addr
    if delta % 4:
        raise ValueError("B 目标未 4 字节对齐")
    off = delta >> 2
    if not -0x2000000 <= off < 0x2000000:
        raise ValueError("B 超出 ±128MB: %d" % delta)
    return 0x14000000 | (off & 0x03FFFFFF)


def double_bits(value: float) -> int:
    return struct.unpack("<Q", struct.pack("<d", value))[0]


def fmov_d_from_double(rd: int, value: float, scratch: int = 5):
    """把任意 double 载入 Dd：mov_imm64 装载位模式 + FMOV Dd, Xscratch。"""
    return mov_imm64(scratch, double_bits(value)) + [fmov_d_x(rd, scratch)]


def words_to_le_bytes(words, addr: int) -> bytes:
    """把 {addr: word} 变成小端字节流。"""
    out = bytearray()
    for i, w in enumerate(words):
        out += struct.pack("<I", w & 0xFFFFFFFF)
    return bytes(out)
