#!/system/bin/sh
# ============================================================================
# BYD 车控按钮布局设置 —— 设置页（WebUI）和终端共用的唯一入口
#
#   settings.sh get                     打印当前设置（KEY=VALUE，给设置页解析）
#   settings.sh show                    人类可读的设置与状态
#   settings.sh set per_row 5           每排 3/4/5 个
#   settings.sh set rows 2              排数 1/2/3
#   settings.sh set layout slot         布局 slot=占位 / flow=顺排
#   settings.sh set hide_ecology 1      隐藏爱车页「智慧生态」卡片（1=隐藏 0=显示）
#   settings.sh set hide_map 1          隐藏爱车页「地图服务」卡片
#   settings.sh apply                   按当前设置重新打补丁（立即生效需重启 App）
#   settings.sh status                  查看 App 里 libapp.so 的实际状态
#   settings.sh reset                   还原原版 libapp.so
#
# 支持的 App：com.byd.aeri.caranywhere 9.19.0（libapp.so sha256 71b1c118...）
# ============================================================================
MODDIR=${BYD_MODDIR:-${0%/*}}
[ -d "$MODDIR/profiles" ] || MODDIR=/data/adb/modules/bydrow2_919

CONF="$MODDIR/config.conf"
LOG="$MODDIR/bydrow2_magisk.log"
PROFILES="$MODDIR/profiles"
CACHE="$MODDIR/cache"
PKG=com.byd.aeri.caranywhere

EXPECT_ORIG=71b1c11804c323a0977148946432c7467ceaa003b47083e3a805dce65d8c9129
KNOWN_V13=41f8985c9ec43d87262de27f573828914ee8c0b07c241e25d0d5a96336d03a72
EXPECT_SIZE=25887664

DEFAULT_PER_ROW=4
DEFAULT_ROWS=2
DEFAULT_LAYOUT=slot
DEFAULT_HIDE_ECO=0
DEFAULT_HIDE_MAP=0

CR=$(printf '\r')

logln() {
  mkdir -p "${LOG%/*}" 2>/dev/null
  echo "$@" >> "$LOG" 2>/dev/null
}

# ---------------------------------------------------------------- 配置读写
conf_get() {
  key="$1"
  fallback="$2"
  if [ -f "$CONF" ]; then
    val=$(grep -E "^${key}=" "$CONF" 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d ' \r')
  else
    val=""
  fi
  [ -z "$val" ] && val="$fallback"
  echo "$val"
}

load_conf() {
  PER_ROW=$(conf_get PER_ROW "$DEFAULT_PER_ROW")
  ROWS=$(conf_get ROWS "$DEFAULT_ROWS")
  LAYOUT=$(conf_get LAYOUT "$DEFAULT_LAYOUT")
  DENSE=$(conf_get DENSE "0")
  HIDE_ECO=$(conf_get HIDE_ECO "$DEFAULT_HIDE_ECO")
  HIDE_MAP=$(conf_get HIDE_MAP "$DEFAULT_HIDE_MAP")
  case "$PER_ROW" in 3|4|5) ;; *) PER_ROW=$DEFAULT_PER_ROW ;; esac
  case "$ROWS" in 1|2|3) ;; *) ROWS=$DEFAULT_ROWS ;; esac
  case "$LAYOUT" in slot|flow) ;; *) LAYOUT=$DEFAULT_LAYOUT ;; esac
  case "$DENSE" in 0|1) ;; *) DENSE=0 ;; esac
  case "$HIDE_ECO" in 0|1) ;; *) HIDE_ECO=$DEFAULT_HIDE_ECO ;; esac
  case "$HIDE_MAP" in 0|1) ;; *) HIDE_MAP=$DEFAULT_HIDE_MAP ;; esac
}

# 只覆盖 PER_ROW / ROWS / LAYOUT / DENSE / HIDE_*，其余键（SO_* 内置档位、注释）原样保留。
# 早先这里是整份重写，结果改一次档位就把 SO_* 抹掉，完整版的「直接复制」失效。
save_conf() {
  tmp="$CONF.tmp"
  : > "$tmp" 2>/dev/null
  if [ -f "$CONF" ]; then
    grep -vE '^(PER_ROW|ROWS|LAYOUT|DENSE|HIDE_ECO|HIDE_MAP)=' "$CONF" 2>/dev/null > "$tmp"
  fi
  {
    printf '\n'
    printf 'PER_ROW=%s\nROWS=%s\nLAYOUT=%s\nDENSE=%s\nHIDE_ECO=%s\nHIDE_MAP=%s\n' \
      "$PER_ROW" "$ROWS" "$LAYOUT" "$DENSE" "$HIDE_ECO" "$HIDE_MAP"
  } >> "$tmp"
  mv -f "$tmp" "$CONF" 2>/dev/null || cp -f "$tmp" "$CONF" 2>/dev/null
  rm -f "$tmp" 2>/dev/null
  chmod 644 "$CONF" 2>/dev/null
}

# 缓存只留当前档位那一份，避免切 3/4/5 累积出 75MB 的 .so
prune_cache() {
  keep="libapp_row${PER_ROW}_${LAYOUT}_${ROWS}r$([ "$DENSE" = "1" ] && echo "_dense")$(hide_suffix).so"
  for f in "$CACHE"/libapp_row*.so; do
    [ -f "$f" ] || continue
    [ "${f##*/}" = "$keep" ] && continue
    rm -f "$f" "$f.sha" 2>/dev/null
  done
}

