#!/system/bin/sh
MODDIR=${0%/*}
[ -z "$MODDIR" ] && MODDIR=/data/adb/modules/bydrow2_919
PATCH="$MODDIR/libapp_patched.so"
LOG="$MODDIR/bydrow2_magisk.log"
EXPECT_ORIG=71b1c11804c323a0977148946432c7467ceaa003b47083e3a805dce65d8c9129
EXPECT_PATCH=41f8985c9ec43d87262de27f573828914ee8c0b07c241e25d0d5a96336d03a72
: > "$LOG" 2>/dev/null
echo "=== post-fs-data $(date) uid=$(id -u) ===" >> "$LOG"
if [ ! -f "$PATCH" ]; then
  echo "patch missing: $PATCH" >> "$LOG"
  exit 0
fi
chmod 644 "$PATCH" 2>/dev/null
apply_one() {
  f="$1"
  [ -f "$f" ] || return 0
  sum=$(sha256sum "$f" 2>/dev/null | cut -d' ' -f1)
  sz=$(stat -c %s "$f" 2>/dev/null)
  echo "target=$f" >> "$LOG"
  echo "size=$sz sha=$sum" >> "$LOG"
  if [ "$sum" = "$EXPECT_PATCH" ]; then
    echo "already patched" >> "$LOG"
    return 0
  fi
  if [ "$sum" != "$EXPECT_ORIG" ]; then
    echo "version mismatch, skip" >> "$LOG"
    return 0
  fi
  [ -f "$MODDIR/orig_libapp_919.so" ] || cp -f "$f" "$MODDIR/orig_libapp_919.so" 2>/dev/null
  chcon --reference="$f" "$PATCH" 2>/dev/null || chcon u:object_r:apk_data_file:s0 "$PATCH" 2>/dev/null
  if cp -f "$PATCH" "$f" 2>> "$LOG"; then
    chown 1000:1000 "$f" 2>/dev/null
    chmod 755 "$f" 2>/dev/null
    chcon u:object_r:apk_data_file:s0 "$f" 2>/dev/null || true
    echo "copied ok sha=$(sha256sum "$f" 2>/dev/null | cut -d' ' -f1)" >> "$LOG"
  else
    echo "copy failed" >> "$LOG"
  fi
}
for d in /data/app/*/com.byd.aeri.caranywhere* /data/app/com.byd.aeri.caranywhere*; do
  [ -d "$d" ] || continue
  apply_one "$d/lib/arm64/libapp.so"
done
