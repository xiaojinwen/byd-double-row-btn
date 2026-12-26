#!/usr/bin/env python3
"""生成模块用的逐字补丁 profile（不需要原版 libapp.so）。

    python3 gen_profiles.py [--out module/profiles] [--rows 2]

每个 profile 只有几百字节，手机上 dd 按字写回即可，模块包因此不需要携带
25MB 的 libapp_patched.so。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bydpatch import (  # noqa: E402
    HIDE_KEYS,
    HIDE_TARGETS,
    PatchConfig,
    build_hide_plan,
    build_plan,
    build_revert_plan,
    hide_profile_name,
    render_hide_profile,
    render_profile,
    render_revert,
)
from bydpatch.config import LAYOUTS, PER_ROW_CHOICES, profile_name  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="生成 BYD 车控补丁 profile")
    p.add_argument("--out", default=str(REPO_ROOT / "module" / "profiles"))
    p.add_argument("--rows", type=int, nargs="*", default=[1, 2, 3],
                   help="要生成哪些排数，默认 1 2 3（设置页三个选项都要有对应 profile）")
    args = p.parse_args(argv)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    written = 0
    index_lines = [
        "# 由 scripts/gen_profiles.py 生成，请勿手改",
        "# name  per_row  rows  layout  words",
    ]
    for rows in args.rows:
        for per_row in PER_ROW_CHOICES:
            for layout in LAYOUTS:
                cfg = PatchConfig(per_row=per_row, rows=rows, layout=layout)
                plan = build_plan(cfg)
                name = profile_name(cfg)
                text = render_profile(plan, cfg)
                path = out_dir / (name + ".txt")
                # 必须写 LF，不能走 Windows 的 CRLF：手机上 shell 按行读，
                # 行尾的 \r 会被当成指令字的一部分，写盘就错位了。
                path.write_bytes(text.encode("utf-8"))
                words = sum(1 for _ in plan.iter_words())
                index_lines.append("%s\t%d\t%d\t%s\t%d" % (name, per_row, rows, layout, words))
                print("%-24s %5d 字节  %3d 条指令  每排 %d 个 / %d 排"
                      % (name, len(text.encode()), words, per_row, rows))
                written += 1

                # 5 个按钮的额外档位：cell 主尺寸也缩小
                if per_row >= 5:
                    # 5 个时：方块 70（原厂 74 的 95%）、图标文字间隔 5（原厂 6）。
                    # 横向间隙不用单独调：Row 把剩余宽度均分，卡片越大间隙越小。
                    dcfg = PatchConfig(per_row=per_row, rows=rows, layout=layout,
                                       dense_cells=True, dense_tile=70.0,
                                       compact=True, row_spacing=8.0, icon_gap=5.0)
                    dplan = build_plan(dcfg)
                    dname = profile_name(dcfg) + "-dense"
                    dtext = render_profile(dplan, dcfg)
                    (out_dir / (dname + ".txt")).write_bytes(dtext.encode("utf-8"))
                    dw = sum(1 for _ in dplan.iter_words())
                    index_lines.append("%s\t%d\t%d\t%s\t%d" % (dname, per_row, rows, layout, dw))
                    print("%-24s %5d 字节  %3d 条指令  ← cell 尺寸 ×%.2f"
                          % (dname, len(dtext.encode()), dw, dcfg.dense_tile / 74.0))
                    written += 1

    # 隐藏爱车页卡片：单独一份 profile（只含那两条指令的替换），
    # 和布局 profile 的地址不重叠，所以可以在任意档位上叠加/撤销。
    for key in HIDE_KEYS:
        tgt = HIDE_TARGETS[key]
        hplan = build_hide_plan((key,))
        name = hide_profile_name(key)
        text = render_hide_profile(hplan, key, tgt.label)
        (out_dir / (name + ".txt")).write_bytes(text.encode("utf-8"))
        words = sum(1 for _ in hplan.iter_words())
        index_lines.append("%s\t0\t0\t%s\t%d" % (name, key, words))
        print("%-24s %5d 字节  %3d 条指令  ← 隐藏「%s」（%s）"
              % (name, len(text.encode()), words, tgt.label, tgt.widget_type))
        written += 1

    (out_dir / "index.tsv").write_bytes(("\n".join(index_lines) + "\n").encode("utf-8"))
    print("\n共写出 %d 个 profile 到 %s" % (written, out_dir))

    # 还原 profile：切档位 / 卸载时把文件退回原厂字节，不依赖 25MB 备份
    revert = render_revert(build_revert_plan())
    (out_dir / "revert-919.txt").write_bytes(revert.encode("utf-8"))
    print("另写出 revert-919.txt（%d 字节）：把补丁版就地还原成原版" % len(revert.encode()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