profile_path() {
  p="$PROFILES/per-row$PER_ROW-$LAYOUT-${ROWS}r.txt"
  if [ "$DENSE" = "1" ]; then
    d="$PROFILES/per-row$PER_ROW-$LAYOUT-${ROWS}r-dense.txt"
    if [ -f "$d" ]; then
      echo "$d"
      return 0
    fi
    logln "dense profile missing: ${d##*/}，回退到普通档位"
  fi
  if [ -f "$p" ]; then
    echo "$p"
    return 0
  fi
  # 找不到就明确报错，绝不能拿 2 排的 profile 去顶 1 排/3 排 ——
  # 那样页容量和高度都是错的，界面上看着像“没生效”。
  logln "profile missing: ${p##*/}"
  return 1
}

# ---------------------------------------------------------------- 隐藏卡片
# 「智慧生态 / 地图服务」是两份独立 profile（hide-ecology / hide-map），地址和布局
# profile 不重叠，所以在任何档位上都能单独叠加或撤销。
hide_keys() {
  [ "$HIDE_ECO" = "1" ] && echo ecology
  [ "$HIDE_MAP" = "1" ] && echo map
}

# 只输出真实存在的 hide profile（找不到时另行提示，不当成致命错误）
hide_profiles() {
  for k in $(hide_keys); do
    p="$PROFILES/hide-$k.txt"
    [ -f "$p" ] && echo "$p"
  done
}

# 开关打开了但模块里没有对应 profile（旧模块包）——要明确报出来
hide_missing() {
  for k in $(hide_keys); do
    [ -f "$PROFILES/hide-$k.txt" ] || echo "$k"
  done
}

# 缓存文件名后缀：只切隐藏开关也必须换一份缓存，否则会命中旧产物
hide_suffix() {
  s=""
  [ "$HIDE_ECO" = "1" ] && s="${s}_he"
  [ "$HIDE_MAP" = "1" ] && s="${s}_hm"
  echo "$s"
}

hide_text() {
  t=""
  [ "$HIDE_ECO" = "1" ] && t="智慧生态"
  [ "$HIDE_MAP" = "1" ] && t="${t}$([ -n "$t" ] && echo "、")地图服务"
  [ -n "$t" ] && echo "隐藏 $t" || echo "两张卡片都显示"
}

# 参与打补丁的全部 profile 的内容指纹（布局 + 隐藏）。缓存键、applied.state、
# --force 判定都用它，任何一个 profile 变了就重打。
profiles_fingerprint() {
  fp=""
  p=$(profile_path 2>/dev/null)
  [ -n "$p" ] && fp=$(sha_of "$p")
  for hp in $(hide_profiles); do
    fp="${fp}$(sha_of "$hp")"
  done
  echo "$fp"
}

