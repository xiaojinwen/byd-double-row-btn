#!/usr/bin/env bash
# 拿真实原版 libapp.so 验证模块（需要你手上的原版文件，不会随仓库分发）。
#
#   bash scripts/verify_real.sh <原版 libapp.so> [模块 zip ...]
#
# 不传 zip 时自动用 dist/ 下的产物。验证内容：
#   1. 原版 sha256 必须是 9.19.0 的 71b1c118...
#   2. 完整版（内置 .so）走「直接复制」，轻量版走「profile 按字写盘」
#   3. 两条路径的产物 sha256 必须完全一致
#   4. 轻量版切到 per_row=5 后，产物要和 build_patch 独立生成的 .so 一致
set -u

REPO="$(cd "$(dirname "$0")/.." && pwd)"
ORIG="${1:-}"
[ -n "$ORIG" ] || { echo "用法: bash scripts/verify_real.sh <原版 libapp.so> [zip ...]"; exit 2; }
ORIG="$(cd "$(dirname "$ORIG")" && pwd)/$(basename "$ORIG")"

EXPECT_ORIG=71b1c11804c323a0977148946432c7467ceaa003b47083e3a805dce65d8c9129
ROW4=1b1ee09c809e1ca490d0b0c02aeb0cf1182eaaee998f75994c4a8f40812a423d
ROW5=d1949001920f7e82222749e927b5da39e4dd6e7ab3df3555d3aecbeddd8925f4
ROW5_DENSE=12f9849a140fed4af8812fcb43e0044d95a4964e46f2e87cdeaf727d24518aea

got="$(sha256sum "$ORIG" | cut -d' ' -f1)"
echo "原版 libapp.so : $ORIG"
echo "sha256         : $got"
if [ "$got" != "$EXPECT_ORIG" ]; then
  echo "!! 不是 BYD App 9.19.0 的 libapp.so，后续验证没有意义"
  exit 1
fi
echo "=> 与脚本锁定的原版指纹一致"
echo

shift
if [ $# -gt 0 ]; then ZIPS="$*"; else ZIPS="$(ls "$REPO"/dist/*.zip 2>/dev/null)"; fi
[ -n "$ZIPS" ] || { echo "dist/ 下没有模块 zip，先跑 scripts/package_module.py"; exit 2; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
FAIL=0

for zip in $ZIPS; do
  name="$(basename "$zip" .zip)"
  mod="$TMP/m"; app="$TMP/a.so"
  rm -rf "$mod"; mkdir -p "$mod"
  unzip -q "$zip" -d "$mod" 2>/dev/null || { echo "解压失败: $zip"; FAIL=1; continue; }
  cp "$ORIG" "$app"

  echo "== $name =="
  embedded="$(grep -c '^SO_PER_ROW=[0-9]' "$mod/config.conf" 2>/dev/null || true)"
  echo "  内置 .so : $([ -f "$mod/libapp_patched.so" ] && echo "有 ($(stat -c %s "$mod/libapp_patched.so") 字节)" || echo 无)"

  BYD_MODDIR="$mod" BYD_SETTINGS_LIB=1 . "$mod/settings.sh"
  app_targets() { echo "$app"; }
  load_conf
  apply_all >/dev/null 2>&1
  out="$(sha256sum "$app" | cut -d' ' -f1)"

  case "$PER_ROW" in
    4) expect="$ROW4" ;;
    5) expect="$ROW5" ;;
    *) expect="" ;;
  esac
  echo "  档位     : 每排 $PER_ROW 个 / $LAYOUT / ${ROWS}r"
  echo "  产物 sha : $out"
  if [ -n "$expect" ]; then
    if [ "$out" = "$expect" ]; then echo "  => 一致 OK"; else echo "  => 不一致 FAIL"; FAIL=1; fi
  fi
  echo
done

# 轻量版切档位
light="$(ls "$REPO"/dist/*.zip 2>/dev/null | grep -v 完整版 | head -1)"
if [ -n "$light" ]; then
  mod="$TMP/l"; rm -rf "$mod"; mkdir -p "$mod"
  unzip -q "$light" -d "$mod"
  BYD_MODDIR="$mod" BYD_SETTINGS_LIB=1 . "$mod/settings.sh"
  app_targets() { echo "$TMP/l.so"; }

  echo "== 轻量版：每排 5 个 + 不缩 =="
  cp "$ORIG" "$TMP/l.so"; rm -rf "$mod/cache"
  cmd_set per_row 5 >/dev/null
  cmd_set dense 0 >/dev/null
  load_conf
  apply_all >/dev/null 2>&1
  out="$(sha256sum "$TMP/l.so" | cut -d' ' -f1)"
  echo "  产物 sha : $out"
  if [ "$out" = "$ROW5" ]; then echo "  => 一致 OK"; else echo "  => 不一致 FAIL"; FAIL=1; fi

  echo "== 轻量版：每排 5 个 + cell 缩小 =="
  cp "$ORIG" "$TMP/l.so"; rm -rf "$mod/cache"
  cmd_set per_row 5 >/dev/null   # 会自动把 DENSE 置 1
  load_conf
  apply_all >/dev/null 2>&1
  out="$(sha256sum "$TMP/l.so" | cut -d' ' -f1)"
  echo "  DENSE=$DENSE  profile=$(basename "$(profile_path)" 2>/dev/null)"
  echo "  产物 sha : $out"
  if [ "$out" = "$ROW5_DENSE" ]; then echo "  => 一致 OK"; else echo "  => 不一致 FAIL"; FAIL=1; fi
fi

echo
[ "$FAIL" = 0 ] && echo "真实文件验证全部通过" || echo "存在失败项"
exit "$FAIL"
