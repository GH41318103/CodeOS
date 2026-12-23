#!/bin/bash
# 產生 OverlayFS 的兩個唯讀層（不需要 root）
#   toolchain.squashfs：Python/pytest、GCC/make、Git（取自 Alpine Linux 套件）
#   codex.squashfs    ：OpenAI 官方發行的 Codex CLI（Rust 靜態執行檔）
# 用法：./scripts/build_layers.sh [輸出資料夾，預設為 codexos-repo 的上一層]
set -euo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

ALPINE=v3.22
MIRROR=https://dl-cdn.alpinelinux.org/alpine/$ALPINE
APK_PKG=apk-tools-static-2.14.15-r0.apk
APK_SHA256=1e3f3ef9b817b148990ebd266c3560b200741773b91cc6bfdb484bd929dce854
CODEX_VER=0.180.0
CODEX_SHA256=2cb8bcc392ab7d5a18e767bbd7350fbd88d499ada25d6ba7baaf33dc10b70cb2
PACKAGES="busybox bash ca-certificates-bundle python3 py3-pytest gcc musl-dev make git"

HERE="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$(cd "${1:-$HERE/..}" && pwd)"
# 下載檔放在專案旁的 downloads/（不佔用 WSL 所在的 C 槽）；
# 解壓需要保留 Linux 權限，所以用記憶體暫存（約 700 MB），結束後自動刪除
DL="${CODEXOS_DOWNLOADS:-$HERE/../downloads}"
for t in fakeroot mksquashfs curl; do
  command -v "$t" >/dev/null || { echo "缺少 $t（sudo apt install fakeroot squashfs-tools curl）"; exit 1; }
done
mkdir -p "$DL"
DL="$(cd "$DL" && pwd)"
WORK="$(mktemp -d -p /dev/shm codexos-layers.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
cd "$WORK"

fetch() { # 網址 檔名 sha256
  [ -f "$DL/$2" ] || { curl -fL --retry 3 -sS -o "$DL/$2.part" "$1"; mv "$DL/$2.part" "$DL/$2"; }
  echo "$3  $DL/$2" | sha256sum -c -
}

echo "== Toolchain 層 =="
fetch "$MIRROR/main/x86_64/$APK_PKG" "$APK_PKG" "$APK_SHA256"
mkdir apk toolchain
tar -xzf "$DL/$APK_PKG" -C apk 2>/dev/null
# apk 會用自帶的 Alpine 公鑰驗證每個套件的簽章
mkdir -p toolchain/etc/apk
cp -r "$HERE/board/codexos/alpine-keys" toolchain/etc/apk/keys
printf '%s\n' "$MIRROR/main" "$MIRROR/community" > toolchain/etc/apk/repositories
rm -f "$OUT/toolchain.squashfs.new" "$OUT/codex.squashfs.new"
fakeroot bash -c '
  set -e
  apk/sbin/apk.static --root toolchain --arch x86_64 --initdb --no-scripts --no-progress add '"$PACKAGES"'
  # --no-scripts 不會建立 busybox 連結，指令本來就由 BaseOS 提供；帳號等設定也以 BaseOS 為準
  cd toolchain
  rm -rf dev proc sys run tmp var/cache/apk/* lib/apk/exec usr/share/man usr/share/doc
  rm -f etc/passwd etc/group etc/shadow etc/hosts etc/hostname etc/fstab etc/inittab etc/profile bin/busybox
  mksquashfs . "$1" -comp zstd -Xcompression-level 19 -noappend -all-root -quiet -no-progress
' _ "$OUT/toolchain.squashfs.new"
mv "$OUT/toolchain.squashfs.new" "$OUT/toolchain.squashfs"

echo "== Codex 層 =="
# 使用完整套件：只有 codex 主程式時，缺少 codex-code-mode-host 會無法執行指令。
# bwrap 雖然不會用到（沙箱已停用），但登入後啟動 Codex 會檢查它是否存在。
# 語音與遠端 exec-server 用不到，不放進映像。
fetch "https://github.com/openai/codex/releases/download/rust-v$CODEX_VER/codex-package-x86_64-unknown-linux-musl.tar.gz" \
  "codex-package-$CODEX_VER.tar.gz" "$CODEX_SHA256"
mkdir -p codex/usr/bin codex/opt/codex codex/root/.codex
tar -xzf "$DL/codex-package-$CODEX_VER.tar.gz" -C codex/opt/codex \
  bin/codex bin/codex-code-mode-host codex-package.json codex-path codex-resources/bwrap
ln -s /opt/codex/bin/codex codex/usr/bin/codex
ln -s /opt/codex/codex-path/rg codex/usr/bin/rg
rm -rf toolchain
cp "$HERE/board/codexos/codex-config.toml" codex/root/.codex/config.toml
mksquashfs codex "$OUT/codex.squashfs.new" -comp zstd -Xcompression-level 19 -noappend -all-root -quiet -no-progress
mv "$OUT/codex.squashfs.new" "$OUT/codex.squashfs"

ls -l "$OUT/toolchain.squashfs" "$OUT/codex.squashfs"
