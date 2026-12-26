"""补丁点表 + 补丁计划生成。

补丁点全部来自对 BYD App 9.19.0 `libapp.so` 的静态分析（地址是文件偏移）：

| 地址        | 函数                          | 作用                                   |
| ----------- | ----------------------------- | -------------------------------------- |
| 0x1111164   | `_buildScreen`                | 每排单元数（原厂取 field_7，值 4）      |
| 0x158652c   | `_calculateFirstScreenCount`  | 窄屏每页容量（原厂 3）                  |
| 0x158654c   | `_calculateFirstScreenCount`  | 宽屏每页容量（原厂 6）                  |
| 0x1586558   | `_calculateFirstScreenCount`  | 默认每页容量（原厂 4）                  |
| 0x155b03c   | `_QuickControlCellState` 构造 | field_27 / 每页容量初值（原厂 4）       |
| 0x1118888   | `_secondScreenHeight`         | 第二屏行数除数（原厂取 field_27）       |
| 0x1118a08   | `_firstScreenHeight`          | 首屏高度（0x4c 字节，整函数重写）       |
| 0x10f82e4   | WidgetRegistry 注册闭包        | 隐藏「智慧生态」卡片（整段换成返回 SizedBox）|
| 0x10f82b8   | WidgetRegistry 注册闭包        | 隐藏「地图服务」卡片（同上）            |

`ANCHORS` 里带 `expect` 的站点在打补丁前会校验原厂指令字，防止补到别的版本上。
`_firstScreenHeight` 整函数被覆盖，没有可用于校验的原厂字，靠整个文件的 SHA256 兜底。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import struct

from . import arm64
from .config import BASE_TILE_HEIGHT, DENSE_TILE_VALUE, PatchConfig

# 6 个锚点的原厂指令字（= 打补丁前在这些地址上本该有的值）
ANCHOR_ORIGINALS = (
    ("_buildScreen 每排单元数", 0x1111164, 0xF8427064),
    ("_calculateFirstScreenCount/窄屏", 0x158652C, 0xD2800062),
    ("_calculateFirstScreenCount/宽屏", 0x158654C, 0xD28000C2),
    ("_calculateFirstScreenCount/默认", 0x1586558, 0xD2800082),
    ("field_27 初值", 0x155B03C, 0xD2800080),
    ("_secondScreenHeight 行数除数", 0x1118888, 0xF8427022),
)

# _firstScreenHeight 的可用长度：0x4c 字节 = 19 条指令
FIRST_SCREEN_FN_OFFSET = 0x1118A08
FIRST_SCREEN_FN_WORDS = 19

# 5 个按钮时缩 cell：把「读 74.0」的那两条指令改成读池里另一个更小的 double。
#
# 原厂：`add x17, PP, #0x37, lsl #12` + `ldr dN, [x17, #0xfe0]`  → PP+0x37FE0 = double(74)
# 目标：`add x17, PP, #0x88, lsl #12` + `ldr dN, [x17, #0x430]`  → PP+0x88430 = double(55.686)
#
# 由 blutter 还原出来的真实代码确认（qc_item_widget.dart）：
#   tile = AppSizing.factorOf() × 74   →   Container(width: tile, height: tile)
# 55.686 / 74 = 0.7524，即缩到约 75%。改的是"引用哪个常量"、不是常量本身，
# 所以没有副作用（那个 74 别的代码也在用，我们只换自己这几条指令的指向）。
DENSE_POOL_OFFSET = 0x88430          # pp+0x88430 → double(55.686)
DENSE_TILE_VALUE = 55.686

# 池里现成的、可以当「按钮边长」的 double（值 → 池偏移），由 blutter 的 pp.txt 列出。
POOL_DOUBLES = {
    50.0: 0x5DC8,
    52.0: 0x56380,
    54.0: 0x7BD08,
    55.0: 0x2DA20,
    55.686: 0x88430,
    56.0: 0x390C8,
    58.0: 0x392B0,
    60.0: 0x67B8,
    61.896: 0x972B8,      # 74 × 0.836
    62.0: 0xDB20,
    62.5: 0x3D498,
    63.0: 0x5D5C8,
    63.66197723675813: 0x5DD0,
    64.0: 0x42B38,
    65.0: 0x6C50,
    66.0: 0x805B8,
    70.0: 0x6C40,
    72.0: 0x37040,
    74.0: 0x37FE0,
}

# 紧凑布局的三处：
#   ALIGN   —— _buildRow 里给 Row 挑 MainAxisAlignment，原厂不满一行时用 spaceBetween（拉开），改成 start
#   SPACING —— 按钮之间的间距 = 16 × scale
#   ICON_GAP—— 图标与文字的间隔 = 6 × scale（qc_item_widget 里那个 SizedBox）
ALIGN_SITE = 0x111187C
ALIGN_ORIGINAL = 0xF9461421          # ldr x1, [x1, #0xc28] → MainAxisAlignment.spaceBetween
ALIGN_START_WORD = 0xF945C421        # ldr x1, [x1, #0xb88] → MainAxisAlignment.start
SPACING_SITE = 0x1111128
SPACING_ORIGINAL = 0x1E661001        # fmov d1, #16.0
ICON_GAP_SITE = 0x1141A1C
ICON_GAP_ORIGINAL = 0x1E631001       # fmov d1, #6.0

DENSE_REFS = (
    # (add 地址, ldr 地址, 原 add 字, 原 ldr 字, 说明)
    (0x111112C, 0x1111130, 0x9140DF71, 0xFD47F220, "_buildScreen 首屏尺寸"),
    (0x11188CC, 0x11188D0, 0x9140DF71, 0xFD47F220, "_secondScreenHeight"),
    # qc_item_widget 里一共三处读 74：两个 Container 的 width/height、一个圆角半径。
    # 之前只改了第一处，所以宽度变了、高度没变（高度来自 0x1141f50 那处）。
    (0x1141DD8, 0x1141DDC, 0x9140DF71, 0xFD47F222, "按钮方块 Container#1"),
    (0x1141EF4, 0x1141EF8, 0x9140DF71, 0xFD47F222, "按钮圆角半径"),
    (0x1141F50, 0x1141F54, 0x9140DF71, 0xFD47F221, "按钮方块 Container#2（高度来源）"),
)

# 9.19.0 官方 libapp.so 里 _firstScreenHeight 的原厂函数体（19 条）。
# 有了它就能把补丁版「就地还原」成原版，不再依赖 25MB 备份文件。
ORIGINAL_FIRST_SCREEN_BODY = [
    0x9140DF71, 0xFD47F221, 0xFC47F022, 0x1E610843, 0x37200142,
    0x1E641004, 0x1E629001, 0x1E640845, 0x1E652866, 0x1E610845,
    0x1E6528C1, 0x1E642825, 0x4EA51CA1, 0x14000002, 0x4EA31C61,
    0xFC453023, 0x1E620864, 0x1E642820, 0xD65F03C0,
]

# --------------------------------------------------------------------- 隐藏卡片
# 爱车页的卡片由 `package:icar/core/widget_registry.dart` 里的 WidgetRegistry 按
# className 创建：配置里出现哪个 className，`WidgetRegistry::create`（0xf19060）
# 就从表里取出对应的匿名闭包调用它。所以「不让某张卡片出现」的最短路径是：
# 把那个闭包整段换掉，让它直接返回 SizedBox.shrink() —— 卡片连 State 都不会创建
# （也就不会去拉智慧生态的设备列表、不会建地图的 PlatformView）。
#
# 返回的那个单例在对象池里：[pp+0x4ef0] = Obj!SizedBox（width/height 都是 null）。
# 这不是我们发明的语义：`_SmartEcologyCellState::build`（0x1142d1c）在
# smartEcologyVisibleProvider 为 false 时走的正是
#   0x1142f90: ldr x0, [x27, #0x4ef0]  ; 之后 LeaveFrame + ret
# 也就是「官方支持的不可见状态 = 返回这个单例」。
PP_REG = 27                  # x27 = PP（Dart AOT 对象池基址）
PP_SIZEDBOX_SHRINK = 0x4EF0  # [pp+0x4ef0] = SizedBox.shrink()
HIDE_STUB_HEAD = (arm64.ldr_x_imm(0, PP_REG, PP_SIZEDBOX_SHRINK), arm64.RET)


@dataclass(frozen=True)
class HideTarget:
    """一张可以隐藏的卡片：注册闭包的地址 + 原厂指令字。"""

    key: str
    label: str
    widget_type: str
    addr: int
    originals: tuple[int, ...]

    @property
    def size_words(self) -> int:
        return len(self.originals)

    @property
    def words(self) -> list[int]:
        """整段换成「取池里的 SizedBox.shrink() 然后 ret」，其余补 NOP。"""
        stub = list(HIDE_STUB_HEAD)
        return stub + [arm64.NOP] * (self.size_words - len(stub))


HIDE_TARGETS: dict[str, HideTarget] = {
    # IcardWidgeSmartEcologyCell → SmartEcologyCell()          6 条指令
    "ecology": HideTarget(
        key="ecology",
        label="智慧生态",
        widget_type="IcardWidgeSmartEcologyCell",
        addr=0x10F82E4,
        originals=(0xA9BF79FD, 0xAA0F03FD, 0x94000004, 0xAA1D03EF, 0xA8C179FD, 0xD65F03C0),
    ),
    # IcardWidgeMapServiceCell → MapServiceIcarWidget(config)  8 条指令
    "map": HideTarget(
        key="map",
        label="地图服务",
        widget_type="IcardWidgeMapServiceCell",
        addr=0x10F82B8,
        originals=(0xA9BF79FD, 0xAA0F03FD, 0x94000006, 0xF9400BA1,
                   0xB800B001, 0xAA1D03EF, 0xA8C179FD, 0xD65F03C0),
    ),
}

HIDE_KEYS = tuple(HIDE_TARGETS)


def hide_profile_name(key: str) -> str:
    """模块里隐藏功能的 profile 文件名，例如 hide-ecology。"""
    if key not in HIDE_TARGETS:
        raise ValueError("未知的隐藏目标: %r（可用 %s）" % (key, ", ".join(HIDE_KEYS)))
    return "hide-" + key


@dataclass
class PatchSite:
    """一个 4 字节补丁点。"""

    name: str
    addr: int
    words: list[int]
    expect: list[int] | None = None
    note: str = ""
    optional: bool = False

    @property
    def size_words(self) -> int:
        return len(self.words)


@dataclass
class PatchPlan:
    sites: list[PatchSite] = field(default_factory=list)
    cfg: PatchConfig | None = None

    def add(self, site: PatchSite) -> None:
        self.sites.append(site)

    def iter_words(self):
        """展开成 (地址, 指令字) 序列，供 profile 生成使用。"""
        for site in self.sites:
            for i, word in enumerate(site.words):
                yield site.addr + 4 * i, word

    def words_at(self) -> dict[int, int]:
        return {addr: word for addr, word in self.iter_words()}

    @property
    def replaced_bytes(self) -> int:
        return 4 * sum(site.size_words for site in self.sites)


# --------------------------------------------------------------------- 首屏高度
def first_screen_height_body(cfg: PatchConfig) -> list[int]:
    """生成 `_firstScreenHeight` 的新函数体。

    语义与 v1.3 完全一致，只是把「2*74」换成「排数*单按钮高度」：

        height = rows*tile_height*scale + 16*scale + 13*scale + 8 + field_53*scale

    v1.3 是 148.0 写死在常量池里乘 2；5 个按钮要按 4/5 缩小，148.0 变成 118.4，
    常量池里没有这个值，于是直接把 double 位模式用 MOVZ/MOVK 装进 x5 再 FMOV。
    """
    total = float(cfg.rows) * float(cfg.tile_height)
    words: list[int] = []
    words.append(arm64.ldur_d(2, 1, 0x7F))          # d2 = scale
    words += arm64.fmov_d_from_double(1, total)     # d1 = rows*tile_height
    words.append(arm64.fmul_d(3, 2, 1))             # d3 = total*scale
    words.append(arm64.fmov_imm_d(5, 16.0))
    words.append(arm64.fmul_d(6, 2, 5))             # 16*scale
    words.append(arm64.fadd_d(3, 3, 6))
    words.append(arm64.fmov_imm_d(5, 13.0))
    words.append(arm64.fmul_d(6, 2, 5))             # 13*scale
    words.append(arm64.fadd_d(3, 3, 6))
    words.append(arm64.fmov_imm_d(5, 8.0))
    words.append(arm64.fadd_d(3, 3, 5))             # + 8
    words.append(arm64.ldur_d(6, 1, 0x53))          # field_53
    words.append(arm64.fmul_d(6, 6, 2))             # field_53*scale
    words.append(arm64.fadd_d(0, 3, 6))
    words.append(arm64.RET)

    if len(words) > FIRST_SCREEN_FN_WORDS:
        raise ValueError(
            "首屏高度函数需要 %d 条指令，超出 %d 条预算；请减少排数或改用其它 tile_height"
            % (len(words), FIRST_SCREEN_FN_WORDS))
    words += [arm64.NOP] * (FIRST_SCREEN_FN_WORDS - len(words))
    return words


# --------------------------------------------------------------------- 计划
def build_hide_plan(keys) -> PatchPlan:
    """只含「隐藏卡片」补丁点的计划（独立 profile 用，不含布局补丁）。"""
    plan = PatchPlan()
    for key in keys:
        if key not in HIDE_TARGETS:
            raise ValueError("未知的隐藏目标: %r（可用 %s）" % (key, ", ".join(HIDE_KEYS)))
        tgt = HIDE_TARGETS[key]
        plan.add(PatchSite(
            name="隐藏卡片: %s（%s）" % (tgt.label, tgt.widget_type),
            addr=tgt.addr,
            words=tgt.words,
            expect=list(tgt.originals),
            note="返回 [pp+0x%x] SizedBox.shrink()" % PP_SIZEDBOX_SHRINK,
        ))
    return plan


def build_plan(cfg: PatchConfig) -> PatchPlan:
    plan = PatchPlan(cfg=cfg)

    plan.add(PatchSite(
        name="_buildScreen 每排单元数",
        addr=0x1111164,
        words=[arm64.movz(4, cfg.row_length)],
        expect=[0xF8427064],
        note="row_length=%d" % cfg.row_length,
    ))

    for name, addr, expect in (
        ("_calculateFirstScreenCount/窄屏", 0x158652C, 0xD2800062),
        ("_calculateFirstScreenCount/宽屏", 0x158654C, 0xD28000C2),
        ("_calculateFirstScreenCount/默认", 0x1586558, 0xD2800082),
    ):
        plan.add(PatchSite(
            name=name,
            addr=addr,
            words=[arm64.movz(2, cfg.page_count)],
            expect=[expect],
            note="page_count=%d" % cfg.page_count,
        ))

    plan.add(PatchSite(
        name="field_27 初值",
        addr=0x155B03C,
        words=[arm64.movz(0, cfg.page_count)],
        expect=[0xD2800080],
        note="page_count=%d" % cfg.page_count,
    ))

    plan.add(PatchSite(
        name="_secondScreenHeight 行数除数",
        addr=0x1118888,
        words=[arm64.movz(2, cfg.second_divisor)],
        expect=[0xF8427022],
        note="divisor=%d" % cfg.second_divisor,
    ))

    plan.add(PatchSite(
        name="_firstScreenHeight",
        addr=FIRST_SCREEN_FN_OFFSET,
        words=first_screen_height_body(cfg),
        expect=None,
        note="%d 排 x %.2f" % (cfg.rows, cfg.tile_height),
    ))

    # 可选：列数补丁点（决定按钮宽度）。3 个按钮要保持原厂宽度就必须绑这个点，
    # 否则 3 列均分会把按钮拉宽。地址需自行逆向确认后用 --cross-axis-site 传入。
    if cfg.cross_axis_site is not None:
        plan.add(PatchSite(
            name="列数（按钮宽度）",
            addr=cfg.cross_axis_site,
            words=[arm64.movz(0, cfg.cross_axis)],
            expect=None,
            note="cross_axis=%d" % cfg.cross_axis,
            optional=True,
        ))

    # 可选：5 个按钮时把 cell 尺寸缩小 —— 把「读 74.0」的指令改指向池里更小的 double。
    if cfg.dense_cells:
        pool = POOL_DOUBLES[float(cfg.dense_tile)]
        new_add = arm64.add_imm(17, 27, (pool >> 12) & 0xFFF, 12)
        for add_addr, ldr_addr, old_add, old_ldr, desc in DENSE_REFS:
            rt = old_ldr & 0x1F
            plan.add(PatchSite(
                name="dense: %s 改常量基址" % desc,
                addr=add_addr,
                words=[new_add],
                expect=[old_add],
                note="pp+0x%x" % (pool & ~0xFFF),
            ))
            plan.add(PatchSite(
                name="dense: %s 取新常量" % desc,
                addr=ldr_addr,
                words=[arm64.ldr_d_imm(rt, 17, pool & 0xFFF)],
                expect=[old_ldr],
                note="double(%.3f) = 74 × %.3f" % (cfg.dense_tile, cfg.dense_tile / 74.0),
            ))

    # 可选：紧凑布局 —— 第二排不满时靠左、按钮之间收紧、图标和文字靠近
    if cfg.align_start:
        plan.add(PatchSite(
            name="compact: 不满一行时靠左（start）",
            addr=ALIGN_SITE,
            words=[ALIGN_START_WORD],
            expect=[ALIGN_ORIGINAL],
            note="MainAxisAlignment.spaceBetween → start",
        ))
    if cfg.compact:
        plan.add(PatchSite(
            name="compact: 按钮间距 %.1f" % cfg.row_spacing,
            addr=SPACING_SITE,
            words=[arm64.fmov_imm_d(1, float(cfg.row_spacing))],
            expect=[SPACING_ORIGINAL],
            note="原厂 16.0",
        ))
        plan.add(PatchSite(
            name="compact: 图标文字间隔 %.1f" % cfg.icon_gap,
            addr=ICON_GAP_SITE,
            words=[arm64.fmov_imm_d(1, float(cfg.icon_gap))],
            expect=[ICON_GAP_ORIGINAL],
            note="原厂 6.0",
        ))

    for addr, word in sorted(cfg.extra_sites.items()):
        plan.add(PatchSite(
            name="附加补丁 0x%x" % addr,
            addr=addr,
            words=[word],
            expect=None,
            note="手写指令字",
            optional=True,
        ))

    # 可选：隐藏爱车页卡片 —— 把 WidgetRegistry 里那两个注册闭包换成
    # 「返回 SizedBox.shrink()」，卡片不再被实例化。
    for site in build_hide_plan(getattr(cfg, "hide", ())).sites:
        plan.add(site)

    # 重叠检查：任何两个站点不能落在同一批字节上
    seen: dict[int, str] = {}
    for site in plan.sites:
        for i in range(site.size_words):
            addr = site.addr + 4 * i
            if addr in seen:
                raise ValueError("补丁点重叠：0x%x 同时属于 %s 和 %s" % (addr, seen[addr], site.name))
            seen[addr] = site.name
    return plan


def build_revert_plan() -> PatchPlan:
    """还原计划：把任意一档补丁就地写回原厂字节（不需要 25MB 原始备份）。

    所有补丁点写的都是绝对指令字，所以只要文件是 9.19.0 且被本模块（或 v1.3）
    改过，把这 25 个字写回去就得到原版，结果可以用 SHA256 直接验证。
    """
    plan = PatchPlan()
    for name, addr, word in ANCHOR_ORIGINALS:
        plan.add(PatchSite(name="还原 " + name, addr=addr, words=[word], note="原厂"))
    plan.add(PatchSite(
        name="还原 _firstScreenHeight",
        addr=FIRST_SCREEN_FN_OFFSET,
        words=list(ORIGINAL_FIRST_SCREEN_BODY),
        note="原厂函数体",
    ))
    # 历史遗留：v1.13/v1.14 那版 dense 写坏过 0x2AE9B0 这个 double（当成池条目，
    # 实际不是）。还原时必须一并写回原厂字节，否则会留下"代码是原厂、常量被改过"
    # 的混合态 —— 模块认不出来，界面看着像补丁没生效。
    plan.add(PatchSite(
        name="还原历史遗留常量 0x2AE9B0",
        addr=0x2AE9B0,
        words=[0x425F4948, 0x40535449],
        note="原厂 77.316971（与本模块的功能无关，仅清理）",
    ))

    # 紧凑布局的三处也要还原
    plan.add(PatchSite(name="还原 compact 对齐", addr=ALIGN_SITE,
                       words=[ALIGN_ORIGINAL], note="原厂 spaceBetween"))
    plan.add(PatchSite(name="还原 compact 按钮间距", addr=SPACING_SITE,
                       words=[SPACING_ORIGINAL], note="原厂 16.0"))
    plan.add(PatchSite(name="还原 compact 图标间隔", addr=ICON_GAP_SITE,
                       words=[ICON_GAP_ORIGINAL], note="原厂 6.0"))

    # 如果开过 dense 缩放，那三处「改常量引用」的指令也要还原
    for add_addr, ldr_addr, old_add, old_ldr, desc in DENSE_REFS:
        plan.add(PatchSite(
            name="还原 dense: %s 基址" % desc, addr=add_addr,
            words=[old_add], note="原厂",
        ))
        plan.add(PatchSite(
            name="还原 dense: %s 取值" % desc, addr=ldr_addr,
            words=[old_ldr], note="原厂 74.0",
        ))

    # 隐藏卡片：两个注册闭包整段写回原厂指令（含被 NOP 填掉的那几条）
    for tgt in HIDE_TARGETS.values():
        plan.add(PatchSite(
            name="还原 隐藏卡片: %s（%s）" % (tgt.label, tgt.widget_type),
            addr=tgt.addr,
            words=list(tgt.originals),
            note="原厂注册闭包",
        ))
    return plan
