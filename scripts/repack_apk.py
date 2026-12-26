#!/usr/bin/env python3
"""把补丁后的 libapp.so 塞回原版 APK，产出一个可以自己签名安装的改版 APK。

    # 直接吃原版 APK，内部抽 libapp.so -> 打补丁 -> 塞回去
    python3 repack_apk.py BYD.apk --per-row 5 -o BYD-row5.apk

    # 已经有一份补丁好的 libapp.so
    python3 repack_apk.py BYD.apk --patched-so libapp_patched.so -o BYD-row5.apk

    # 顺带调用 build-tools 签名（找不到工具就只打印命令）
    python3 repack_apk.py BYD.apk --per-row 4 -o out.apk \
        --apksigner "$BUILD_TOOLS/apksigner" --ks my.keystore --ks-pass pass:123456

为什么不能简单 `zip -u`：Android 6+ 的 App 大多把 .so 以 **未压缩（STORED）** 方式
放在 APK 里，要求数据起始地址按页对齐（Android 15 起是 16KB 页）。用 zip 工具替换
会破坏对齐，装上去启动就崩。这里自己写 zip 帧，逐条按原压缩方式重写并对齐。
"""
from __future__ import annotations

import argparse
import struct
import sys
import zipfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bydpatch import PatchConfig, PatchError, patch_bytes, report, sha256  # noqa: E402
from bydpatch.config import LAYOUTS, PER_ROW_CHOICES  # noqa: E402

DEFAULT_ENTRY = "lib/arm64-v8a/libapp.so"
SIG_PREFIX = "META-INF/"


