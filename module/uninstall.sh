#!/system/bin/sh
MODDIR=${0%/*}
[ -z "$MODDIR" ] && MODDIR=/data/adb/modules/bydrow2_919
ORIG="$MODDIR/orig_libapp_919.so"
[ -f "$ORIG" ] || exit 0
for d in /data/app/*/com.byd.aeri.caranywhere* /data/app/com.byd.aeri.caranywhere*; do
  [ -d "$d" ] || continue
  f="$d/lib/arm64/libapp.so"
  [ -f "$f" ] || continue
  cp -f "$ORIG" "$f" 2>/dev/null
  chown 1000:1000 "$f" 2>/dev/null
  chmod 755 "$f" 2>/dev/null
  chcon u:object_r:apk_data_file:s0 "$f" 2>/dev/null
done
