"""逐字补丁 profile 的生成、解析与应用。

为什么不用整份 25MB 的 `libapp_patched.so`：一份 .so 就是 25MB，3 个档位 ×
2 种布局 = 6 份 ≈ 150MB，模块包根本装不下。而一次补丁只改 25 条指令左右，
所以模块里只放「地址:指令字」的文本 profile（每个几百字节），开机时用 dd
按字写回，既省体积又能在手机上直接切换档位。

profile 行的指令字是「内存里的 32 位字」，写盘时必须按小端展开成 4 字节。
`scripts/apply_profile.py` 和 `module/post-fs-data.sh` 都按同一规则写盘，
`scripts/selftest.py` 会校验两者逐字节一致。
"""
from __future__ import annotations

import re
import struct

from .config import PatchConfig
from .plan import PatchPlan

LINE_RE = re.compile(r"^([0-9a-fA-F]{1,10}):([0-9a-fA-F]{8})$")
HEADER_PREFIX = "#"


def word_bytes(word: int) -> bytes:
    """32 位指令字 → 磁盘上的 4 字节（小端）。"""
    return struct.pack("<I", word & 0xFFFFFFFF)


def _render(plan: PatchPlan, header: list[str]) -> str:
    lines = list(header)
    for site in plan.sites:
        lines.append("# %s @ 0x%x" % (site.name, site.addr))
        for i, word in enumerate(site.words):
            lines.append("%x:%08x" % (site.addr + 4 * i, word))
    return "\n".join(lines) + "\n"


def render_profile(plan: PatchPlan, cfg: PatchConfig) -> str:
    header = [
        "# byd-double-row-btn patch profile（模块运行期用 dd 按字写回）",
        "# per_row=%d rows=%d layout=%s dense=%d" % (cfg.per_row, cfg.rows, cfg.layout, int(cfg.dense)),
        "# row_length=%d page_count=%d second_divisor=%d tile_height=%.6f cross_axis=%d"
        % (cfg.row_length, cfg.page_count, cfg.second_divisor, cfg.tile_height, cfg.cross_axis),
        "# words=%d bytes=%d" % (sum(1 for _ in plan.iter_words()), plan.replaced_bytes),
    ]
    return _render(plan, header)


def render_hide_profile(plan: PatchPlan, key: str, label: str) -> str:
    """隐藏功能单独一份 profile：和布局 profile 地址不重叠，能独立开关。"""
    header = [
        "# 隐藏爱车页卡片：%s（%s）" % (label, key),
        "# 作用：把 WidgetRegistry 里对应 className 的注册闭包换成",
        "#       ldr x0, [x27, #0x4ef0]（= SizedBox.shrink() 单例）+ ret",
        "# 与布局 profile 互不影响，开机时先写布局、再叠这一份",
        "# words=%d bytes=%d" % (sum(1 for _ in plan.iter_words()), plan.replaced_bytes),
    ]
    return _render(plan, header)


def render_revert(plan: PatchPlan) -> str:
    """还原 profile：纯地址:指令字，和补丁 profile 同格式，shell 侧不用改。"""
    lines = [
        "# revert profile：把 BYD App 9.19.0 的 libapp.so 还原成原版",
        "# 用途：切档位时先把文件退回原厂字节、卸载时还原、以及 v1.3 迁移",
        "# words=%d bytes=%d" % (sum(1 for _ in plan.iter_words()), plan.replaced_bytes),
    ]
    for site in plan.sites:
        for i, word in enumerate(site.words):
            lines.append("%x:%08x" % (site.addr + 4 * i, word))
    return "\n".join(lines) + "\n"


def parse_profile(text: str) -> list[tuple[int, int]]:
    pairs: list[tuple[int, int]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(HEADER_PREFIX):
            continue
        m = LINE_RE.match(line)
        if not m:
            raise ValueError("无法解析 profile 行: %r" % raw)
        pairs.append((int(m.group(1), 16), int(m.group(2), 16)))
    if not pairs:
        raise ValueError("profile 里没有任何补丁字")
    return pairs


def apply_pairs(data: bytearray, pairs: list[tuple[int, int]]) -> bytearray:
    for addr, word in pairs:
        if addr + 4 > len(data):
            raise ValueError("补丁地址越界: 0x%x" % addr)
        data[addr:addr + 4] = word_bytes(word)
    return data


def apply_text(data: bytearray, text: str) -> bytearray:
    return apply_pairs(data, parse_profile(text))
