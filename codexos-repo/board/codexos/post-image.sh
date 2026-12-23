#!/bin/sh
# 保留 System.map 供 scripts/profile_boot.py 使用，再移除 vmlinux 的符號表
set -e
cp "$BUILD_DIR"/linux-6.12.9/System.map "$BINARIES_DIR/System.map"
"$HOST_DIR"/bin/x86_64-buildroot-linux-gnu-strip -s "$BINARIES_DIR/vmlinux"
