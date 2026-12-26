#!/usr/bin/env python3
"""把 module/ 打包成 KernelSU / Magisk 可刷入的模块 zip。

    # 轻量版：不带 .so，开机用 profile 按字写盘（约 15KB）
    python3 package_module.py

    # 完整版：把真实打过补丁的 libapp.so 一起打进去（v1.3 那种做法，约 10MB）
    python3 package_module.py --with-so temp/work/libapp_row4.so --so-per-row 4

模块 zip 的布局要求：`module.prop` 等文件必须在压缩包根目录。
打包一律在临时目录里做（不污染 module/），并挡住 CRLF —— CRLF 会让手机上的
按字写盘错位。
"""
from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
MODULE_DIR = REPO_ROOT / "module"

REQUIRED = [
    "module.prop",
    "post-fs-data.sh",
    "service.sh",
    "action.sh",
    "uninstall.sh",
    "settings.sh",
    "config.conf",
    "webroot/index.html",
]
EXEC_FILES = {"post-fs-data.sh", "service.sh", "action.sh", "uninstall.sh", "settings.sh"}
TEXT_SUFFIX = (".sh", ".txt", ".prop", ".conf", ".html", ".tsv")
PAYLOAD_NAME = "libapp_patched.so"


def read_prop(root: Path = MODULE_DIR) -> dict[str, str]:
    props: dict[str, str] = {}
    for line in (root / "module.prop").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            props[k.strip()] = v.strip()
    return props


def check() -> list[str]:
    problems: list[str] = []
    for rel in REQUIRED:
        if not (MODULE_DIR / rel).is_file():
            problems.append("缺少文件: %s" % rel)
    profiles = sorted((MODULE_DIR / "profiles").glob("*.txt"))
    patch_profiles = [p for p in profiles if not p.name.startswith("revert")]
    hide = [p for p in patch_profiles if p.name.startswith("hide-")]
    plain = [p for p in patch_profiles
             if not p.name.startswith("hide-") and not p.name.endswith("-dense.txt")]
    dense = [p for p in patch_profiles if p.name.endswith("-dense.txt")]
    if len(hide) != 2:
        problems.append("隐藏卡片 profile 应为 2（hide-ecology / hide-map），实际 %d"
                        "（先跑 scripts/gen_profiles.py）" % len(hide))
    if len(plain) != 18:
        problems.append("普通档位 profile 应为 18（3 每排 × 2 布局 × 3 排数），实际 %d"
                        "（先跑 scripts/gen_profiles.py）" % len(plain))
    if len(dense) != 6:
        problems.append("dense 档位 profile 应为 6（每排 5 个 × 2 布局 × 3 排数），实际 %d" % len(dense))
    if not (MODULE_DIR / "profiles" / "revert-919.txt").is_file():
        problems.append("缺少 profiles/revert-919.txt（还原用，先跑 scripts/gen_profiles.py）")
    for p in profiles:
        raw = p.read_bytes()
        if b"\r" in raw:
            problems.append("%s 含 CR，必须用 LF 换行" % p.name)
        if not raw.strip():
            problems.append("%s 是空文件" % p.name)
    for name in EXEC_FILES:
        if (MODULE_DIR / name).is_file() and not (MODULE_DIR / name).read_bytes():
            problems.append("%s 是空文件" % name)
    return problems


