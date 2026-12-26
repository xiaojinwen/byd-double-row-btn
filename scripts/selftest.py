#!/usr/bin/env python3
"""补丁工具链自检：不需要真机、不需要原版 libapp.so。

覆盖内容：

1. ARM64 编码器对仓库里已有的原厂 / v1.3 指令字做回归；
2. 用合成镜像（大小 25887664、锚点填原厂指令字）跑 3/4/5 × slot/flow 全组合；
3. profile 往返一致：profile 文本还原出的字节 == 直接打补丁的字节；
4. shell 版 dd 写盘算法（十六进制从高到低切成 4 字节）与 Python 版逐字节一致；
5. per_row=4 + slot 必须复现 v1.3 的 5 处锚点指令字。

    python3 selftest.py
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bydpatch import arm64, profiles  # noqa: E402
from bydpatch.config import PER_ROW_CHOICES, PatchConfig  # noqa: E402
from bydpatch.patcher import EXPECTED_SIZE, V13_PATCHED_SHA256  # noqa: E402
from bydpatch.plan import (  # noqa: E402
    FIRST_SCREEN_FN_OFFSET,
    FIRST_SCREEN_FN_WORDS,
    HIDE_KEYS,
    HIDE_TARGETS,
    PP_SIZEDBOX_SHRINK,
    build_hide_plan,
    build_plan,
    build_revert_plan,
)

FAILS: list[str] = []
CHECKS = 0


def check(cond: bool, msg: str) -> None:
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILS.append(msg)


def eq(got, want, msg: str) -> None:
    check(got == want, "%s：期望 %r，实际 %r" % (msg, want, got))


def section(title: str) -> None:
    print("\n[%s]" % title)


def is_movz(w: int) -> bool:
    return (w & 0x7F800000) == 0x52800000


def is_movk(w: int) -> bool:
    return (w & 0x7F800000) == 0x72800000


# --------------------------------------------------------------- 1. 编码器回归
def test_encoder() -> None:
    section("ARM64 编码器回归")
    # 原厂指令字（来自 scripts/build_patch.py 的 expect 表）
    eq(arm64.movz(2, 3), 0xD2800062, "movz x2,#3")
    eq(arm64.movz(2, 6), 0xD28000C2, "movz x2,#6")
    eq(arm64.movz(2, 4), 0xD2800082, "movz x2,#4")
    eq(arm64.movz(0, 4), 0xD2800080, "movz x0,#4")
    # v1.3 补丁指令字
    eq(arm64.movz(2, 8), 0xD2800102, "movz x2,#8")
    eq(arm64.movz(0, 8), 0xD2800100, "movz x0,#8")
    eq(arm64.movz(4, 4), 0xD2800084, "movz x4,#4")
    # v1.3 的浮点常量和运算
    eq(arm64.fmov_imm_d(5, 8.0), 0x1E641005, "fmov d5,#8")
    eq(arm64.fmov_imm_d(5, 13.0), 0x1E655005, "fmov d5,#13")
    eq(arm64.fmov_imm_d(5, 16.0), 0x1E661005, "fmov d5,#16")
    eq(arm64.fmul_d(3, 2, 1), 0x1E610843, "fmul d3,d2,d1")
    eq(arm64.fmul_d(6, 2, 5), 0x1E650846, "fmul d6,d2,d5")
    eq(arm64.fadd_d(4, 3, 3), 0x1E632864, "fadd d4,d3,d3")
    eq(arm64.fadd_d(4, 4, 6), 0x1E662884, "fadd d4,d4,d6")
    eq(arm64.fadd_d(0, 4, 6), 0x1E662880, "fadd d0,d4,d6")
    eq(arm64.ldur_d(2, 1, 0x7F), 0xFC47F022, "ldur d2,[x1,#0x7f]")
    eq(arm64.ldur_d(6, 1, 0x53), 0xFC453026, "ldur d6,[x1,#0x53]")
    eq(arm64.ldr_d_imm(1, 17, 0xFE0), 0xFD47F221, "ldr d1,[x17,#0xfe0]")
    eq(arm64.add_imm(17, 27, 0x37, 12), 0x9140DF71, "add x17,x27,#0x37,lsl#12")
    eq(arm64.RET, 0xD65F03C0, "ret")
    eq(arm64.NOP, 0xD503201F, "nop")
    # 往返：任意 64 位常量能被 MOVZ/MOVK 正确拼出
    for value in (0x0, 0x1, 0xFFFF, 0x123456789ABCDEF0, 0x4062800000000000):
        words = arm64.mov_imm64(5, value)
        rebuilt = 0
        for w in words:
            if is_movz(w):
                rebuilt = ((w >> 5) & 0xFFFF) << (((w >> 21) & 3) * 16)
            else:
                check(is_movk(w), "mov_imm64 只应产出 MOVZ/MOVK")
                shift = ((w >> 21) & 3) * 16
                rebuilt = (rebuilt & ~(0xFFFF << shift)) | (((w >> 5) & 0xFFFF) << shift)
        eq(rebuilt, value, "mov_imm64 往返 %#x" % value)
    check(len(arm64.mov_imm64(5, 0x4062800000000000)) == 2, "148.0 应该只要 2 条指令")
    check(len(arm64.mov_imm64(5, arm64.double_bits(118.4))) <= 4, "118.4 的指令数不该超过 4 条")


# --------------------------------------------------------------- 2. 合成镜像
ANCHOR_WORDS = {
    0x1111164: 0xF8427064,
    0x158652C: 0xD2800062,
    0x158654C: 0xD28000C2,
    0x1586558: 0xD2800082,
    0x155B03C: 0xD2800080,
    0x1118888: 0xF8427022,
}


def make_fixture() -> bytearray:
    data = bytearray(EXPECTED_SIZE)
    struct.pack_into("<12I", data, FIRST_SCREEN_FN_OFFSET,
                     *[0xDEADBEEF] * 12)  # 原函数体内容未知，随便填
    for addr, word in ANCHOR_WORDS.items():
        struct.pack_into("<I", data, addr, word)
    # 隐藏卡片：注册闭包的原厂指令也必须是真的，否则「打补丁 → 还原」的往返
    # 会因为 fixture 里是垃圾字节而对不上。
    for tgt in HIDE_TARGETS.values():
        struct.pack_into("<%dI" % tgt.size_words, data, tgt.addr, *tgt.originals)
    return data


# --------------------------------------------------------------- 3. 组合覆盖
def shell_word_bytes(hexword: str) -> bytes:
    """复刻 post-fs-data.sh 里 printf "\\xHH\\xHH\\xHH\\xHH" 的切法。

    shell 侧拿到的是 "d2800102" 这种 8 位十六进制串，从最低位开始两两取，
    即字节顺序 = 反过来的 hex 对（小端）。
    """
    if len(hexword) != 8:
        raise ValueError("指令字必须是 8 位十六进制: %r" % hexword)
    return bytes(int(hexword[i:i + 2], 16) for i in (6, 4, 2, 0))


def test_combinations() -> None:
    section("3/4/5 × slot/flow 全组合")
    fixture = make_fixture()
    for per_row in (3, 4, 5):
        for layout in ("slot", "flow"):
            cfg = PatchConfig(per_row=per_row, rows=2, layout=layout)
            plan = build_plan(cfg)
            tag = "per_row=%d/%s" % (per_row, layout)

            # 常量推导
            eq(cfg.row_length, per_row, "%s row_length" % tag)
            eq(cfg.page_count, per_row * 2, "%s page_count" % tag)
            eq(cfg.second_divisor, per_row, "%s second_divisor" % tag)
            if per_row > 4:
                eq(round(cfg.tile_height, 3), 55.686, "%s 5 个按钮高度" % tag)
                eq(round(cfg.tile_width_scale, 4), 0.8, "%s 5 个按钮宽度" % tag)
                eq(cfg.cross_axis, 5, "%s cross_axis" % tag)
            else:
                eq(cfg.tile_height, 74.0, "%s 3/4 个保持原厂高度" % tag)
                eq(cfg.tile_width_scale, 1.0, "%s 3/4 个保持原厂宽度" % tag)
                eq(cfg.cross_axis, 4 if layout == "slot" else per_row, "%s cross_axis" % tag)

            # 首屏高度函数长度
            height_site = [s for s in plan.sites if s.name == "_firstScreenHeight"][0]
            eq(len(height_site.words), FIRST_SCREEN_FN_WORDS, "%s 首屏高度函数长度" % tag)

            # 打补丁
            patched = bytearray(fixture)
            for site in plan.sites:
                for i, word in enumerate(site.words):
                    struct.pack_into("<I", patched, site.addr + 4 * i, word)

            # 直接打 vs 走 profile 打，必须逐字节一致
            via_profile = profiles.apply_text(bytearray(fixture), profiles.render_profile(plan, cfg))
            check(via_profile == patched, "%s profile 往返不一致" % tag)

            # 复刻 shell 版：解析 profile 文本，按 shell 的字节切法写盘
            shell_image = bytearray(fixture)
            for line in profiles.render_profile(plan, cfg).splitlines():
                if not line or line.startswith("#"):
                    continue
                addr_s, word_s = line.split(":")
                off = int(addr_s, 16)
                shell_image[off:off + 4] = shell_word_bytes(word_s)
            check(shell_image == patched, "%s shell 写盘结果与 Python 不一致" % tag)

            # 锚点确实变成目标值
            for site in plan.sites:
                got = struct.unpack_from("<I", patched, site.addr)[0]
                eq(got, site.words[0], "%s %s 落地" % (tag, site.name))

            print("  %-16s row_length=%d page=%d divisor=%d tile=%.1f cross=%d  ->  OK"
                  % (tag, cfg.row_length, cfg.page_count, cfg.second_divisor,
                     cfg.tile_height, cfg.cross_axis))


# --------------------------------------------------------------- 4. v1.3 回归
def test_v13_regression() -> None:
    section("v1.3 行为回归（每排 4 个 / 每页 8 个 / 双排）")
    cfg = PatchConfig(per_row=4, rows=2, layout="slot")
    plan = build_plan(cfg)
    got = {site.addr: site.words[0] for site in plan.sites}
    want = {
        0x1111164: 0xD2800084,   # _buildScreen 每排 4 个
        0x158652C: 0xD2800102,   # 每页 8 个
        0x158654C: 0xD2800102,
        0x1586558: 0xD2800102,
        0x155B03C: 0xD2800100,   # field_27 初值 8
        0x1118888: 0xD2800082,   # 第二屏除数 4
    }
    for addr, word in want.items():
        eq(got.get(addr), word, "v1.3 锚点 0x%x" % addr)

    # 首屏高度语义必须等价于 v1.3：2*74 用「2 排 x 74」
    height = [s for s in plan.sites if s.name == "_firstScreenHeight"][0].words
    eq(height[0], arm64.ldur_d(2, 1, 0x7F), "首屏高度: 先读 scale")
    eq(round(decode_const_prefix(height[1:]), 4), 148.0, "首屏高度常量 2×74")


# --------------------------------------------------------------- 4b. dense 缩放
def test_dense_cells() -> None:
    section("dense 缩放（把「读 74.0」的指令改指向池里 55.686）")
    from bydpatch.plan import DENSE_REFS, POOL_DOUBLES, build_revert_plan

    cfg = PatchConfig(per_row=5, rows=2, layout="slot", dense_cells=True)
    plan = build_plan(cfg)
    by_addr = {s.addr: s.words[0] for s in plan.sites}

    pool = POOL_DOUBLES[float(cfg.dense_tile)]
    want_add = arm64.add_imm(17, 27, (pool >> 12) & 0xFFF, 12)
    for add_addr, ldr_addr, old_add, old_ldr, desc in DENSE_REFS:
        eq(by_addr.get(add_addr), want_add, "%s 基址改到 pp+0x%x" % (desc, pool & ~0xFFF))
        eq(by_addr.get(ldr_addr), arm64.ldr_d_imm(old_ldr & 0x1F, 17, pool & 0xFFF),
           "%s 取值改到 pp+0x%x" % (desc, pool))

    # 不开 dense 时一个都不能动
    plain = {s.addr for s in build_plan(PatchConfig(per_row=5, rows=2, layout="slot")).sites}
    for add_addr, ldr_addr, _, _, desc in DENSE_REFS:
        check(add_addr not in plain, "未开 dense 时不碰 %s 的基址" % desc)
        check(ldr_addr not in plain, "未开 dense 时不碰 %s 的取值" % desc)

    # 还原计划必须覆盖这几个点
    revert = {s.addr: s.words[0] for s in build_revert_plan().sites}
    for add_addr, ldr_addr, old_add, old_ldr, desc in DENSE_REFS:
        eq(revert.get(add_addr), old_add, "还原 %s 基址" % desc)
        eq(revert.get(ldr_addr), old_ldr, "还原 %s 取值" % desc)

    # 尺寸常量本身必须是 74 / 55.686
    from bydpatch.config import BASE_TILE_HEIGHT, DENSE_TILE_VALUE
    eq(BASE_TILE_HEIGHT, 74.0, "原厂单排尺寸 74.0（blutter 还原确认）")
    check(abs(DENSE_TILE_VALUE / BASE_TILE_HEIGHT - 0.7524) < 1e-3, "dense 比值约 0.752")


# --------------------------------------------------------------- 4c. 隐藏卡片
def test_hide_cards() -> None:
    section("隐藏爱车页卡片（智慧生态 / 地图服务）")
    eq(PP_SIZEDBOX_SHRINK, 0x4EF0, "[pp+0x4ef0] = SizedBox.shrink() 单例")

    # 指令编码：ldr x0, [x27, #0x4ef0] = 0xF9677B60（capstone 核对过）
    ldr = arm64.ldr_x_imm(0, 27, 0x4EF0)
    eq(ldr, 0xF9677B60, "ldr x0,[x27,#0x4ef0] 编码")
    eq((ldr >> 10) & 0xFFF, 0x4EF0 // 8, "ldr 的 imm12 = 0x4ef0/8")
    eq((ldr >> 5) & 0x1F, 27, "ldr 的 Rn = x27（PP）")
    try:
        arm64.ldr_x_imm(0, 27, 0x4EF1)
        check(False, "未对齐的 LDR X 偏移应该报错")
    except ValueError:
        check(True, "")

    plan = build_hide_plan(HIDE_KEYS)
    by_addr = {s.addr: s for s in plan.sites}
    eq(len(by_addr), len(HIDE_KEYS), "两个隐藏目标各一个补丁点")

    for key in HIDE_KEYS:
        tgt = HIDE_TARGETS[key]
        site = by_addr[tgt.addr]
        # 长度必须和原厂闭包一致：整段覆盖，不留半条指令
        eq(len(site.words), tgt.size_words, "%s 补丁长度 = 原厂闭包长度" % tgt.label)
        eq(site.words[0], ldr, "%s 第一条 = 取 SizedBox.shrink()" % tgt.label)
        eq(site.words[1], arm64.RET, "%s 第二条 = ret" % tgt.label)
        eq(site.words[2:], [arm64.NOP] * (tgt.size_words - 2), "%s 其余补 NOP" % tgt.label)
        # 原厂指令字必须是「LDP/STP fp,lr + ret 收尾」的闭包，防止锚点写错
        eq(site.expect, list(tgt.originals), "%s expect = 原厂指令字" % tgt.label)
        eq(tgt.originals[0], 0xA9BF79FD, "%s 原厂首条 = stp fp,lr,[sp,#-0x10]!" % tgt.label)
        eq(tgt.originals[-1], arm64.RET, "%s 原厂末条 = ret" % tgt.label)
        print("  %-6s 0x%08x  %d 条 -> %s ..."
              % (key, tgt.addr, tgt.size_words,
                 " ".join("%08x" % w for w in site.words[:2])))

    # 打补丁 → 还原 的往返必须逐字节回到原样
    fixture = make_fixture()
    patched = profiles.apply_text(bytearray(fixture), profiles.render_hide_profile(
        plan, "map", HIDE_TARGETS["map"].label))
    for tgt in HIDE_TARGETS.values():
        got = struct.unpack_from("<I", patched, tgt.addr)[0]
        eq(got, ldr, "%s 落地成 0xf9677b60" % tgt.label)
    # 还原计划里还有别的站点（首屏高度、0x2ae9b0 的历史清理…），fixture 在那几处
    # 本来就是垃圾字节，所以只比「这两个闭包所在的字节区间」。
    reverted = profiles.apply_text(bytearray(patched), profiles.render_revert(build_revert_plan()))
    for tgt in HIDE_TARGETS.values():
        span = slice(tgt.addr, tgt.addr + 4 * tgt.size_words)
        check(reverted[span] == fixture[span],
              "还原 profile 把 %s 的闭包退成原厂字节" % tgt.label)

    # 还原计划必须覆盖这两个闭包的每一条原厂指令
    revert = {s.addr: s.words for s in build_revert_plan().sites}
    for tgt in HIDE_TARGETS.values():
        eq(revert.get(tgt.addr), list(tgt.originals), "还原计划覆盖 %s" % tgt.label)

    # 和布局补丁点绝对不能重叠（否则叠加时会互相覆盖）
    layout_addrs: set[int] = set()
    for per_row in PER_ROW_CHOICES:
        for layout in ("slot", "flow"):
            for dense in (False, True):
                cfg = PatchConfig(per_row=per_row, rows=2, layout=layout, dense_cells=dense)
                for site in build_plan(cfg).sites:
                    layout_addrs.update(site.addr + 4 * i for i in range(site.size_words))
    for tgt in HIDE_TARGETS.values():
        overlap = [a for a in range(tgt.addr, tgt.addr + 4 * tgt.size_words)
                   if a in layout_addrs]
        eq(overlap, [], "%s 与布局补丁点不重叠" % tgt.label)

    # build_plan 能把隐藏点叠进同一份计划（build_patch.py --hide 走这条路）
    combined = build_plan(PatchConfig(per_row=4, rows=2, layout="slot", hide=("ecology",)))
    eq(len([s for s in combined.sites if s.addr == HIDE_TARGETS["ecology"].addr]), 1,
       "build_plan 里带上智慧生态的隐藏点")
    eq(len([s for s in combined.sites if s.addr == HIDE_TARGETS["map"].addr]), 0,
       "没要求时不动地图服务")

    # 参数校验
    try:
        PatchConfig(hide=("banner",))
        check(False, "未知隐藏目标应该报错")
    except ValueError:
        check(True, "")
    eq(PatchConfig(hide=("map",)).hide, ("map",), "hide 参数被规范化成 tuple")


# --------------------------------------------------------------- 5. 边界
def test_edges() -> None:
    section("边界与错误处理")
    # 非法参数
    for bad in (2, 6, 0):
        try:
            PatchConfig(per_row=bad)
            check(False, "per_row=%d 应该报错" % bad)
        except ValueError:
            check(True, "")
    try:
        PatchConfig(layout="grid")
        check(False, "非法 layout 应该报错")
    except ValueError:
        check(True, "")

    # 补丁点重叠检测
    cfg = PatchConfig(per_row=4, extra_sites={0x1111164: 0xD2800084})
    try:
        build_plan(cfg)
        check(False, "重叠补丁点应该报错")
    except ValueError:
        check(True, "")

    # 是否已包含 v1.3 产物的 SHA 常量（文档一致性）
    check(len(V13_PATCHED_SHA256) == 64, "v1.3 产物 SHA 常量格式")


def decode_const_prefix(words: list[int]) -> float:
    """从 MOVZ/MOVK 前缀里还原双精度常量（遇到 FMOV 即停）。"""
    bits = 0
    for w in words:
        if not (is_movz(w) or is_movk(w)):
            break
        imm = (w >> 5) & 0xFFFF
        sh = ((w >> 21) & 3) * 16
        if is_movz(w):
            bits = imm << sh
        else:
            bits = (bits & ~(0xFFFF << sh)) | (imm << sh)
    return struct.unpack("<d", struct.pack("<Q", bits & 0xFFFFFFFFFFFFFFFF))[0]


def main() -> int:
    test_encoder()
    test_combinations()
    test_v13_regression()
    test_dense_cells()
    test_hide_cards()
    test_edges()
    print("\n" + "=" * 60)
    if FAILS:
        print("自检失败 %d / %d 项：" % (len(FAILS), CHECKS))
        for f in FAILS:
            print("  ✗ %s" % f)
        return 1
    print("自检通过：%d 项全部 OK" % CHECKS)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
