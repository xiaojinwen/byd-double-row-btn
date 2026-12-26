#!/system/bin/sh
# 开机完成后再确认一次（此时 /data/app 完全可用），并把日志导出到内置存储
MODDIR=${0%/*}
[ -d "$MODDIR/profiles" ] || MODDIR=/data/adb/modules/bydrow2_919
LOG="$MODDIR/bydrow2_magisk.log"
OUT=/sdcard/Download/DSH-Go/bydrow2_magisk.log

echo "=== service $(date) ===" >> "$LOG"
sh "$MODDIR/settings.sh" apply >/dev/null 2>&1

mkdir -p /sdcard/Download/DSH-Go 2>/dev/null
{
  echo "=== service $(date) ==="
  cat "$LOG" 2>/dev/null
  echo "--- settings ---"
  sh "$MODDIR/settings.sh" get 2>/dev/null
  echo "--- target ---"
  for f in /data/app/*/com.byd.aeri.caranywhere*/lib/arm64/libapp.so; do
    [ -f "$f" ] || continue
    echo "$f"
    ls -ln "$f" 2>/dev/null
    sha256sum "$f" 2>/dev/null
  done
} > "$OUT" 2>&1
chmod 644 "$OUT" 2>/dev/null
