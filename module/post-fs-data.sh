#!/system/bin/sh
# 开机最早阶段按当前设置打补丁（/data/app 此时可能还没挂好，service.sh 会再补一次）
MODDIR=${0%/*}
[ -d "$MODDIR/profiles" ] || MODDIR=/data/adb/modules/bydrow2_919
[ -x "$MODDIR/settings.sh" ] || chmod 755 "$MODDIR/settings.sh" 2>/dev/null
: > "$MODDIR/bydrow2_magisk.log" 2>/dev/null
echo "=== post-fs-data $(date) uid=$(id -u) ===" >> "$MODDIR/bydrow2_magisk.log"
sh "$MODDIR/settings.sh" apply >/dev/null 2>&1
exit 0
