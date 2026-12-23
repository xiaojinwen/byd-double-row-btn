#!/system/bin/sh
MODDIR=${0%/*}
[ -z "$MODDIR" ] && MODDIR=/data/adb/modules/bydrow2_919
"$MODDIR/post-fs-data.sh" >/dev/null 2>&1
mkdir -p /sdcard/Download/DSH-Go 2>/dev/null
OUT=/sdcard/Download/DSH-Go/bydrow2_magisk.log
{
  echo "=== action $(date) uid=$(id -u) ==="
  cat "$MODDIR/bydrow2_magisk.log" 2>/dev/null
  echo "--- target ---"
  for f in /data/app/*/com.byd.aeri.caranywhere*/lib/arm64/libapp.so; do
    [ -f "$f" ] || continue
    echo "$f"
    ls -ln "$f" 2>/dev/null
    sha256sum "$f" 2>/dev/null
  done
} > "$OUT" 2>&1
chmod 644 "$OUT" 2>/dev/null