# ---------------------------------------------------------------- 按字写盘
# profile 行格式： <十六进制地址>:<8 位十六进制指令字>
# 指令字是内存里的 32 位字，写盘要按小端展开（高位字节写在后面）。
# 用 POSIX 参数展开切 hex，不依赖 ${var:off:len}，任何 sh 都能跑。
write_word() {
  file="$1"
  off="$2"
  hex="$3"
  h1=${hex%??????}          # 第 1 个字节（最高位）
  rest=${hex%????}
  h2=${rest#??}             # 第 2 个字节
  rest=${hex%??}
  h3=${rest#????}           # 第 3 个字节
  h4=${hex#??????}          # 第 4 个字节（最低位）
  printf "\\x$h4\\x$h3\\x$h2\\x$h1" | dd of="$file" bs=1 seek="$((0x$off))" conv=notrunc 2>/dev/null
}

# 只往已有文件里写指令字，不复制
write_profile_words() {
  dst="$1"
  prof="$2"
  n=0
  while IFS=: read -r off hex || [ -n "$off" ]; do
    # 容错：profile 如果被 Windows 编辑器存成 CRLF，行尾的 \r 会污染指令字
    case "$hex" in *"$CR") hex=${hex%?} ;; esac
    case "$off" in ''|'#'*) continue ;; esac
    write_word "$dst" "$off" "$hex" || return 1
    n=$((n + 1))
  done < "$prof"
  logln "applied $n words from ${prof##*/}"
  [ "$n" -gt 0 ]
}

apply_profile_file() {
  src="$1"
  dst="$2"
  prof="$3"
  cp -f "$src" "$dst" 2>/dev/null || return 1
  write_profile_words "$dst" "$prof"
}

# 就地还原成原版：写回 25 个原厂指令字，用 SHA256 校验结果。
# 这样卸载/切档位完全不依赖那份 25MB 的 orig_libapp_919.so。
revert_profile_path() {
  p="$PROFILES/revert-919.txt"
  [ -f "$p" ] && echo "$p"
}

revert_in_place() {
  f="$1"
  prof=$(revert_profile_path) || return 1
  [ -n "$prof" ] || return 1
  write_profile_words "$f" "$prof" || return 1
  [ "$(sha_of "$f")" = "$EXPECT_ORIG" ]
}

# ---------------------------------------------------------------- 构建缓存
# 模块里如果自带了预生成的 libapp_patched.so（v1.3 那种做法），且档位与当前
# 设置一致，就直接用它，不再走按字写盘 —— 更快，也不依赖 dd。
so_matches_conf() {
  [ -f "$MODDIR/libapp_patched.so" ] || return 1
  # 内置 .so 里没有隐藏补丁，所以只要开了隐藏就走 profile 路径
  [ "$HIDE_ECO" = "0" ] && [ "$HIDE_MAP" = "0" ] || return 1
  [ "$(conf_get SO_PER_ROW "")" = "$PER_ROW" ] &&
    [ "$(conf_get SO_LAYOUT "")" = "$LAYOUT" ] &&
    [ "$(conf_get SO_ROWS "")" = "$ROWS" ]
}

# 结果缓存在 $CACHE，切换档位时只重建一次，之后开机直接 cp。
build_patched() {
  orig="$1"
  out="$(cache_file)"
  mkdir -p "$CACHE" 2>/dev/null
  prune_cache
  prof=$(profile_path)
  # 缓存键必须包含 profile 内容指纹：换档位/改 profile 后旧缓存必须失效，
  # 否则会像之前那样「配置变了但复用了旧缓存」，看着像没生效。
  cur_prof_sha=$(profiles_fingerprint)
  if [ -f "$out" ] && [ -f "$out.sha" ] && [ -n "$cur_prof_sha" ] &&
     [ "$(cat "$out.profile" 2>/dev/null)" = "$cur_prof_sha" ]; then
    logln "cache hit ${out##*/}"
    echo "$out"
    return 0
  fi
  if [ -f "$out" ]; then
    logln "cache stale (profile changed), rebuilding ${out##*/}"
  fi
  if so_matches_conf; then
    cp -f "$MODDIR/libapp_patched.so" "$out" 2>/dev/null
    logln "using embedded libapp_patched.so (row$PER_ROW/$LAYOUT/${ROWS}r)"
  else
    if [ -z "$prof" ]; then
      logln "FAIL: 缺少 per-row$PER_ROW-$LAYOUT-${ROWS}r 的 profile，拒绝打补丁"
      return 1
    fi
    if ! apply_profile_file "$orig" "$out" "$prof"; then
      logln "build failed: profile=${prof##*/}"
      return 1
    fi
    # 布局写完再叠加隐藏 profile（两份地址不重叠，顺序无所谓，但保持固定）
    for hp in $(hide_profiles); do
      if ! write_profile_words "$out" "$hp"; then
        logln "build failed: hide profile ${hp##*/}"
        return 1
      fi
    done
    for k in $(hide_missing); do
      logln "WARN: hide-$k.txt 缺失，隐藏开关未生效"
    done
  fi
  size=$(stat -c %s "$out" 2>/dev/null)
  if [ "$size" != "$EXPECT_SIZE" ]; then
    logln "build failed: size=$size"
    return 1
  fi
  sha256sum "$out" 2>/dev/null | cut -d' ' -f1 > "$out.sha"
  printf '%s\n' "$cur_prof_sha" > "$out.profile" 2>/dev/null
  logln "build ok ${out##*/} sha=$(cat "$out.sha")"
  echo "$out"
}

# 缓存文件名必须带上 DENSE，否则「5 个不缩」和「5 个缩」会命中同一份缓存，
# 切了开关也不生效（之前就踩过这个坑）。
cache_file() {
  echo "$CACHE/libapp_row${PER_ROW}_${LAYOUT}_${ROWS}r$([ "$DENSE" = "1" ] && echo "_dense")$(hide_suffix).so"
}

cache_sha() {
  f="$(cache_file).sha"
  [ -f "$f" ] || return 0
  # 只有「缓存是用当前 profile 生成的」才算数；否则返回空，
  # 让 apply 继续走下去重新构建，而不是拿旧缓存的 sha 判「已经是目标状态」。
  p=$(profile_path 2>/dev/null)
  pf="$(cache_file).profile"
  if [ -n "$p" ] && [ -f "$pf" ] && [ "$(cat "$pf" 2>/dev/null)" = "$(profiles_fingerprint)" ]; then
    cat "$f"
  fi
}

orig_backup() {
  for c in "$MODDIR/orig_libapp_919.so" "$MODDIR/libapp_orig.so"; do
    [ -f "$c" ] && { echo "$c"; return 0; }
  done
  return 1
}

ensure_orig_backup() {
  src="$1"
  b=$(orig_backup) && { echo "$b"; return 0; }
  dst="$MODDIR/orig_libapp_919.so"
  cp -f "$src" "$dst" 2>/dev/null || return 1
  chmod 644 "$dst" 2>/dev/null
  logln "backup orig -> ${dst##*/}"
  echo "$dst"
}

app_targets() {
  # 测试/特殊情况可以指定单个目标，避免去扫 /data/app
  if [ -n "${BYD_APP_TARGET:-}" ]; then
    echo "$BYD_APP_TARGET"
    return 0
  fi
  for f in /data/app/*/com.byd.aeri.caranywhere*/lib/arm64/libapp.so \
           /data/app/com.byd.aeri.caranywhere*/lib/arm64/libapp.so; do
    [ -f "$f" ] && echo "$f"
  done
}

sha_of() { sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }

# 已知「本模块打出来的补丁版」sha256（9.19.0 原版的确定性产物 + v1.3 的产物）。
# 卸载/还原时用它判断 App 里那份到底是不是我们改的——不是我们改的一律不碰，
# 否则 App 升级后会被旧版本 .so 覆盖，直接崩。
KNOWN_PATCHED="61c3deb557bf16868cc79f3a2403d80beefbc3b06e0e455b1aee07e2f09cd166 \
1b1ee09c809e1ca490d0b0c02aeb0cf1182eaaee998f75994c4a8f40812a423d \
433e7a7654cbab5abadd61c9b28e8cf7475f0bfec90180e82cfb6f86ae89303f \
41f8985c9ec43d87262de27f573828914ee8c0b07c241e25d0d5a96336d03a72"

# 结构性指纹：我们重写过的 _firstScreenHeight 首指令是 ldur d2,[x1,#0x7f]，
# 原厂那条是 add x17,x27,#0x37,lsl#12。只看这一个字就能认出「这是我们打的」，
# 不依赖 applied.sha（模块升级会把它清掉）也不依赖档位白名单。
SIG_ADDR=1118a08
SIG_WORD=fc47f022

is_patched_by_us() {
  f="$1"
  [ -f "$f" ] || return 1
  sha=$(sha_of "$f")
  [ -n "$sha" ] || return 1
  [ "$sha" = "$EXPECT_ORIG" ] && return 1          # 本来就是原版
  if [ -f "$MODDIR/applied.sha" ]; then
    [ "$sha" = "$(cat "$MODDIR/applied.sha" 2>/dev/null)" ] && return 0
  fi
  for k in $KNOWN_PATCHED; do
    [ "$sha" = "$k" ] && return 0
  done
  # 白名单之外，再用结构性指纹兜底（任何档位、dense 开关都适用）
  [ "$(read_word "$f" "$SIG_ADDR")" = "$SIG_WORD" ] && return 0
  return 1                                          # 别的版本/被别的东西改过
}

# 「上一次已经打好的状态」= 档位 + 文件大小 + mtime。
# 每次开机先比这个，比中就直接跳过——不用把 25MB 的 libapp.so 整个读一遍算 sha256。
# 一旦换档位，档位那部分就对不上，会自动掉回完整的 sha256 校验。
# 快路径比对用的状态串。必须包含 DENSE 和 **profile 内容指纹**：
#   - 漏了 DENSE → 只切「按钮尺寸缩小」时状态不变，apply 直接快进，等于没点；
#   - 漏了 profile 指纹 → 模块升级换了新 profile，快路径仍然放行，用旧缓存。
# 这两个都实际踩过。
state_of() {
  echo "$PER_ROW:$LAYOUT:$ROWS:$DENSE:$HIDE_ECO$HIDE_MAP:$(profiles_fingerprint):$(stat -c %s "$1" 2>/dev/null):$(stat -c %Y "$1" 2>/dev/null)"
}

mark_applied() {
  f="$1"
  sha_of "$f" > "$MODDIR/applied.sha" 2>/dev/null
  state_of "$f" > "$MODDIR/applied.state" 2>/dev/null
}

# ---------------------------------------------------------------- 应用
apply_all() {
  load_conf
  logln "=== apply $(date) per_row=$PER_ROW rows=$ROWS layout=$LAYOUT dense=$DENSE hide=$HIDE_ECO/$HIDE_MAP ==="
  patched_sha=$(cache_sha)
  done_any=0
  for f in $(app_targets); do
    # 快路径：档位 + 大小 + mtime 与上次写进去的一致，就不读文件、不算哈希直接过。
    # 但缓存文件必须还在 —— 缓存被清掉时快路径会让我们误以为「已经打好了」。
    if [ -f "$MODDIR/applied.state" ] && [ -f "$MODDIR/applied.sha" ] &&
       [ -f "$(cache_file).sha" ] &&
       [ "$(state_of "$f")" = "$(cat "$MODDIR/applied.state" 2>/dev/null)" ]; then
      logln "fast skip: unchanged since last apply ($f)"
      done_any=1
      continue
    fi
    sha=$(sha_of "$f")
    logln "target=$f sha=$sha"
    if [ -n "$patched_sha" ] && [ "$sha" = "$patched_sha" ]; then
      logln "already at target config"
      mark_applied "$f"
      done_any=1
      continue
    fi
    # 三种来源：
    #   1) 文件是原版          -> 备份一份当源（首次安装）
    #   2) 文件是我们打过的    -> 用原版备份当源重新构建（换档位；v1.3 迁移同理）
    #   3) 其它（别的 App 版本）-> 一律不碰
    if [ "$sha" = "$EXPECT_ORIG" ]; then
      b=$(ensure_orig_backup "$f") || { logln "backup failed"; continue; }
    elif is_patched_by_us "$f"; then
      b=$(orig_backup)
      if [ -z "$b" ]; then
        # 没有备份也能救：就地写回原厂指令字，再用它重建
        logln "no backup, reverting in place before rebuild"
        revert_in_place "$f" || { logln "FAIL: 既无备份也无法就地还原，重装 App 可恢复"; continue; }
        b=$(ensure_orig_backup "$f") || { logln "backup failed after revert"; continue; }
      else
        logln "re-applying from backup (config switch)"
      fi
    else
      logln "version mismatch, skip (expect $EXPECT_ORIG, got $sha)"
      echo "跳过 $f：既不是 9.19.0 原版，也不是本模块打过的补丁（sha=$sha）。"
      echo "  如果是自己刷过别的补丁/别的模块改过，先跑 settings.sh reset 从备份恢复，再 apply。"
      continue
    fi
    out=$(build_patched "$b") || { logln "build failed"; continue; }
    chcon --reference="$f" "$out" 2>/dev/null || chcon u:object_r:apk_data_file:s0 "$out" 2>/dev/null
    if cp -f "$out" "$f" 2>>"$LOG"; then
      chown 1000:1000 "$f" 2>/dev/null
      chmod 755 "$f" 2>/dev/null
      chcon u:object_r:apk_data_file:s0 "$f" 2>/dev/null || true
      logln "copied ok sha=$(sha_of "$f")"
      # 记下写进去的 sha，卸载时据此判断这份到底是不是我们改的
      mark_applied "$f"
      done_any=1
    else
      logln "copy failed"
    fi
  done
  return $((1 - done_any))
}

restore_orig() {
  restored=0
  for f in $(app_targets); do
    sha=$(sha_of "$f")
    if [ "$sha" = "$EXPECT_ORIG" ]; then
      echo "跳过 $f（本来就是原版）"
      continue
    fi
    if ! is_patched_by_us "$f"; then
      # App 升级过 / 不是我们改的：绝不能拿旧备份覆盖，否则直接崩
      echo "跳过 $f（sha=${sha}，不是本模块打的补丁，可能是 App 已升级）"
      logln "restore skip $f sha=$sha"
      continue
    fi
    # 首选：就地写回 25 个原厂指令字（不需要任何备份文件）
    if revert_in_place "$f"; then
      echo "已还原 $f（就地写回原厂指令字）-> $(sha_of "$f")"
      logln "restore ok (revert) $f"
      restored=$((restored + 1))
      continue
    fi
    # 兜底：用原版备份覆盖
    b=$(orig_backup)
    if [ -n "$b" ] && cp -f "$b" "$f" 2>/dev/null; then
      chown 1000:1000 "$f" 2>/dev/null
      chmod 755 "$f" 2>/dev/null
      chcon u:object_r:apk_data_file:s0 "$f" 2>/dev/null
      echo "已还原 $f（原版备份覆盖）-> $(sha_of "$f")"
      logln "restore ok (backup) $f"
      restored=$((restored + 1))
      continue
    fi
    echo "还原失败 $f：既不匹配原版、也无法就地还原"
    logln "restore FAIL $f"
  done
  rm -f "$MODDIR/applied.sha" "$MODDIR/applied.state" 2>/dev/null
  rm -rf "$CACHE" 2>/dev/null
  logln "=== restore $(date) restored=$restored ==="
  return 0
}

# ---------------------------------------------------------------- 输出
# 从已经装进 App 目录的 libapp.so 里把补丁字读回来，和 profile 逐个比对。
# 用来区分「补丁没写进去」和「写进去了但语义不对」——这两种要查的方向完全不同。
read_word() {
  f="$1"
  off="$2"
  dd if="$f" bs=1 skip="$((0x$off))" count=4 2>/dev/null | od -An -tx4 2>/dev/null | tr -d ' \n'
}

cmd_diag() {
  load_conf
  prof=$(profile_path) || prof=""
  profs=""
  [ -n "$prof" ] && profs="$prof"
  for hp in $(hide_profiles); do profs="$profs $hp"; done
  echo "设置     : 每排 $PER_ROW / $ROWS 排 / $LAYOUT / DENSE=$DENSE / $(hide_text)"
  echo "profile  : ${prof:-缺失}"
  for hp in $(hide_profiles); do echo "hide     : ${hp##*/}"; done
  for k in $(hide_missing); do echo "hide     : hide-$k.txt 缺失（开关没生效）"; done
  echo "applied  : $(cat "$MODDIR/applied.sha" 2>/dev/null || echo '(无记录)')"
  echo "内置 .so : $([ -f "$MODDIR/libapp_patched.so" ] && echo 有 || echo 无)"
  for f in $(app_targets); do
    echo "目标     : $f"
    echo "实际 sha : $(sha_of "$f")"
    if [ -z "$profs" ]; then
      echo "（没有 profile，跳过逐字比对）"
      continue
    fi
    ok=0
    bad=0
    for pf in $profs; do
      while IFS=: read -r off hex || [ -n "$off" ]; do
        case "$hex" in *"$CR") hex=${hex%?} ;; esac
        case "$off" in ''|'#'*) continue ;; esac
        got=$(read_word "$f" "$off")
        if [ "$got" = "$hex" ]; then
          ok=$((ok + 1))
        else
          bad=$((bad + 1))
          echo "  不匹配 0x$off  期望 $hex  实际 ${got:-读取失败}"
        fi
      done < "$pf"
    done
    echo "逐字比对 : $ok 条一致，$bad 条不一致"
    if [ "$bad" = "0" ]; then
      echo "=> 补丁确实在这个文件里；界面不对说明是补丁的语义问题，不是没写进去"
    else
      echo "=> 补丁没完整写进去，先看日志 $(basename "$LOG")"
    fi
  done
}

