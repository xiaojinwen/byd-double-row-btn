#!/usr/bin/env python3
"""repack_apk.py 自检：合成一个 APK，跑重打包，逐项校验结构。

    python3 test_repack.py

覆盖面：
  1. STORED（未压缩）的 .so 替换后必须按页对齐，且其它条目逐字节不变；
  2. DEFLATED（压缩）的 .so 替换后仍保持压缩，不需要对齐；
  3. 旧 META-INF 签名被剔除，条目顺序保持；
  4. 内联打补丁（--per-row 5 --relaxed）产出的 .so 与 build_patch 一致。
"""
from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from bydpatch import PatchConfig, patch_bytes  # noqa: E402

FAILS: list[str] = []
CHECKS = 0
EXPECTED_SIZE = 25887664
ANCHORS = {
    0x1111164: 0xF8427064, 0x158652C: 0xD2800062, 0x158654C: 0xD28000C2,
    0x1586558: 0xD2800082, 0x155B03C: 0xD2800080, 0x1118888: 0xF8427022,
}


def check(cond: bool, msg: str) -> None:
    global CHECKS
    CHECKS += 1
    if cond:
        print("  OK   %s" % msg)
    else:
        FAILS.append(msg)
        print("  FAIL %s" % msg)


def synth_so() -> bytes:
    data = bytearray(EXPECTED_SIZE)
    struct.pack_into("<12I", data, 0x1118A08, *([0xDEADBEEF] * 12))
    for addr, word in ANCHORS.items():
        struct.pack_into("<I", data, addr, word)
    return bytes(data)


def make_apk(path: Path, so: bytes, stored: bool) -> None:
    if path.exists():
        path.unlink()
    method = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("AndroidManifest.xml", b"\x03\x00\x08\x00manifest-bytes" * 40)
        zf.writestr("classes.dex", b"dex\n035\x00" + b"\x00" * 5000, zipfile.ZIP_DEFLATED)
        zf.writestr("resources.arsc", b"\x02\x00\x0c\x00" + b"arsc" * 900)
        info = zipfile.ZipInfo("lib/arm64-v8a/libapp.so", (2024, 8, 1, 12, 0, 0))
        info.compress_type = method
        info.external_attr = 0o100644 << 16
        zf.writestr(info, so)
        zf.writestr("resources/lib/x.png", b"PNG" * 100, zipfile.ZIP_STORED)
        zf.writestr("META-INF/MANIFEST.MF", b"Manifest-Version: 1.0\r\n\r\n")
        zf.writestr("META-INF/CERT.RSA", b"fake-signature")


def run(apk: Path, out: Path, extra: list[str]) -> int:
    cmd = [sys.executable, str(HERE / "repack_apk.py"), str(apk), "-o", str(out)] + extra
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    res = subprocess.run(cmd, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", env=env)
    if res.returncode != 0:
        print(res.stdout)
        print(res.stderr)
    return res.returncode


def so_data_offset(apk: Path, zf: zipfile.ZipFile, name: str) -> int:
    """数据起始偏移必须从 local header 算：对齐填充只加在 local extra 里。"""
    info = zf.getinfo(name)
    with open(apk, "rb") as fp:
        fp.seek(info.header_offset)
        hdr = fp.read(30)
    fields = struct.unpack("<IHHHHHIIIHH", hdr)
    return info.header_offset + 30 + fields[9] + fields[10]


def case(stored: bool, tmp: Path) -> None:
    label = "STORED" if stored else "DEFLATED"
    print("\n[%s 的 libapp.so]" % label)
    apk = tmp / ("app-%s.apk" % label.lower())
    out = tmp / ("app-%s-out.apk" % label.lower())
    so = synth_so()
    make_apk(apk, so, stored)

    rc = run(apk, out, ["--per-row", "5", "--relaxed"])
    check(rc == 0, "%s: 重打包返回 0" % label)
    if rc != 0:
        return

    expected, _, _ = patch_bytes(so, PatchConfig(per_row=5, rows=2, layout="slot"), strict=False)

    with zipfile.ZipFile(apk) as za, zipfile.ZipFile(out) as zb:
        check(zb.testzip() is None, "%s: 产物 zip CRC 正常" % label)
        names_a = [n for n in za.namelist() if n.isascii()]
        names_b = zb.namelist()
        check([n for n in names_a if not n.startswith("META-INF/")] == names_b,
              "%s: 条目顺序保持且 META-INF 被剔除" % label)
        check(zb.read("lib/arm64-v8a/libapp.so") == expected, "%s: .so 内容 == 补丁产物" % label)

        same = all(za.read(n) == zb.read(n) for n in names_b
                   if not n.endswith(".so") and n in za.namelist())
        check(same, "%s: 其它条目逐字节不变" % label)

        info = zb.getinfo("lib/arm64-v8a/libapp.so")
        check(info.compress_type == (zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED),
              "%s: 压缩方式保持不变" % label)
        if stored:
            off = so_data_offset(out, zb, "lib/arm64-v8a/libapp.so")
            check(off % 16384 == 0, "%s: .so 数据偏移 0x%x 按 16384 对齐" % (label, off))
        check("META-INF/MANIFEST.MF" not in zb.namelist(), "%s: 旧 MANIFEST.MF 已剔除" % label)


def main() -> int:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        case(True, tmp)
        case(False, tmp)

        print("\n[缺条目时的报错]")
        empty = tmp / "empty.apk"
        with zipfile.ZipFile(empty, "w") as zf:
            zf.writestr("AndroidManifest.xml", b"x")
        rc = run(empty, tmp / "no.apk", [])
        check(rc == 1, "APK 内没有 libapp.so 时返回 1")

        print("\n[长度变化告警]")
        apk = tmp / "app-stored.apk"
        short = tmp / "short.so"
        short.write_bytes(b"\x00" * 16)
        rc = run(apk, tmp / "o2.apk", ["--patched-so", str(short)])
        check(rc == 0, "拿长度不同的 .so 仍能重打包（只告警）")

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
