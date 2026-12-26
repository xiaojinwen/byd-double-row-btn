#!/usr/bin/env python3
"""在 libapp.so 里按关键字检索可读符号 / Dart 源码路径。

Dart AOT 快照会保留类名、方法名、`package:xxx/file.dart` 路径，
这是定位功能代码的第一手线索（能搜到名字 ≠ 能定位地址，但能确定结构方向）。

    python3 scan_symbols.py <libapp.so> --terms IndexedStack PageView HomeShell
    python3 scan_symbols.py <libapp.so> --paths home tab
"""
from __future__ import annotations

import argparse
import re

PRINTABLE = re.compile(rb"[ -~]{5,}")


def load(path: str) -> bytes:
    with open(path, "rb") as fp:
        return fp.read()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="libapp.so 符号检索")
    p.add_argument("so")
    p.add_argument("--terms", nargs="*", default=[], help="要匹配的可读字符串关键字")
    p.add_argument("--paths", nargs="*", default=[],
                   help="只看 package: 开头的源码路径，附带这些关键字过滤")
    p.add_argument("--max", type=int, default=8, help="每个关键字最多展示几条")
    a = p.parse_args(argv)

    data = load(a.so)
    entries = [(m.start(), m.group().decode("ascii", "ignore")) for m in PRINTABLE.finditer(data)]

    for term in a.terms:
        hits = [(off, s) for off, s in entries if term in s]
        if not hits:
            print("%-24s 无命中" % term)
            continue
        print("%-24s %d 条" % (term, len(hits)))
        for off, s in hits[: a.max]:
            print("      0x%08x  %s" % (off, s[:110]))

    if a.paths:
        print("\n--- package: 源码路径 ---")
        seen = set()
        for off, s in entries:
            if not s.startswith("package:"):
                continue
            if a.paths and not any(w in s for w in a.paths):
                continue
            if s in seen:
                continue
            seen.add(s)
            print("  0x%08x  %s" % (off, s[:130]))
            if len(seen) >= 80:
                print("  ...（截断）")
                break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