# ---------------------------------------------------------------- zip 重写
def _dos(dt) -> tuple[int, int]:
    return (((dt[3] << 11) | (dt[4] << 5) | (dt[5] // 2)) & 0xFFFF,
            (((dt[0] - 1980) << 9) | (dt[1] << 5) | dt[2]) & 0xFFFF)


def _deflate(data: bytes) -> bytes:
    co = zlib.compressobj(9, zlib.DEFLATED, -15)
    return co.compress(data) + co.flush()


def rebuild(src: zipfile.ZipFile, out_path: Path, replacements: dict[str, bytes],
            align: int, strip_signatures: bool) -> dict:
    """按原压缩方式逐条重写 zip，STORED 条目做页对齐。返回统计信息。"""
    entries = []
    stats = {"written": 0, "replaced": [], "stripped": [], "aligned": []}

    with open(out_path, "wb") as fp:
        offset = 0

        def emit(buf: bytes) -> None:
            nonlocal offset
            fp.write(buf)
            offset += len(buf)

        for info in src.infolist():
            name = info.filename
            if strip_signatures and name.startswith(SIG_PREFIX):
                stats["stripped"].append(name)
                continue

            data = replacements.get(name)
            if data is not None:
                stats["replaced"].append(name)
            else:
                data = src.read(info)

            method = info.compress_type
            if method == zipfile.ZIP_STORED:
                payload = data
                need = align if name.endswith(".so") else 4
            elif method == zipfile.ZIP_DEFLATED:
                payload = _deflate(data)
                need = 1
            else:
                raise SystemExit("不支持的压缩方式 %d：%s" % (method, name))

            crc = zlib.crc32(data) & 0xFFFFFFFF
            raw_name = name.encode("utf-8")
            extra = info.extra or b""
            flags = info.flag_bits & 0x800  # 只保留 UTF-8 标记，其余（数据描述符等）重新计算

            # 对齐：local header 30 + 名字 + extra 之后就是数据
            pad = 0
            if need > 1:
                base = offset + 30 + len(raw_name) + len(extra)
                pad = (need - base % need) % need
            local_extra = extra + b"\x00" * pad
            if pad:
                stats["aligned"].append((name, need, offset + 30 + len(raw_name) + len(local_extra)))

            dos_time, dos_date = _dos(info.date_time)
            emit(struct.pack(
                "<IHHHHHIIIHH", 0x04034B50, info.extract_version or 20, flags, method,
                dos_time, dos_date, crc, len(payload), len(data), len(raw_name), len(local_extra)))
            emit(raw_name)
            emit(local_extra)
            emit(payload)

            entries.append((name, raw_name, extra, info, method, flags, dos_time, dos_date,
                            crc, len(payload), len(data), offset - len(payload) - len(local_extra)
                            - len(raw_name) - 30, offset))
            stats["written"] += 1

        cd_start = offset
        for (name, raw_name, extra, info, method, flags, dos_time, dos_date,
             crc, csize, usize, local_off, _) in entries:
            emit(struct.pack(
                "<IHHHHHHIIIHHHHHII", 0x02014B50, 20, info.extract_version or 20, flags,
                method, dos_time, dos_date, crc, csize, usize,
                len(raw_name), len(extra), 0, 0, 0, info.external_attr or 0, local_off))
            emit(raw_name)
            emit(extra)
        cd_size = offset - cd_start

        emit(struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(entries), len(entries),
                         cd_size, cd_start, 0))

    stats["size"] = out_path.stat().st_size
    return stats


def check_alignment(path: Path, align: int) -> list[str]:
    """重新打开产物，确认每个 STORED .so 数据起始地址按页对齐。"""
    problems = []
    with open(path, "rb") as fp, zipfile.ZipFile(path) as zf:
        if zf.testzip() is not None:
            problems.append("CRC 校验失败：%s" % zf.testzip())
        for info in zf.infolist():
            if not info.filename.endswith(".so") or info.compress_type != zipfile.ZIP_STORED:
                continue
            # 对齐填充只写在 local header 的 extra 里（和 zipalign 一样），
            # 所以必须读 local header，不能拿 central directory 的 extra 长度。
            fp.seek(info.header_offset)
            hdr = fp.read(30)
            if len(hdr) < 30:
                problems.append("%s 的 local header 被截断" % info.filename)
                continue
            fields = struct.unpack("<IHHHHHIIIHH", hdr)
            fnlen, extralen = fields[9], fields[10]
            data_off = info.header_offset + 30 + fnlen + extralen
            if data_off % align:
                problems.append("%s 数据偏移 0x%x 未按 %d 对齐" % (info.filename, data_off, align))
    return problems


# ---------------------------------------------------------------- 命令行
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="把车控布局补丁塞回原版 APK（改版 APK）",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("apk", help="原版 APK")
    p.add_argument("-o", "--out", required=True, help="输出的改版 APK")
    p.add_argument("--entry", default=DEFAULT_ENTRY, help="要替换的 .so 路径，默认 %s" % DEFAULT_ENTRY)
    p.add_argument("--patched-so", default=None, help="已经打好的 libapp.so（跳过打补丁）")
    p.add_argument("--per-row", type=int, default=4, choices=PER_ROW_CHOICES)
    p.add_argument("--rows", type=int, default=2, choices=(1, 2, 3))
    p.add_argument("--layout", default="slot", choices=LAYOUTS)
    p.add_argument("--relaxed", action="store_true", help="跳过 libapp.so 的 SHA256 校验")
    p.add_argument("--align", type=int, default=16384,
                   help="STORED .so 的对齐字节数，默认 16384（兼容 4KB/16KB 页）")
    p.add_argument("--keep-signatures", action="store_true",
                   help="保留原 META-INF 签名文件（一般不要，改字节后必定失效）")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--apksigner", default=None, help="apksigner 路径；给了就自动签名")
    p.add_argument("--ks", default=None, help="签名用的 keystore")
    p.add_argument("--ks-pass", default=None, help="keystore 口令，如 pass:123456")
    p.add_argument("--ks-key-alias", default=None)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    src_apk = Path(args.apk)
    out_apk = Path(args.out)

    with zipfile.ZipFile(src_apk) as zf:
        names = set(zf.namelist())
        if args.entry not in names:
            print("APK 里没有 %s；实际含 libapp.so 的条目：" % args.entry, file=sys.stderr)
            for n in sorted(x for x in names if x.endswith("libapp.so")):
                print("  %s" % n, file=sys.stderr)
            return 1

        original = zf.read(args.entry)
        print("原 libapp.so : %d 字节  sha256=%s" % (len(original), sha256(original)))

        if args.patched_so:
            patched = Path(args.patched_so).read_bytes()
        else:
            cfg = PatchConfig(per_row=args.per_row, rows=args.rows, layout=args.layout)
            try:
                patched, plan, results = patch_bytes(original, cfg, strict=not args.relaxed)
            except PatchError as exc:
                print("补丁失败：%s" % exc, file=sys.stderr)
                return 1
            print(report(cfg, plan, results, sha256(original), sha256(patched)))

        if len(patched) != len(original):
            print("警告：替换后的 .so 长度变了（%d -> %d），请确认这是预期的"
                  % (len(original), len(patched)), file=sys.stderr)

    if args.dry_run:
        print("--dry-run：不写出 %s" % out_apk)
        return 0

    with zipfile.ZipFile(src_apk) as zf:
        stats = rebuild(zf, out_apk, {args.entry: patched}, args.align,
                        strip_signatures=not args.keep_signatures)

    print("已写出 %s  %d 字节" % (out_apk, stats["size"]))
    print("  重写条目   : %d" % stats["written"])
    print("  替换       : %s" % ", ".join(stats["replaced"]))
    if stats["aligned"]:
        for name, need, off in stats["aligned"]:
            print("  对齐       : %s -> 偏移 0x%x（%d 字节对齐）" % (name, off, need))
    if stats["stripped"]:
        print("  剔除旧签名 : %d 个 META-INF 文件" % len(stats["stripped"]))

    problems = check_alignment(out_apk, args.align)
    if problems:
        print("结构校验未通过：", file=sys.stderr)
        for p in problems:
            print("  - %s" % p, file=sys.stderr)
        return 1
    print("结构校验通过（zip CRC 正常，.so 页对齐正确）")

    print("\n下一步：")
    print("  1) 校验对齐： zipalign -c -p -v %d %s" % (args.align, out_apk.name))
    print("  2) 签名     ： apksigner sign --ks <你的.jks> --v1-signing-enabled true "
          "--v2-signing-enabled true --v3-signing-enabled true --out signed.apk %s" % out_apk.name)
    print("  3) 验证签名 ： apksigner verify --print-certs signed.apk")
    print("  4) 安装     ： adb uninstall com.byd.aeri.caranywhere   # 签名变了，必须先卸旧版")
    print("                 adb install signed.apk")
    if not Path(args.apksigner or "").is_file():
        return 0

    signed = out_apk.with_name(out_apk.stem + "-signed.apk")
    cmd = [args.apksigner, "sign", "--v1-signing-enabled", "true",
           "--v2-signing-enabled", "true", "--v3-signing-enabled", "true",
           "--out", str(signed), str(out_apk)]
    if args.ks:
        cmd += ["--ks", args.ks]
    if args.ks_pass:
        cmd += ["--ks-pass", args.ks_pass]
    if args.ks_key_alias:
        cmd += ["--ks-key-alias", args.ks_key_alias]
    import subprocess
    print("\n执行: %s" % " ".join(cmd))
    rc = subprocess.call(cmd)
    if rc != 0:
        print("apksigner 失败（退出码 %d）" % rc, file=sys.stderr)
        return rc
    print("已签名：%s" % signed)
    subprocess.call([args.apksigner, "verify", "--print-certs", str(signed)])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
