"""在 libapp.so 上落地补丁：校验 → 应用 → 出报告。"""
from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

from .config import PatchConfig
from .plan import PatchPlan, build_plan

# BYD App 9.19.0（versionCode 590）arm64 libapp.so 的指纹
EXPECTED_SHA256 = "71b1c11804c323a0977148946432c7467ceaa003b47083e3a805dce65d8c9129"
EXPECTED_SIZE = 25887664

# v1.3（每排 4 个 / 每页 8 个 / 双排）产物的 SHA256，用于回归比对
V13_PATCHED_SHA256 = "41f8985c9ec43d87262de27f573828914ee8c0b07c241e25d0d5a96336d03a72"


class PatchError(RuntimeError):
    pass


@dataclass
class SiteResult:
    name: str
    addr: int
    old_words: list[int]
    new_words: list[int]
    note: str

    @property
    def changed(self) -> bool:
        return self.old_words != self.new_words


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_words(data: bytes | bytearray, addr: int, count: int) -> list[int]:
    if addr + 4 * count > len(data):
        raise PatchError("读取越界: 0x%x + %d words" % (addr, count))
    return list(struct.unpack_from("<%dI" % count, data, addr))


def verify_image(data: bytes, strict: bool = True) -> str:
    """校验输入是不是已知的 9.19.0 原版（或已知的补丁版）。返回 sha256。"""
    digest = sha256(data)
    if strict:
        if len(data) != EXPECTED_SIZE:
            raise PatchError("文件大小不符：%d != %d" % (len(data), EXPECTED_SIZE))
        if digest not in (EXPECTED_SHA256, V13_PATCHED_SHA256):
            raise PatchError(
                "SHA256 不匹配，拒绝打补丁（不是 BYD App 9.19.0 的 libapp.so）：%s" % digest)
    return digest


def check_anchors(plan: PatchPlan, data: bytes) -> list[SiteResult]:
    """应用前的原厂指令字校验；任何一处不符说明版本不对，直接报错。"""
    results: list[SiteResult] = []
    for site in plan.sites:
        old = read_words(data, site.addr, site.size_words)
        if site.expect is not None:
            if old != site.expect:
                raise PatchError(
                    "%s @ 0x%x 原厂指令字不符：期望 %s，实际 %s（可能是别的 App 版本）"
                    % (site.name, site.addr,
                       " ".join("%08x" % w for w in site.expect),
                       " ".join("%08x" % w for w in old)))
        results.append(SiteResult(site.name, site.addr, old, list(site.words), site.note))
    return results


def apply_plan(plan: PatchPlan, data: bytearray) -> bytearray:
    for site in plan.sites:
        for i, word in enumerate(site.words):
            addr = site.addr + 4 * i
            if addr + 4 > len(data):
                raise PatchError("补丁越界: %s @ 0x%x" % (site.name, addr))
            struct.pack_into("<I", data, addr, word & 0xFFFFFFFF)
    return data


def patch_bytes(original: bytes, cfg: PatchConfig, strict: bool = True) -> tuple[bytes, PatchPlan, list[SiteResult]]:
    verify_image(original, strict=strict)
    plan = build_plan(cfg)
    results = check_anchors(plan, original)
    out = apply_plan(plan, bytearray(original))
    if len(out) != len(original):
        raise PatchError("补丁改变了文件长度")
    return bytes(out), plan, results


def format_diffs(results: list[SiteResult]) -> str:
    lines = []
    for res in results:
        if not res.changed:
            lines.append("0x%08x  %-34s 已是目标值 %s" % (
                res.addr, res.name, " ".join("%08x" % w for w in res.new_words)))
            continue
        lines.append("0x%08x  %-34s %s -> %s   %s" % (
            res.addr, res.name,
            " ".join("%08x" % w for w in res.old_words),
            " ".join("%08x" % w for w in res.new_words),
            res.note))
    return "\n".join(lines)


def report(cfg: PatchConfig, plan: PatchPlan, results: list[SiteResult],
           src_sha: str, out_sha: str | None) -> str:
    head = [
        "== BYD 车控按钮补丁计划 ==",
        cfg.describe(),
        "",
        "源文件 SHA256 : %s" % src_sha,
    ]
    if out_sha:
        head.append("产物 SHA256   : %s" % out_sha)
    head.append("改写指令数    : %d 条（%d 字节）" % (
        sum(1 for _ in plan.iter_words()), plan.replaced_bytes))
    head.append("")
    head.append("== 逐点差异 ==")
    return "\n".join(head) + "\n" + format_diffs(results) + "\n"
