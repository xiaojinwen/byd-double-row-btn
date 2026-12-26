"""BYD 车控按钮布局补丁工具链。

- `arm64`     : AArch64 指令编码器
- `config`    : 补丁参数（每排 3/4/5、排数、占位/顺排）与常量推导
- `plan`      : 补丁点表与补丁计划
- `profiles`  : 逐字 profile 的生成/解析/应用
- `patcher`   : 校验 → 打补丁 → 报告
"""
from .config import HIDE_CHOICES, PatchConfig, profile_name
from .plan import (
    HIDE_KEYS,
    HIDE_TARGETS,
    HideTarget,
    PatchPlan,
    PatchSite,
    build_hide_plan,
    build_plan,
    build_revert_plan,
    first_screen_height_body,
    hide_profile_name,
)
from .patcher import (
    EXPECTED_SHA256,
    EXPECTED_SIZE,
    V13_PATCHED_SHA256,
    PatchError,
    apply_plan,
    check_anchors,
    patch_bytes,
    report,
    sha256,
    verify_image,
)
from .profiles import (
    apply_pairs,
    apply_text,
    parse_profile,
    render_hide_profile,
    render_profile,
    render_revert,
)

__all__ = [
    "PatchConfig",
    "PatchPlan",
    "PatchSite",
    "HideTarget",
    "PatchError",
    "build_plan",
    "build_hide_plan",
    "build_revert_plan",
    "first_screen_height_body",
    "hide_profile_name",
    "HIDE_CHOICES",
    "HIDE_KEYS",
    "HIDE_TARGETS",
    "profile_name",
    "patch_bytes",
    "verify_image",
    "check_anchors",
    "apply_plan",
    "report",
    "sha256",
    "render_profile",
    "render_hide_profile",
    "render_revert",
    "parse_profile",
    "apply_pairs",
    "apply_text",
    "EXPECTED_SHA256",
    "EXPECTED_SIZE",
    "V13_PATCHED_SHA256",
]
