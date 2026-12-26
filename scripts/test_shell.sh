#!/usr/bin/env bash
# 模块脚本自检：在桌面端 shell 里跑一遍手机上的打补丁流程。
#
#   1. bash -n 语法检查所有 .sh
#   2. source settings.sh，把 app_targets 指向临时文件，跑 apply_all
#   3. 把 shell 的产物和 Python 的产物比 sha256 —— 两者必须逐字节一致
#
# 需要 python（脚本会自动找）。用法：bash scripts/test_shell.sh
set -u

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
MOD_SRC="$REPO/module"
TMP="$(mktemp -d)"
FAIL=0
chk() { if [ "$1" = "1" ]; then echo "  OK   $2"; else echo "  FAIL $2"; FAIL=1; fi; }

PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1; then
    if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null; then
      PY="$c"; break
    fi
  fi
done
if [ -z "$PY" ]; then echo "找不到可用 python，跳过与 Python 的比对"; fi

cleanup() { rm -rf "$TMP"; }
trap cleanup EXIT

echo "== 1. 语法检查 =="
for f in "$MOD_SRC"/*.sh; do
  if bash -n "$f" 2>/dev/null; then chk 1 "$(basename "$f")"; else chk 0 "$(basename "$f")"; fi
done

echo "== 2. 搭一个假的模块目录 =="
cp -r "$MOD_SRC/profiles" "$TMP/profiles"
cp "$MOD_SRC/settings.sh" "$TMP/settings.sh"
printf 'PER_ROW=5\nROWS=2\nLAYOUT=slot\n' > "$TMP/config.conf"

# 合成原版 libapp.so：只有锚点指令字是真的，其它字节随便填
"$PY" - "$TMP/orig_input.so" <<'PYEOF'
import struct, sys
ADDRS = {0x1111164: 0xF8427064, 0x158652C: 0xD2800062, 0x158654C: 0xD28000C2,
         0x1586558: 0xD2800082, 0x155B03C: 0xD2800080, 0x1118888: 0xF8427022}
# 隐藏卡片的两个注册闭包（原厂指令），不填的话「还原成原版」的往返对不上
HIDE = {0x10F82E4: (0xA9BF79FD, 0xAA0F03FD, 0x94000004, 0xAA1D03EF, 0xA8C179FD, 0xD65F03C0),
        0x10F82B8: (0xA9BF79FD, 0xAA0F03FD, 0x94000006, 0xF9400BA1,
                    0xB800B001, 0xAA1D03EF, 0xA8C179FD, 0xD65F03C0)}
data = bytearray(25887664)
struct.pack_into("<12I", data, 0x1118A08, *([0xDEADBEEF] * 12))
for a, w in ADDRS.items():
    struct.pack_into("<I", data, a, w)
for a, ws in HIDE.items():
    struct.pack_into("<%dI" % len(ws), data, a, *ws)
open(sys.argv[1], "wb").write(bytes(data))
PYEOF
chk "$([ -s "$TMP/orig_input.so" ] && echo 1 || echo 0)" "合成原版 libapp.so"

echo "== 3. 跑 settings.sh 的 apply 流程 =="
FAKE_APP="$TMP/fake_app/libarm64.so"
mkdir -p "$TMP/fake_app"
cp "$TMP/orig_input.so" "$FAKE_APP"

SYNTH_SHA="$(sha256sum "$FAKE_APP" | cut -d' ' -f1)"
BYD_MODDIR="$TMP" BYD_SETTINGS_LIB=1 . "$TMP/settings.sh"
EXPECT_ORIG="$SYNTH_SHA"   # 用合成样本的 sha 冒充“原版”，只在本测试里有效
app_targets() { echo "$FAKE_APP"; }
load_conf
chk "$([ "$PER_ROW" = "5" ] && echo 1 || echo 0)" "读取 config.conf（per_row=$PER_ROW layout=$LAYOUT）"
chk "$([ "$(profile_path)" = "$TMP/profiles/per-row5-slot-2r.txt" ] && echo 1 || echo 0)" "选中 per-row5-slot-2r"

if apply_all; then chk 1 "apply_all 执行成功"; else chk 0 "apply_all 执行成功"; fi

SHELL_SHA="$(sha256sum "$FAKE_APP" | cut -d' ' -f1)"
SIZE="$(stat -c %s "$FAKE_APP" 2>/dev/null || wc -c < "$FAKE_APP")"
chk "$([ "$SIZE" = "25887664" ] && echo 1 || echo 0)" "产物大小保持 25887664（实际 $SIZE）"
chk "$([ "$SHELL_SHA" != "$(sha256sum "$TMP/orig_input.so" | cut -d' ' -f1)" ] && echo 1 || echo 0)" "产物确实被改写了"

echo "== 4. 切换档位后重新 apply =="
printf 'PER_ROW=3\nROWS=2\nLAYOUT=slot\n' > "$TMP/config.conf"
cp "$TMP/orig_input.so" "$FAKE_APP"
rm -rf "$TMP/cache"
load_conf
apply_all && chk 1 "切到每排 3 个后 apply" || chk 0 "切到每排 3 个后 apply"
SHA3="$(sha256sum "$FAKE_APP" | cut -d' ' -f1)"
"$PY" - "$FAKE_APP" > "$TMP/chk.txt" 2>&1 <<'PYEOF'
import struct, sys
data = bytearray(open(sys.argv[1], 'rb').read())
w = struct.unpack_from('<I', data, 0x1111164)[0]
print('per_row 落地 =', (w >> 5) & 0xFFFF if (w & 0x7F800000) == 0x52800000 else 'bad')
PYEOF
chk "$(grep -q 'per_row 落地 = 3' "$TMP/chk.txt" && echo 1 || echo 0)" "每排 3 个的指令字已写入（$(cat "$TMP/chk.txt")）"

echo "== 5. 与 Python 版逐字节比对 =="
if [ -n "$PY" ]; then
  printf 'PER_ROW=5\nROWS=2\nLAYOUT=slot\n' > "$TMP/config.conf"
  cp "$TMP/orig_input.so" "$FAKE_APP"
  rm -rf "$TMP/cache"
  load_conf
  apply_all >/dev/null
  SHELL5="$(sha256sum "$FAKE_APP" | cut -d' ' -f1)"
  "$PY" "$HERE/apply_profile.py" "$TMP/orig_input.so" \
      "$TMP/profiles/per-row5-slot-2r.txt" "$TMP/python_out.so" >/dev/null
  PY5="$(sha256sum "$TMP/python_out.so" | cut -d' ' -f1)"
  chk "$([ "$SHELL5" = "$PY5" ] && echo 1 || echo 0)" "shell 与 python 产物一致（$SHELL5）"
else
  echo "  SKIP python 不可用"
fi

echo "== 6. 还原流程 =="
printf 'PER_ROW=5\nROWS=2\nLAYOUT=slot\n' > "$TMP/config.conf"
cp "$TMP/orig_input.so" "$FAKE_APP"
rm -rf "$TMP/cache"
BYD_MODDIR="$TMP" BYD_SETTINGS_LIB=1 . "$TMP/settings.sh"
EXPECT_ORIG="$SYNTH_SHA"
app_targets() { echo "$FAKE_APP"; }
load_conf
apply_all >/dev/null
chk "$([ "$(sha256sum "$FAKE_APP" | cut -d' ' -f1)" != "$SYNTH_SHA" ] && echo 1 || echo 0)" "先打上补丁"
restore_orig >/dev/null 2>&1
chk "$([ "$(sha256sum "$FAKE_APP" | cut -d' ' -f1)" = "$SYNTH_SHA" ] && echo 1 || echo 0)" "reset 能还原原版字节"

echo "== 7. App 升级后卸载不能误覆盖 =="
# 造一份「别的版本」的 libapp.so（同尺寸、不同内容），模拟 App 升级
"$PY" - "$TMP/foreign.so" <<'PYEOF'
import sys
b = bytearray(b"\x11" * 25887664)
b[:4] = b"\x7fELF"
open(sys.argv[1], "wb").write(bytes(b))
PYEOF
cp "$TMP/foreign.so" "$FAKE_APP"
FOREIGN_SHA="$(sha256sum "$FAKE_APP" | cut -d' ' -f1)"
BYD_MODDIR="$TMP" BYD_SETTINGS_LIB=1 . "$TMP/settings.sh"
app_targets() { echo "$FAKE_APP"; }
OUT="$(restore_orig 2>&1)"
chk "$([ "$(sha256sum "$FAKE_APP" | cut -d' ' -f1)" = "$FOREIGN_SHA" ] && echo 1 || echo 0)" "非本模块产物不覆盖（备份没被写回去）"
chk "$(echo "$OUT" | grep -q '不是本模块打的补丁' && echo 1 || echo 0)" "并且明确提示已跳过（$OUT）"

echo "== 8. uninstall.sh 走同一条还原逻辑 =="
MOD_UN="$TMP/uninst"
mkdir -p "$MOD_UN"
cp -r "$TMP/profiles" "$MOD_UN/profiles"
cp "$TMP/settings.sh" "$MOD_UN/settings.sh"
cp "$REPO/module/uninstall.sh" "$MOD_UN/uninstall.sh"
cp "$TMP/orig_input.so" "$MOD_UN/orig_libapp_919.so"
printf 'PER_ROW=4\nROWS=2\nLAYOUT=slot\n' > "$MOD_UN/config.conf"
cp "$TMP/orig_input.so" "$FAKE_APP"
BYD_MODDIR="$MOD_UN" BYD_SETTINGS_LIB=1 . "$MOD_UN/settings.sh"
EXPECT_ORIG="$SYNTH_SHA"
app_targets() { echo "$FAKE_APP"; }
load_conf
apply_all >/dev/null
chk "$([ "$(sha256sum "$FAKE_APP" | cut -d' ' -f1)" != "$SYNTH_SHA" ] && echo 1 || echo 0)" "uninstall 场景：先打补丁"
BYD_APP_TARGET="$FAKE_APP" bash "$MOD_UN/uninstall.sh" >/dev/null 2>&1
chk "$([ "$(sha256sum "$FAKE_APP" | cut -d' ' -f1)" = "$SYNTH_SHA" ] && echo 1 || echo 0)" "卸载脚本把原版还原回来了"

echo "== 9. 第二次开机不重复干活 =="
printf 'PER_ROW=4\nROWS=2\nLAYOUT=slot\n' > "$TMP/config.conf"
rm -rf "$TMP/cache" "$TMP/applied.sha" "$TMP/applied.state" "$TMP/bydrow2_magisk.log"
cp "$TMP/orig_input.so" "$FAKE_APP"
BYD_MODDIR="$TMP" BYD_SETTINGS_LIB=1 . "$TMP/settings.sh"
EXPECT_ORIG="$SYNTH_SHA"
app_targets() { echo "$FAKE_APP"; }
load_conf
apply_all >/dev/null
chk "$(grep -q 'copied ok' "$TMP/bydrow2_magisk.log" && echo 1 || echo 0)" "首次 apply 真的写了文件"

: > "$TMP/bydrow2_magisk.log"
apply_all >/dev/null
chk "$(grep -q 'fast skip' "$TMP/bydrow2_magisk.log" && echo 1 || echo 0)" "第二次开机走快路径（不做任何替换）"
chk "$(! grep -q 'copied ok' "$TMP/bydrow2_magisk.log" && echo 1 || echo 0)" "第二次开机没有复制/写盘动作"

: > "$TMP/bydrow2_magisk.log"
cmd_set per_row 3 >/dev/null
load_conf
apply_all >/dev/null
chk "$(! grep -q 'fast skip' "$TMP/bydrow2_magisk.log" && echo 1 || echo 0)" "换档位后不走快路径"
chk "$(grep -q 'copied ok' "$TMP/bydrow2_magisk.log" && echo 1 || echo 0)" "换档位后重新打了补丁"

echo "== 10. 每排 5 个自动开启 dense =="
printf 'PER_ROW=4\nROWS=2\nLAYOUT=slot\nDENSE=0\nSO_PER_ROW=\nSO_LAYOUT=\nSO_ROWS=\n' > "$TMP/config.conf"
BYD_MODDIR="$TMP" BYD_SETTINGS_LIB=1 . "$TMP/settings.sh"
load_conf
cmd_set per_row 5 >/dev/null
load_conf
chk "$([ "$DENSE" = "1" ] && echo 1 || echo 0)" "set per_row 5 后 DENSE=1"
chk "$(basename "$(profile_path)" | grep -q 'dense' && echo 1 || echo 0)" "选中的是 dense profile（$(basename "$(profile_path)" 2>/dev/null)）"
cmd_set per_row 4 >/dev/null
load_conf
chk "$([ "$DENSE" = "0" ] && echo 1 || echo 0)" "set per_row 4 后 DENSE 自动回 0"
chk "$(! basename "$(profile_path)" | grep -q 'dense' && echo 1 || echo 0)" "回到普通 profile"
cmd_set dense 1 >/dev/null
load_conf
chk "$([ "$(conf_get DENSE 0)" = "1" ] && echo 1 || echo 0)" "手动 set dense 1 能生效且写回 config"

echo "== 11. diag 逐字比对 =="
printf 'PER_ROW=4\nROWS=2\nLAYOUT=slot\nDENSE=0\n' > "$TMP/config.conf"
cp "$TMP/orig_input.so" "$FAKE_APP"
rm -rf "$TMP/cache" "$TMP/applied.sha" "$TMP/applied.state"
BYD_MODDIR="$TMP" BYD_SETTINGS_LIB=1 . "$TMP/settings.sh"
EXPECT_ORIG="$SYNTH_SHA"
app_targets() { echo "$FAKE_APP"; }
load_conf
apply_all >/dev/null
OUT="$(cmd_diag 2>&1)"
chk "$(echo "$OUT" | grep -q '0 条不一致' && echo 1 || echo 0)" "diag: 应用后逐字比对全部一致"
chk "$(echo "$OUT" | grep -q '补丁确实在这个文件里' && echo 1 || echo 0)" "diag: 给出「在文件里」的结论"
cp "$TMP/orig_input.so" "$FAKE_APP"
OUT="$(cmd_diag 2>&1)"
chk "$(echo "$OUT" | grep -q '条不一致' && ! echo "$OUT" | grep -q '0 条不一致' && echo 1 || echo 0)" "diag: 换成原版后能报出不一致"

echo "== 12. applied.sha 丢失后仍能认出自己的补丁 =="
printf 'PER_ROW=5\nROWS=2\nLAYOUT=slot\nDENSE=1\n' > "$TMP/config.conf"
cp "$TMP/orig_input.so" "$FAKE_APP"
rm -rf "$TMP/cache" "$TMP/applied.sha" "$TMP/applied.state"
BYD_MODDIR="$TMP" BYD_SETTINGS_LIB=1 . "$TMP/settings.sh"
EXPECT_ORIG="$SYNTH_SHA"
app_targets() { echo "$FAKE_APP"; }
load_conf
apply_all >/dev/null
DENSE5_SHA="$(sha256sum "$FAKE_APP" | cut -d' ' -f1)"
chk "$([ "$DENSE5_SHA" != "$SYNTH_SHA" ] && echo 1 || echo 0)" "先打成 5 个 + dense"

# 模拟模块升级：标记、缓存全被清掉
rm -rf "$TMP/cache" "$TMP/applied.sha" "$TMP/applied.state"
chk "$(is_patched_by_us "$FAKE_APP" && echo 1 || echo 0)" "没有 applied.sha 也能靠结构指纹认出来"

# 换回 4 个：以前这里会判成「版本不匹配」直接跳过，apply 返回 1
printf 'PER_ROW=4\nROWS=2\nLAYOUT=slot\nDENSE=0\n' > "$TMP/config.conf"
load_conf
if apply_all >/dev/null 2>&1; then chk 1 "换档位 apply 成功（不再 errno 1）"; else chk 0 "换档位 apply 成功（不再 errno 1）"; fi
chk "$([ "$(sha256sum "$FAKE_APP" | cut -d' ' -f1)" != "$DENSE5_SHA" ] && echo 1 || echo 0)" "文件确实换成了 4 个的版本"
OUT="$(cmd_status 2>&1)"
chk "$(echo "$OUT" | grep -q '状态     : 当前设置已生效' && echo 1 || echo 0)" "status 显示「当前设置已生效」而不是「未知」"

echo "== 13. dense 开关不会命中旧缓存 =="
printf 'PER_ROW=5\nROWS=2\nLAYOUT=slot\nDENSE=0\n' > "$TMP/config.conf"
cp "$TMP/orig_input.so" "$FAKE_APP"
rm -rf "$TMP/cache" "$TMP/applied.sha" "$TMP/applied.state"
load_conf
apply_all >/dev/null
SHA_NODENSE="$(sha256sum "$FAKE_APP" | cut -d' ' -f1)"
cmd_set dense 1 >/dev/null
load_conf
cp "$TMP/orig_input.so" "$FAKE_APP"
apply_all >/dev/null
SHA_DENSE="$(sha256sum "$FAKE_APP" | cut -d' ' -f1)"
chk "$([ "$SHA_NODENSE" != "$SHA_DENSE" ] && echo 1 || echo 0)" "开了 dense 后产物不同（缓存没串）"

echo "== 14. 只切 dense 开关也必须重新打补丁 =="
printf 'PER_ROW=5\nROWS=2\nLAYOUT=slot\nDENSE=0\n' > "$TMP/config.conf"
cp "$TMP/orig_input.so" "$FAKE_APP"
rm -rf "$TMP/cache" "$TMP/applied.sha" "$TMP/applied.state"
BYD_MODDIR="$TMP" BYD_SETTINGS_LIB=1 . "$TMP/settings.sh"
EXPECT_ORIG="$SYNTH_SHA"
app_targets() { echo "$FAKE_APP"; }
load_conf
apply_all >/dev/null
SHA_A="$(sha256sum "$FAKE_APP" | cut -d' ' -f1)"

: > "$TMP/bydrow2_magisk.log"
cmd_set dense 1 >/dev/null
load_conf
apply_all >/dev/null
SHA_B="$(sha256sum "$FAKE_APP" | cut -d' ' -f1)"
chk "$([ "$SHA_A" != "$SHA_B" ] && echo 1 || echo 0)" "只切 dense 后产物变了"
chk "$(! grep -q 'fast skip' "$TMP/bydrow2_magisk.log" && echo 1 || echo 0)" "没有被 fast skip 吃掉"
chk "$(grep -q 'copied ok' "$TMP/bydrow2_magisk.log" && echo 1 || echo 0)" "确实重新写了文件"

echo "== 15. profile 内容变了，缓存必须失效 =="
printf 'PER_ROW=5\nROWS=2\nLAYOUT=slot\nDENSE=1\n' > "$TMP/config.conf"
cp "$TMP/orig_input.so" "$FAKE_APP"
rm -rf "$TMP/cache" "$TMP/applied.sha" "$TMP/applied.state"
BYD_MODDIR="$TMP" BYD_SETTINGS_LIB=1 . "$TMP/settings.sh"
EXPECT_ORIG="$SYNTH_SHA"
app_targets() { echo "$FAKE_APP"; }
load_conf
apply_all >/dev/null
SHA_OLD="$(sha256sum "$FAKE_APP" | cut -d' ' -f1)"
# 模拟「模块升级后 profile 内容变了」：往 profile 里加一条真实的补丁字（改回原厂值）
cp "$TMP/profiles/per-row5-slot-2r-dense.txt" "$TMP/profiles/per-row5-slot-2r-dense.bak"
printf '1111164:f8427064\n' >> "$TMP/profiles/per-row5-slot-2r-dense.txt"
: > "$TMP/bydrow2_magisk.log"
load_conf
apply_all >/dev/null
SHA_NEW="$(sha256sum "$FAKE_APP" | cut -d' ' -f1)"
chk "$([ "$SHA_OLD" != "$SHA_NEW" ] && echo 1 || echo 0)" "profile 变了之后产物跟着变（没吃旧缓存）"
chk "$(grep -q 'cache stale' "$TMP/bydrow2_magisk.log" && echo 1 || echo 0)" "日志明确写了 cache stale"
mv "$TMP/profiles/per-row5-slot-2r-dense.bak" "$TMP/profiles/per-row5-slot-2r-dense.txt"

echo "== 16. 隐藏爱车页卡片（智慧生态 / 地图服务） =="
# 两个隐藏目标：把 WidgetRegistry 的注册闭包整段换成「取池里的 SizedBox.shrink() + ret」
HIDE_WORD=f9677b60      # ldr x0, [x27, #0x4ef0]
ORIG_ECO=a9bf79fd       # 原厂闭包首条 stp
printf 'PER_ROW=4\nROWS=2\nLAYOUT=slot\nDENSE=0\nHIDE_ECO=1\nHIDE_MAP=1\n' > "$TMP/config.conf"
cp "$TMP/orig_input.so" "$FAKE_APP"
rm -rf "$TMP/cache" "$TMP/applied.sha" "$TMP/applied.state"
BYD_MODDIR="$TMP" BYD_SETTINGS_LIB=1 . "$TMP/settings.sh"
EXPECT_ORIG="$SYNTH_SHA"
app_targets() { echo "$FAKE_APP"; }
load_conf
chk "$([ "$HIDE_ECO" = "1" ] && [ "$HIDE_MAP" = "1" ] && echo 1 || echo 0)" "config.conf 里两个隐藏开关被读进来"
chk "$(basename "$(cache_file)" | grep -q '_he_hm' && echo 1 || echo 0)" "缓存文件名带 hide 后缀（$(basename "$(cache_file)")）"
apply_all >/dev/null
chk "$([ "$(read_word "$FAKE_APP" 10f82e4)" = "$HIDE_WORD" ] && echo 1 || echo 0)" "智慧生态闭包已改成返回 SizedBox.shrink()"
chk "$([ "$(read_word "$FAKE_APP" 10f82b8)" = "$HIDE_WORD" ] && echo 1 || echo 0)" "地图服务闭包已改成返回 SizedBox.shrink()"
HIDE_SHA="$(sha256sum "$FAKE_APP" | cut -d' ' -f1)"
chk "$([ "$HIDE_SHA" != "$SYNTH_SHA" ] && echo 1 || echo 0)" "产物确实变了（$HIDE_SHA）"

# 与 Python 的 build_patch.py（同一档位 + --hide both）逐字节对拍
if [ -n "$PY" ]; then
  "$PY" "$HERE/build_patch.py" "$TMP/orig_input.so" "$TMP/py_hide.so" \
      --per-row 4 --rows 2 --layout slot --hide both --relaxed >/dev/null 2>&1
  PY_HIDE="$(sha256sum "$TMP/py_hide.so" | cut -d' ' -f1)"
  chk "$([ "$HIDE_SHA" = "$PY_HIDE" ] && echo 1 || echo 0)" "shell（布局 + 2 份 hide profile）与 python 产物一致"
else
  echo "  SKIP python 不可用"
fi

# 只切隐藏开关也必须重打（快路径要失效、缓存不能串）
: > "$TMP/bydrow2_magisk.log"
cmd_set hide_map 0 >/dev/null
load_conf
apply_all >/dev/null
chk "$(! grep -q 'fast skip' "$TMP/bydrow2_magisk.log" && echo 1 || echo 0)" "只关掉地图服务隐藏也重新打了补丁"
chk "$(grep -q 'copied ok' "$TMP/bydrow2_magisk.log" && echo 1 || echo 0)" "并且真的写了文件"
chk "$([ "$(read_word "$FAKE_APP" 10f82b8)" = "$ORIG_ECO" ] && echo 1 || echo 0)" "地图服务闭包退回原厂"
chk "$([ "$(read_word "$FAKE_APP" 10f82e4)" = "$HIDE_WORD" ] && echo 1 || echo 0)" "智慧生态仍然是隐藏的"

cmd_set hide_ecology 0 >/dev/null
load_conf
cp "$TMP/orig_input.so" "$FAKE_APP"
rm -rf "$TMP/cache"
apply_all >/dev/null
chk "$([ "$(read_word "$FAKE_APP" 10f82e4)" = "$ORIG_ECO" ] && echo 1 || echo 0)" "两个开关都关掉后闭包全部还原"
chk "$([ "$(sha256sum "$FAKE_APP" | cut -d' ' -f1)" != "$HIDE_SHA" ] && echo 1 || echo 0)" "关掉隐藏后产物与「带隐藏」不同"

echo
if [ "$FAIL" = "0" ]; then echo "模块脚本自检全部通过"; else echo "模块脚本自检存在失败项"; fi
exit "$FAIL"
