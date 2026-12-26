#!/system/bin/sh
# KernelSU / Magisk 里点模块的 ▶ 执行：打印设置与状态并导出日志。
# 也可以带参数直接改设置，例如在终端里：
#   sh /data/adb/modules/bydrow2_919/action.sh set per_row 5
#   sh /data/adb/modules/bydrow2_919/action.sh apply
MODDIR=${0%/*}
[ -d "$MODDIR/profiles" ] || MODDIR=/data/adb/modules/bydrow2_919
OUT=/sdcard/Download/DSH-Go/bydrow2_magisk.log

case "$1" in
  set|apply|reset|restore)
    sh "$MODDIR/settings.sh" "$@"
    rc=$?
    [ "$1" = "set" ] && sh "$MODDIR/settings.sh" apply
    exit $rc
    ;;
esac

mkdir -p /sdcard/Download/DSH-Go 2>/dev/null
{
  echo "=== action $(date) uid=$(id -u) ==="
  sh "$MODDIR/settings.sh" status 2>&1
  echo "--- log ---"
  cat "$MODDIR/bydrow2_magisk.log" 2>/dev/null
} | tee "$OUT" 2>/dev/null
chmod 644 "$OUT" 2>/dev/null
exit 0
