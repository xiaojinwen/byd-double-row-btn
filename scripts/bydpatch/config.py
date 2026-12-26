"""补丁参数模型：把「每排几个 / 几排 / 占位还是顺排」翻译成机器码常量。

v1.3 把一切都写死成 4（每排 4 个、每页 8 个），这里全部改成由 `PatchConfig`
推导。推导结果集中打印在 `describe()` 里，出问题时一眼能看出是哪个常量错了。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import struct

# 原厂单排尺寸 = 74.0。这不是猜的：blutter 还原出 qc_item_widget.dart 里
#   tile = AppSizing.factorOf() × 74.0   →   Container(width: tile, height: tile)
# 而池条目 [pp+0x37fe0] 就是 double(74)（0x4052800000000000）。
BASE_TILE_HEIGHT_BITS = (0x00000000, 0x40528000)   # 74.0
BASE_TILE_HEIGHT = 74.0

# 5 个按钮时改用池里另一个 double：[pp+0x88430] = double(55.686)
# 55.686 / 74 = 0.7524，即缩到约 75%。
DENSE_TILE_VALUE = 55.686

LAYOUTS = ("slot", "flow")
PER_ROW_CHOICES = (3, 4, 5)

# 可以隐藏的爱车页卡片（见 plan.HIDE_TARGETS）
HIDE_CHOICES = ("ecology", "map")


@dataclass
class PatchConfig:
    """一次补丁的全部输入参数。"""

    per_row: int = 4          # 每排按钮数：3 / 4 / 5
    rows: int = 2             # 排数：双排 = 2
    layout: str = "slot"      # slot=占位（每排槽位固定，少一个不会挤动别人）/ flow=顺排
    # --- 以下留空表示自动推导 ---
    row_length: int | None = None       # _buildScreen 每排单元数
    page_count: int | None = None       # _calculateFirstScreenCount 每页容量
    second_divisor: int | None = None   # _secondScreenHeight 的行数除数
    tile_height: float | None = None    # 单个按钮高度（原厂 74.0）
    cross_axis: int | None = None       # 列数（决定按钮宽度），仅 slot 用
    dense_cells: bool = False           # 5 个时把按钮方块缩小（改常量引用）
    dense_tile: float = 55.686          # 按钮边长用池里哪个 double（55.686/74 = 75%；52 会挤到图标溢出）
    compact: bool = False               # 紧凑：缩小按钮间距和图标文字间隔
    align_start: bool = False           # 不满一行时靠左（原厂 spaceBetween）
    row_spacing: float = 8.0            # 按钮之间的间距（原厂 16）
    icon_gap: float = 4.0               # 图标与文字的间隔（原厂 6）
    extra_sites: dict[int, int] = field(default_factory=dict)
    # 隐藏爱车页卡片：()=都不隐，("ecology",)/("map",)/两者都要
    hide: tuple[str, ...] = ()
    # --- 输出用 ---
    cross_axis_site: int | None = None  # 可选的列数补丁点，需自行 RE 得到

    def __post_init__(self) -> None:
        if self.per_row not in PER_ROW_CHOICES:
            raise ValueError("每排按钮数只支持 %s，收到 %r" % (PER_ROW_CHOICES, self.per_row))
        if self.rows not in (1, 2, 3):
            raise ValueError("排数只支持 1/2/3，收到 %r" % self.rows)
        if self.layout not in LAYOUTS:
            raise ValueError("布局只支持 %s，收到 %r" % (LAYOUTS, self.layout))
        if self.dense_cells and not 0 <= self.dense_tile <= 200:
            raise ValueError("dense_tile 不合法: %r" % self.dense_tile)
        self.hide = tuple(self.hide)
        for key in self.hide:
            if key not in HIDE_CHOICES:
                raise ValueError("隐藏目标只支持 %s，收到 %r" % (HIDE_CHOICES, key))
        self._derive()

    # ------------------------------------------------------------------ 推导
    def _derive(self) -> None:
        dense = self.per_row > 4
        # 每排单元数：直接就是按钮数
        if self.row_length is None:
            self.row_length = self.per_row
        # 5 个的时候按钮必须缩小，否则一行放不下：宽度按 4/5 缩，高度跟着缩
        if self.tile_height is None:
            self.tile_height = (BASE_TILE_HEIGHT if not dense else self.dense_tile)
        # 每页容量 = 每排 * 排数（占位/顺排都一样：容量固定，不随启用数量变化）
        if self.page_count is None:
            self.page_count = self.per_row * self.rows
        # 第二屏高度按“每排几个”切行
        if self.second_divisor is None:
            self.second_divisor = self.row_length
        # 列数：占位布局下 3 个按钮也按原厂 4 列排，槽位宽度才不会被拉宽
        if self.cross_axis is None:
            self.cross_axis = max(self.per_row, 4) if self.layout == "slot" else self.per_row

        for name, val in (
            ("row_length", self.row_length),
            ("page_count", self.page_count),
            ("second_divisor", self.second_divisor),
        ):
            if not 0 <= val <= 0xFFFF:
                raise ValueError("%s 超出 MOVZ 立即数范围: %d" % (name, val))

    # ------------------------------------------------------------------ 查询
    @property
    def dense(self) -> bool:
        return self.per_row > 4

    @property
    def tile_width_scale(self) -> float:
        """按钮宽度相对原厂的比例（3/4 个 = 1.0，5 个 = 0.8）。"""
        return 1.0 if not self.dense else 4.0 / self.per_row

    @property
    def uses_cross_axis_site(self) -> bool:
        return self.cross_axis_site is not None

    def describe(self) -> str:
        lines = [
            "每排按钮数      : %d" % self.per_row,
            "排数            : %d（每页 %d 个）" % (self.rows, self.page_count),
            "布局            : %s" % ("占位（槽位固定）" if self.layout == "slot" else "顺排"),
            "_buildScreen 行 : %d" % self.row_length,
            "页容量          : %d" % self.page_count,
            "第二屏除数      : %d" % self.second_divisor,
            "首屏总高        : %.2f*scale + 16*scale + 13*scale + 8 + f53*scale"
            % (self.rows * self.tile_height),
        ]
        if self.dense:
            if self.dense_cells:
                lines.append("按钮尺寸        : 列数 %d + 方块边长 %.2f（原厂 74，比值 %.3f）"
                             % (self.per_row, self.dense_tile, self.dense_tile / 74.0))
            else:
                lines.append("按钮尺寸        : 列数已改为 %d，但方块没缩（加 --dense-cells 开启）"
                             % self.per_row)
        else:
            lines.append("按钮尺寸        : 保持原厂（列数 %d）" % self.per_row)
        if self.compact:
            lines.append("紧凑布局        : 不满一行时靠左(start) / 按钮间距 %.1f（原厂 16）"
                         " / 图标文字间隔 %.1f（原厂 6）"
                         % (self.row_spacing, self.icon_gap))
        if self.layout == "slot":
            if self.uses_cross_axis_site:
                lines.append("列数补丁        : 0x%x -> %d" % (self.cross_axis_site, self.cross_axis))
            elif self.per_row < 4:
                lines.append("列数补丁        : 未绑定 —— %d 个按钮会按 %d 列均分，比原厂宽"
                             % (self.per_row, self.per_row))
            else:
                lines.append("列数补丁        : 未绑定（%d 个时按 %d 列，与原厂一致）"
                             % (self.per_row, self.per_row))
        for addr, word in sorted(self.extra_sites.items()):
            lines.append("附加补丁        : 0x%x -> 0x%08x" % (addr, word))
        if self.hide:
            from .plan import HIDE_TARGETS  # 延迟导入，避免循环引用
            lines.append("隐藏卡片        : %s" % "、".join(
                HIDE_TARGETS[k].label for k in self.hide))
        else:
            lines.append("隐藏卡片        : 无（智慧生态 / 地图服务 都显示）")
        return "\n".join(lines)

def profile_name(cfg: PatchConfig) -> str:
    """模块里 profile 文件名，例如 per-row5-slot-2r。"""
    return "per-row%d-%s-%dr" % (cfg.per_row, cfg.layout, cfg.rows)