def stage(with_so: Path | None, so_per_row: str, so_layout: str, so_rows: str) -> Path:
    """把 module/ 复制到临时目录，按需塞入预生成的 .so 与 SO_* 元信息。"""
    tmp = Path(tempfile.mkdtemp(prefix="bydmod-"))
    root = tmp / "module"
    shutil.copytree(MODULE_DIR, root)
    # 清掉本地残留，保证产物干净
    for junk in ("cache", "bydrow2_magisk.log", PAYLOAD_NAME):
        p = root / junk
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.exists():
            p.unlink()
    if with_so is not None:
        shutil.copyfile(with_so, root / PAYLOAD_NAME)
        conf = root / "config.conf"
        # 按 key 改写，避免 "PER_ROW=" 命中 "SO_PER_ROW=" 这类子串
        wanted = {
            "SO_PER_ROW": so_per_row,
            "SO_LAYOUT": so_layout,
            "SO_ROWS": so_rows,
            # 默认档位对齐到内置 .so，装上就是目标布局
            "PER_ROW": so_per_row,
            "LAYOUT": so_layout,
            "ROWS": so_rows,
        }
        lines = []
        for line in conf.read_bytes().decode("utf-8").splitlines():
            key = line.split("=", 1)[0].strip() if "=" in line else ""
            lines.append("%s=%s" % (key, wanted[key]) if key in wanted else line)
        conf.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
    return root


def build(out_dir: Path, name: str | None, with_so: Path | None,
          so_per_row: str, so_layout: str, so_rows: str) -> Path:
    root = stage(with_so, so_per_row, so_layout, so_rows)
    props = read_prop(root)
    ver = props.get("version", "v0").replace(" ", "")
    if name is None:
        name = "比亚迪车控双排-%s%s.zip" % (ver, "-完整版" if with_so else "")
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / name

    count = 0
    try:
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for path in sorted(root.rglob("*")):
                if path.is_dir():
                    continue
                rel = path.relative_to(root).as_posix()
                if rel.endswith(".log") or rel.endswith(".bak") or rel.startswith("cache/"):
                    continue
                if path.suffix == ".so" and path.name != PAYLOAD_NAME:
                    continue
                data = path.read_bytes()
                if path.suffix in TEXT_SUFFIX and b"\r" in data:
                    data = data.replace(b"\r\n", b"\n")
                info = zipfile.ZipInfo(rel, date_time=(2024, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                mode = 0o755 if path.name in EXEC_FILES else 0o644
                info.external_attr = (0o100000 | mode) << 16
                zf.writestr(info, data)
                count += 1
    finally:
        shutil.rmtree(root.parent, ignore_errors=True)

    print("模块 %s %s（%s）已打包：%s" % (props.get("name", ""), ver, props.get("id", ""), target))
    print("  文件 %d 个，%d 字节（%.1f MB）" % (count, target.stat().st_size,
                                              target.stat().st_size / 1024 / 1024))
    if with_so is not None:
        print("  内置 %s（%d 字节）档位 row%s/%s/%sr"
              % (PAYLOAD_NAME, with_so.stat().st_size, so_per_row, so_layout, so_rows))
    else:
        print("  未内置 .so：开机用 profile 按字写盘")
    return target


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="打包 BYD 车控模块 zip")
    p.add_argument("--out", default=str(REPO_ROOT / "dist"))
    p.add_argument("--name", default=None)
    p.add_argument("--check", action="store_true", help="只检查模块结构")
    p.add_argument("--with-so", default=None, help="把这份 libapp_patched.so 打进模块")
    p.add_argument("--so-per-row", default="4", choices=("3", "4", "5"))
    p.add_argument("--so-layout", default="slot", choices=("slot", "flow"))
    p.add_argument("--so-rows", default="2", choices=("1", "2", "3"))
    args = p.parse_args(argv)

    problems = check()
    if problems:
        print("模块结构检查未通过：")
        for item in problems:
            print("  - %s" % item)
        return 1
    n_prof = len([p for p in (MODULE_DIR / "profiles").glob("*.txt")])
    print("模块结构检查通过（%d 个 profile，%d 个必需文件）" % (n_prof, len(REQUIRED)))
    if args.check:
        return 0

    with_so = None
    if args.with_so:
        with_so = Path(args.with_so)
        if not with_so.is_file():
            print("找不到 --with-so 指定的文件: %s" % with_so, file=sys.stderr)
            return 1
        if with_so.stat().st_size != 25887664:
            print("警告：%s 大小不是 25887664，可能不是 libapp.so" % with_so.name, file=sys.stderr)

    build(Path(args.out), args.name, with_so, args.so_per_row, args.so_layout, args.so_rows)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
