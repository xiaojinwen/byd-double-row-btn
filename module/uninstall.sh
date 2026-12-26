#!/system/bin/sh
# 卸载时把原版 libapp.so 还原回去。
#
# 关键点：只还原「确认是本模块打的补丁」的那份文件。
# 如果 App 已经升级过（libapp.so 换成了新版本），这里会主动跳过——拿旧备份
# 覆盖新版本会直接把 App 搞崩。逻辑复用 settings.sh 的 restore_orig。
MODDIR=${0%/*}
[ -d "$MODDIR/profiles" ] || MODDIR=/data/adb/modules/bydrow2_919

if [ ! -f "$MODDIR/settings.sh" ]; then
  echo "settings.sh 缺失，跳过还原"
  exit 0
fi

BYD_SETTINGS_LIB=1 . "$MODDIR/settings.sh"
restore_orig
rm -rf "$MODDIR/cache" 2>/dev/null
exit 0
