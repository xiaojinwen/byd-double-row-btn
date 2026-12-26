#!/usr/bin/env python3
"""给 BYD App 9.19.0 的 Flutter `libapp.so` 打「车控按钮布局」补丁。

用法::

    # 默认：双排、每排 4 个（等价于 v1.3 的行为）
    python3 build_patch.py <原版 libapp.so> <输出 libapp.so>

    # 每排 5 个，并把 cell 主尺寸也缩到 0.75
    python3 build_patch.py in.so out.so --per-row 5 --dense-cells

    # 只看补丁计划，不写文件
    python3 build_patch.py in.so out.so --per-row 3 --dry-run

    # 不读原版 .so，只生成模块用的 profile
    python3 build_patch.py --print-profile --per-row 5 --layout slot

    # 顺便把爱车页的「智慧生态」「地图服务」两张卡片隐藏掉
    python3 build_patch.py in.so out.so --per-row 4 --hide ecology,map

    # 打印「还原成原版」的 profile
    python3 build_patch.py --print-revert

参数说明见 `--help`。输入必须是 BYD App 9.19.0 的 arm64 libapp.so
（大小 25887664，sha256 71b1c118...）。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bydpatch import (  # noqa: E402
    EXPECTED_SHA256,
    PatchConfig,
    PatchError,
    build_revert_plan,
    patch_bytes,
    render_profile,
    render_revert,
    report,
    sha256,
)
from bydpatch.config import HIDE_CHOICES, LAYOUTS, PER_ROW_CHOICES  # noqa: E402
from bydpatch.plan import build_plan  # noqa: E402


def parse_hide(spec: str | None) -> tuple[str, ...]:
    """--hide ecology,map / ecology / map / both / none → ("ecology", "map")"""
    if not spec:
        return ()
    raw = spec.strip().lower()
    if raw in ("none", "0", "off"):
        return ()
    if raw in ("both", "all", "1"):
        return HIDE_CHOICES
    keys: list[str] = []
    for part in raw.replace(" ", ",").split(","):
        part = part.strip()
        if not part:
            continue
        alias = {"智慧生态": "ecology", "生态": "ecology", "地图": "map",
                 "地图服务": "map"}.get(part, part)
        if alias not in HIDE_CHOICES:
            raise SystemExit("--hide 只支持 %s（或 both/none），收到 %r"
                             % ("/".join(HIDE_CHOICES), part))
        if alias not in keys:
            keys.append(alias)
    return tuple(keys)


def make_config(args: argparse.Namespace) -> PatchConfig:
    extra = {}
    for spec in args.extra_site or []:
        try:
            addr_s, word_s = spec.split("=", 1)
            extra[int(addr_s, 16)] = int(word_s, 16)
        except ValueError:
            raise SystemExit("--extra-site 需要 ADDR=WORD 的十六进制写法，收到 %r" % spec)
    return PatchConfig(
        per_row=args.per_row,
        rows=args.rows,
        layout=args.layout,
        row_length=args.row_length,
        page_count=args.page_count,
        second_divisor=args.second_divisor,
        tile_height=args.tile_height,
        cross_axis=args.cross_axis,
        cross_axis_site=int(args.cross_axis_site, 16) if args.cross_axis_site else None,
        dense_cells=args.dense_cells,
        dense_tile=args.dense_tile,
        compact=args.compact,
        align_start=args.align_start,
        row_spacing=args.row_spacing,
        icon_gap=args.icon_gap,
        extra_sites=extra,
        hide=parse_hide(args.hide),
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="BYD 车控按钮布局补丁生成器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("input", nargs="?", help="原版 libapp.so")
    p.add_argument("output", nargs="?", help="输出的 libapp.so")
    # 主要开关
    p.add_argument("--per-row", type=int, default=4, choices=PER_ROW_CHOICES,
                   help="每排车控按钮数，默认 4")
    p.add_argument("--rows", type=int, default=2, choices=(1, 2, 3),
                   help="排数，默认 2（双排）")
    p.add_argument("--layout", default="slot", choices=LAYOUTS,
                   help="slot=占位（槽位固定，少一个不挤动别人，默认）/ flow=顺排")
    # 细粒度覆盖（默认自动推导，一般不用动）
    p.add_argument("--row-length", type=int, default=None, help="覆盖每排单元数")
    p.add_argument("--page-count", type=int, default=None, help="覆盖每页容量")
    p.add_argument("--second-divisor", type=int, default=None, help="覆盖第二屏行数除数")
    p.add_argument("--tile-height", type=float, default=None, help="覆盖单个按钮高度（原厂 74.0）")
    p.add_argument("--cross-axis", type=int, default=None, help="覆盖列数（决定按钮宽度）")
    p.add_argument("--cross-axis-site", default=None,
                   help="列数额外补丁点地址（十六进制，需自行逆向确认）")
    p.add_argument("--dense-cells", action="store_true",
                   help="把 cell 主尺寸也缩小（列数变了但 cell 尺寸不变时用这个）")
    p.add_argument("--dense-tile", type=float, default=55.686,
                   help="按钮边长用池里哪个 double（50/52/54/55/55.686/56/58/60，默认 52）")
    p.add_argument("--align-start", action="store_true", help="不满一行时靠左（原厂 spaceBetween）")
    p.add_argument("--compact", action="store_true",
                   help="紧凑布局：不满一行靠左 + 缩小按钮间距(8)和图标文字间隔(4)")
    p.add_argument("--row-spacing", type=float, default=8.0, help="按钮间距，原厂 16")
    p.add_argument("--icon-gap", type=float, default=4.0, help="图标与文字间隔，原厂 6")
    p.add_argument("--extra-site", action="append", metavar="ADDR=WORD",
                   help="附加补丁点，可重复：--extra-site 0x1a2b3c=0xd2800084")
    p.add_argument("--hide", default=None, metavar="ecology,map",
                   help="隐藏爱车页卡片：ecology=智慧生态 / map=地图服务 / both / none（默认 none）")
    # 输出控制
    p.add_argument("--profile-out", default=None, help="把 profile 文本写到这个路径")
    p.add_argument("--print-profile", action="store_true", help="只打印 profile 到 stdout")
    p.add_argument("--print-revert", action="store_true",
                   help="打印「还原成原版」的 profile（把补丁版就地退回原厂字节）")
    p.add_argument("--dry-run", action="store_true", help="只出报告，不写输出文件")
    p.add_argument("--relaxed", action="store_true",
                   help="跳过整文件 SHA256 校验（仍逐点校验原厂指令字）")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.print_revert:
        sys.stdout.write(render_revert(build_revert_plan()))
        return 0

    cfg = make_config(args)
    plan = build_plan(cfg)

    if args.print_profile:
        sys.stdout.write(render_profile(plan, cfg))
        return 0

    if not args.input:
        print("缺少输入文件；如果只想生成 profile 请加 --print-profile", file=sys.stderr)
        return 2

    src = Path(args.input)
    original = src.read_bytes()
    image_sha = sha256(original)
    try:
        patched, plan, results = patch_bytes(original, cfg, strict=not args.relaxed)
    except PatchError as exc:
        print("补丁失败：%s" % exc, file=sys.stderr)
        return 1

    out_sha = sha256(patched)
    print(report(cfg, plan, results, image_sha, out_sha))

    if args.profile_out:
        # 必须写 LF：CRLF 会让手机上的按字写盘错位
        Path(args.profile_out).write_bytes(render_profile(plan, cfg).encode("utf-8"))
        print("profile 已写出: %s" % args.profile_out)

    if args.dry_run:
        print("--dry-run：未写出 %s" % (args.output or "(未指定输出)"))
        return 0

    if not args.output:
        print("缺少输出文件", file=sys.stderr)
        return 2
    Path(args.output).write_bytes(patched)
    print("已写出 %s  大小 %d  sha256=%s" % (args.output, len(patched), out_sha))
    if out_sha == EXPECTED_SHA256:
        print("警告：产物与输入完全相同，配置可能等于原厂参数")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
