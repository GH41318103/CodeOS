#!/bin/bash
# CodexOS 一鍵重建：用法 ./scripts/build.sh [建置資料夾，預設 ~/codexos-build]
set -e
# WSL 會帶入含空格的 Windows PATH，Buildroot 不接受，所以只用 Linux 的路徑
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
BR_VER=2025.02
BR_SHA256=f9444c2e3054e0b3d0f555ab8130520bd08cdb95196233672b52b9569d14c97f
HERE="$(cd "$(dirname "$0")/.." && pwd)"
WORK="${1:-$HOME/codexos-build}"
INIT_BIN="$HERE/board/codexos/rootfs-overlay/sbin/codex-init"

command -v gcc-14 >/dev/null || { echo "需要 gcc-14（sudo apt install gcc-14 g++-14）"; exit 1; }

mkdir -p "$WORK"
cd "$WORK"
if [ ! -f "buildroot-$BR_VER.tar.gz" ]; then
  wget -q "https://buildroot.org/downloads/buildroot-$BR_VER.tar.gz"
fi
echo "$BR_SHA256  buildroot-$BR_VER.tar.gz" | sha256sum -c -
[ -d "buildroot-$BR_VER" ] || tar xf "buildroot-$BR_VER.tar.gz"

cd "buildroot-$BR_VER"
make BR2_EXTERNAL="$HERE" codexos_defconfig

# 先準備交叉編譯器，再把 codex-init.c 編譯進 overlay
make HOSTCC=gcc-14 HOSTCXX=g++-14 -j"$(nproc)" toolchain
mkdir -p "$(dirname "$INIT_BIN")"
output/host/bin/x86_64-buildroot-linux-gnu-gcc -static -Os "$HERE/codex-init.c" -o "$INIT_BIN"
chmod 755 "$INIT_BIN"

make HOSTCC=gcc-14 HOSTCXX=g++-14 -j"$(nproc)"

echo "=== 結果檔案的雜湊值（用來比對是否重現）==="
sha256sum output/images/vmlinux output/images/rootfs.squashfs
echo "產物位置：$PWD/output/images"
echo "Toolchain 與 Codex 層請另外執行 scripts/build_layers.sh"
