#!/usr/bin/env python3
"""把 profile 应用到 libapp.so（手机上 `post-fs-data.sh` 的参考实现）。

    python3 apply_profile.py <原版 libapp.so> <profile.txt> <输出 libapp.so>

和 shell 版完全等价：每个 32 位指令字按小端写成 4 字节，用 seek 定位、
不截断文件。`scripts/selftest.py` 会比对两边产物的 sha256。
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bydpatch import apply_text, parse_profile  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="应用逐字补丁 profile")
    p.add_argument("input")
    p.add_argument("profile")
    p.add_argument("output")
    args = p.parse_args(argv)

    data = bytearray(Path(args.input).read_bytes())
    text = Path(args.profile).read_text(encoding="utf-8")
    pairs = parse_profile(text)
    apply_text(data, text)
    Path(args.output).write_bytes(bytes(data))
    print("应用 %d 个补丁字 -> %s  sha256=%s" % (
        len(pairs), args.output, hashlib.sha256(bytes(data)).hexdigest()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