cmd_status() {
  load_conf
  echo "模块目录   : $MODDIR"
  echo "设置       : 每排 $PER_ROW 个 / $ROWS 排 / 布局 $LAYOUT$([ "$DENSE" = "1" ] && echo " / cell 尺寸缩小")"
  echo "隐藏卡片   : $(hide_text)"
  echo "profile    : $(profile_path || echo '(缺失，该档位打不了补丁)')"
  for hp in $(hide_profiles); do echo "hide profile: ${hp##*/}"; done
  for k in $(hide_missing); do echo "hide profile: hide-$k.txt 缺失（开关没生效）"; done
  echo "缓存补丁   : $(cache_sha)"
  echo "原版备份   : $(orig_backup || echo '(无)')"
  if [ -f "$MODDIR/libapp_patched.so" ]; then
    if so_matches_conf; then
      echo "内置 .so   : 有（与当前设置一致，优先使用）"
    else
      echo "内置 .so   : 有（档位 row$(conf_get SO_PER_ROW '?')/$(conf_get SO_LAYOUT '?')/$(conf_get SO_ROWS '?')r，与当前设置不符，走 profile）"
    fi
  else
    echo "内置 .so   : 无（用 profile 按字写盘）"
  fi
  for f in $(app_targets); do
    sha=$(sha_of "$f")
    cs=$(cache_sha)
    if [ "$sha" = "$EXPECT_ORIG" ]; then
      state="原版（未打补丁）"
    elif [ -n "$cs" ] && [ "$sha" = "$cs" ]; then
      state="当前设置已生效"
    elif [ "$sha" = "$KNOWN_V13" ]; then
      state="v1.3 补丁版"
    elif is_patched_by_us "$f"; then
      state="已打补丁，但档位与当前设置不同（点「保存并生效」切换）"
    else
      state="未知（不是本模块打的，可能是别的 App 版本）"
    fi
    echo "目标       : $f"
    echo "  sha256   : $sha"
    echo "  状态     : $state"
  done
}

