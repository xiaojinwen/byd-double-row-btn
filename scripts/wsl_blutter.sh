#!/usr/bin/env bash
# 在 WSL 里一键跑 blutter，把 libapp.so 还原成带类名/函数名的伪代码。
#
#   bash scripts/wsl_blutter.sh
#
# 前提：WSL 里已导入一个 Ubuntu 根文件系统（本项目用 wsl --import 装的 Ubuntu-Dev，
#       distro 落在 E:\WSL\Ubuntu）。导入的 rootfs 默认就是 root，无需 sudo。
#
# 产出：temp/blutter_out/ 下的 pp.txt（带符号的伪代码）等。
set -euo pipefail

if [ "$(id -u)" = "0" ]; then SUDO=""; else SUDO="sudo"; fi

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="$REPO_DIR/temp/work"
OUT="$REPO_DIR/temp/blutter_out"
LIBDIR="$REPO_DIR/temp/blutter_lib"

echo "== 0. 环境 =="
echo "user=$(id -un) arch=$(uname -m) distro=$(. /etc/os-release && echo "$PRETTY_NAME")"

echo "== 1. 依赖 =="
$SUDO apt-get update -qq
DEBIAN_FRONTEND=noninteractive $SUDO apt-get install -y -qq \
  git cmake ninja-build build-essential python3 python3-pip python3-requests \
  python3-pyelftools unzip curl ca-certificates \
  libicu-dev liblzma-dev zlib1g-dev pkg-config libssl-dev \
  libcapstone-dev >/dev/null

echo "== 2. 准备 lib 目录 =="
mkdir -p "$LIBDIR" "$OUT"
cp -f "$WORK/libapp_orig.so" "$LIBDIR/libapp.so"
cp -f "$WORK/libflutter.so" "$LIBDIR/libflutter.so"
ls -l "$LIBDIR"

echo "== 3. 拉 blutter =="
if [ ! -d "$HOME/blutter/.git" ]; then
  rm -rf "$HOME/blutter"
  git clone --depth 1 https://github.com/worawit/blutter "$HOME/blutter"
fi
cd "$HOME/blutter"

echo "== 4. 跑 blutter（会自动下载对应 Dart SDK 并构建，第一次比较久）=="
python3 blutter.py "$LIBDIR" "$OUT"

echo "== 5. 结果 =="
ls -la "$OUT" | head -40
if [ -f "$OUT/pp.txt" ]; then
  echo "---- pp.txt 行数: $(wc -l < "$OUT/pp.txt") ----"
  grep -n -i -E 'firstScreenHeight|secondScreenHeight|calculateFirstScreenCount|buildScreen|QuickControlCell' \
    "$OUT/pp.txt" | head -60
fi
