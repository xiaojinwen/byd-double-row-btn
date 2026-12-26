from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
import struct

data = open("temp/work/libapp_orig.so", "rb").read()
md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)

SITES = [
    (0x0113B5A0, "C"),
    (0x0113B68C, "D"),
    (0x0113DFE0, "E"),
    (0x01141DD8, "F"),
    (0x01141EF4, "G"),
    (0x01141F50, "H"),
]

for addr, name in SITES:
    s = max(0, addr - 0x30)
    print("\n===== site %s  0x%x =====" % (name, addr))
    for ins in md.disasm(data[s:addr + 0x48], s):
        raw = int.from_bytes(ins.bytes, "little")
        mark = "  <<<" if ins.address == addr else ""
        # 标出 double 存/取和对象字段写
        if ins.mnemonic.startswith(("stur", "str", "ldur", "ldr", "fmul", "fadd", "fdiv",
                                    "fmov", "scvtf", "add", "bl")) or mark:
            print("  0x%08x  %-6s %-26s%s" % (ins.address, ins.mnemonic, ins.op_str, mark))