cmd_log() {
  tail -n "${1:-20}" "$LOG" 2>/dev/null || echo "(没有日志)"
}

cmd_get() {
  load_conf
  echo "PER_ROW=$PER_ROW"
  echo "ROWS=$ROWS"
  echo "LAYOUT=$LAYOUT"
  echo "DENSE=$DENSE"
  echo "HIDE_ECO=$HIDE_ECO"
  echo "HIDE_MAP=$HIDE_MAP"
  echo "PROFILE=$(profile_path)"
  echo "MODDIR=$MODDIR"
}

cmd_set() {
  key="$1"
  val="$2"
  load_conf
  case "$key" in
    per_row|PER_ROW)
      case "$val" in
        3|4) PER_ROW=$val; DENSE=0 ;;
        # 5 个默认把 cell 也缩小，否则一行 5 个会显得挤且高度不变
        5)   PER_ROW=$val; DENSE=1 ;;
        *) echo "per_row 只能是 3/4/5"; return 2 ;;
      esac ;;
    rows|ROWS)
      case "$val" in 1|2|3) ROWS=$val ;; *) echo "rows 只能是 1/2/3"; return 2 ;; esac ;;
    layout|LAYOUT)
      case "$val" in slot|flow) LAYOUT=$val ;; *) echo "layout 只能是 slot/flow"; return 2 ;; esac ;;
    dense|DENSE)
      case "$val" in 0|1) DENSE=$val ;; *) echo "dense 只能是 0/1"; return 2 ;; esac ;;
    hide_ecology|HIDE_ECO|hide_eco)
      case "$val" in 0|1) HIDE_ECO=$val ;; *) echo "hide_ecology 只能是 0/1"; return 2 ;; esac ;;
    hide_map|HIDE_MAP)
      case "$val" in 0|1) HIDE_MAP=$val ;; *) echo "hide_map 只能是 0/1"; return 2 ;; esac ;;
    *) echo "未知设置项: $key（可用 per_row / rows / layout / dense / hide_ecology / hide_map）"; return 2 ;;
  esac
  save_conf
  # 任何设置变更都让「已打好」的标记失效，逼下一次 apply 真的重打，
  # 免得状态串漏字段时被 fast skip 吃掉。
  rm -f "$MODDIR/applied.state" 2>/dev/null
  echo "已保存: 每排 $PER_ROW 个 / $ROWS 排 / 布局 $LAYOUT / $(hide_text)"
}

