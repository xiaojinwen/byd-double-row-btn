#!/system/bin/sh
MODDIR=${0%/*}
[ -z "$MODDIR" ] && MODDIR=/data/adb/modules/bydrow2_919
# 开机完成后再次确认补丁（此时 /data/app 已完全可用）
"$MODDIR/post-fs-data.sh" >/dev/null 2>&1
LOG="$MODDIR/bydrow2_magisk.log"
OUT=/sdcard/Download/DSH-Go/bydrow2_magisk.log
mkdir -p /sdcard/Download/DSH-Go 2>/dev/null
{
  echo "=== service $(date) ==="
  cat "$LOG" 2>/dev/null
  echo "--- target ---"
  for f in /data/app/*/com.byd.aeri.caranywhere*/lib/arm64/libapp.so; do
    [ -f "$f" ] || continue
    echo "$f"
    ls -ln "$f" 2>/dev/null
    sha256sum "$f" 2>/dev/null
  done
} > "$OUT" 2>&1
chmod 644 "$OUT" 2>/dev/null
