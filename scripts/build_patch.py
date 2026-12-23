#!/usr/bin/env python3
"""Patch BYD App 9.19.0 (com.byd.aeri.caranywhere) Flutter libapp.so for a double-row quick control grid.

Usage:
    python3 build_patch.py <input libapp.so> <output libapp.so>

Expected input: arm64-v8a libapp.so from BYD App 9.19.0 (versionCode 590),
size 25887664 bytes, sha256 71b1c11804c323a0977148946432c7467ceaa003b47083e3a805dce65d8c9129.
"""
import hashlib
import struct
import sys

EXPECTED_SHA256 = "71b1c11804c323a0977148946432c7467ceaa003b47083e3a805dce65d8c9129"
EXPECTED_SIZE = 25887664


def bl_enc(addr: int, target: int) -> int:
    off = (target - addr) >> 2
    assert -0x2000000 <= off < 0x2000000
    return 0x94000000 | (off & 0x03FFFFFF)


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 2
    src, dst = sys.argv[1], sys.argv[2]
    data = bytearray(open(src, "rb").read())
    if len(data) != EXPECTED_SIZE:
        raise SystemExit("unexpected size: %d" % len(data))
    sha = hashlib.sha256(data).hexdigest()
    if sha != EXPECTED_SHA256:
        raise SystemExit("unexpected sha256: %s" % sha)
    orig = bytes(data)

    def put(addr: int, words, expect=None, note: str = ""):
        assert addr % 4 == 0
        for i, w in enumerate(words):
            a = addr + 4 * i
            old = struct.unpack_from("<I", data, a)[0]
            if expect is not None:
                assert old == expect[i], "mismatch at %x: %08x != %08x" % (
                    a, old, expect[i])
            struct.pack_into("<I", data, a, w & 0xFFFFFFFF)
            print("%x: %08x -> %08x  %s" % (a, old, w & 0xFFFFFFFF, note))

    # _firstScreenHeight (0x1118a08, 0x4c bytes): always return two-row height
    # 2*74*scale + 16*scale + 13*scale + 8 + field_53*scale
    fsh = [
        0x9140DF71,  # add x17, x27, #0x37, lsl #12
        0xFD47F221,  # ldr d1, [x17, #0xfe0]      ; 74.0
        0xFC47F022,  # ldur d2, [x1, #0x7f]       ; scale
        0x1E610843,  # fmul d3, d2, d1
        0x1E632864,  # fadd d4, d3, d3
        0x1E661005,  # fmov d5, #16
        0x1E650846,  # fmul d6, d2, d5
        0x1E662884,  # fadd d4, d4, d6
        0x1E655005,  # fmov d5, #13
        0x1E650846,  # fmul d6, d2, d5
        0x1E662884,  # fadd d4, d4, d6
        0x1E641005,  # fmov d5, #8
        0x1E652884,  # fadd d4, d4, d5
        0xFC453026,  # ldur d6, [x1, #0x53]
        0x1E6208C6,  # fmul d6, d6, d2
        0x1E662880,  # fadd d0, d4, d6
        0xD65F03C0,  # ret
        0xD503201F,  # nop
        0xD503201F,  # nop
    ]
    old_fsh = list(struct.unpack_from("<19I", orig, 0x1118A08))
    put(0x1118A08, fsh, expect=old_fsh, note="_firstScreenHeight two rows")

    # _calculateFirstScreenCount: always 8 items per page (was 3/6/4)
    for addr, oldw in [
        (0x158652C, 0xD2800062),
        (0x158654C, 0xD28000C2),
        (0x1586558, 0xD2800082),
    ]:
        put(addr, [0xD2800102], expect=[oldw], note="firstScreenCount = 8")

    # constructor initial value of field_27: 4 -> 8
    put(0x155B03C, [0xD2800100], expect=[0xD2800080], note="field_27 init = 8")

    # _buildScreen: row length fixed to 4 cells (was field_27)
    put(0x1111164, [0xD2800084], expect=[0xF8427064], note="row length = 4")

    # _secondScreenHeight: divisor fixed to 4 rows per page
    put(0x1118888, [0xD2800082], expect=[0xF8427022], note="second screen divisor = 4")

    open(dst, "wb").write(data)
    print("wrote %s sha256=%s" % (dst, hashlib.sha256(data).hexdigest()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