usage() {
  sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//'
}

# 被其它脚本 source 进来时只提供函数，不执行命令分发（scripts/test_shell.sh 用）
[ -n "$BYD_SETTINGS_LIB" ] && return 0 2>/dev/null

# ---------------------------------------------------------------- 分发
cmd="$1"
[ $# -gt 0 ] && shift

case "$cmd" in
  get)     cmd_get ;;
  show|status|"") cmd_status ;;
  diag|verify) cmd_diag ;;
  log|logs) cmd_log "$@" ;;
  set)     cmd_set "$@" ;;
  apply)
    load_conf
    # --force：清掉「已打好」标记，强制重新打一遍（怀疑没生效时用）
    case "${1:-}" in --force|-f) rm -f "$MODDIR/applied.state" 2>/dev/null ;; esac
    apply_all && echo "已应用：每排 $PER_ROW 个 / $ROWS 排 / 布局 $LAYOUT$([ "$DENSE" = "1" ] && echo " / cell 缩小") / $(hide_text)（重启 App 生效）"
    for k in $(hide_missing); do echo "警告：hide-$k.txt 缺失，该卡片仍会显示（重新刷入最新模块包）"; done
    ;;
  version|-v|--version)
    # WebUI 底部那行版本号靠它动态取，别再写死
    _v=$(grep -m1 '^version=' "$MODDIR/module.prop" 2>/dev/null | cut -d= -f2-)
    _c=$(grep -m1 '^versionCode=' "$MODDIR/module.prop" 2>/dev/null | cut -d= -f2-)
    echo "${_v:-unknown}${_c:+ ($_c)}"
    ;;
  reset|restore) restore_orig ;;
  help|-h|--help) usage ;;
  *) echo "未知命令: $cmd"; usage; exit 2 ;;
esac
