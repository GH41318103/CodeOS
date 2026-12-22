# CodexOS 快速啟動與使用指南

**CodexOS** 是一套專為自主程式碼代理人（Coding Agent）設計的極簡化 Linux 核心與快照型執行環境。透過深度裁剪 Linux 6.12 核心與自研輕量化 `PID 1` 初始化程式（`codex-init`），在 QEMU MicroVM（KVM）架構下實現百毫秒級冷啟動與極低記憶體開銷。

---

## 一、 核心檔案說明（位於 `D:\codeOS`）

| 檔案 / 目錄 | 用途說明 | 規格與特性 |
| :--- | :--- | :--- |
| **`vmlinux`** | 深度裁剪之 Linux 6.12.9 核心本體 | 支援 PVH 直啟協定、VirtIO、SquashFS（Zstd）、OverlayFS 與 `/proc`（約 15.8 MB） |
| **`rootfs.squashfs`** | 唯讀基礎根檔案系統（`BaseOS.sqfs`） | 內含靜態連結 `/sbin/codex-init`（PID 1）與 BusyBox 基礎工具（僅 2.7 MB） |
| **`codexos-repo/`** | 系統原始碼與建置設定檔 | 包含 `codex-init.c`（PID 1 原始碼）與 `linux.defconfig` 核心設定 |

### 取得映像檔

`vmlinux` 與 `rootfs.squashfs` 是建置產物，不包含在 Git 儲存庫中。請用以下任一方式取得，並放在 `codexos-repo/` 的上一層資料夾。

本文以 `/mnt/d/codeOS` 為專案目錄，若放在其他位置，請將指令中的路徑換成自己的：

```text
codeOS/
├── vmlinux
├── rootfs.squashfs
└── codexos-repo/      ← 本儲存庫
```

**方式一：下載現成的映像檔**

若本專案的 GitHub **Releases** 頁面有提供，下載 `vmlinux` 與 `rootfs.squashfs`，放到上述位置即可。

**方式二：自行建置**

需要 Ubuntu 24.04（或 WSL2）與網路連線。首次建置會下載並編譯完整工具鏈，請預留至少 15 GB 磁碟空間。

1. 安裝所需套件：
   ```bash
   sudo apt update
   sudo apt install build-essential gcc-14 g++-14 git wget cpio unzip rsync bc file \
     squashfs-tools qemu-system-x86
   ```
2. 將本儲存庫下載到專案目錄，資料夾命名為 `codexos-repo`。
3. 建置並複製映像檔：
   ```bash
   cd /mnt/d/codeOS
   bash codexos-repo/scripts/build.sh && \
   cp -v $HOME/codexos-build/buildroot-2025.02/output/images/{vmlinux,rootfs.squashfs} .
   ```

---

## 二、 如何啟動並進入 CodexOS

### 1. 開啟 WSL2 (Ubuntu) 終端機
在 Windows 上開啟 **Ubuntu-24.04 (WSL2)** 終端機（或在 VS Code 中按 `Ctrl + ~` 開啟內建 WSL 終端機），切換至專案目錄：

```bash
cd /mnt/d/codeOS
```

### 2. 啟動 QEMU MicroVM（一鍵進入系統）
執行以下指令，透過 KVM 硬體加速載入 `vmlinux` 並以唯讀模式掛載 `rootfs.squashfs`：

```bash
pkill -9 -f qemu-system 2>/dev/null; sleep 0.3
/usr/bin/qemu-system-x86_64 \
  -M microvm,pit=off,pic=off,rtc=off \
  -cpu host -enable-kvm -m 128M \
  -kernel vmlinux \
  -drive id=baseos,file=rootfs.squashfs,format=raw,readonly=on,if=none \
  -device virtio-blk-device,drive=baseos \
  -append "console=ttyS0 root=/dev/vda ro init=/sbin/codex-init quiet" \
  -nographic
```

### 3. 確認成功進入系統
啟動後約 **0.2 秒** 內，終端機將印出啟動橫幅並出現 `/ #` 提示字元：

```text
==============================================
[CodexOS] PID 1 (codex-init) Booted Successfully!
==============================================

/ #
```

---

## 三、 系統內部常用驗證指令（於 `/ #` 提示字元下執行）

進入 CodexOS 的 `/ #` 互動式環境後，可執行以下指令驗證系統狀態：

* **驗證自研 PID 1（`codex-init`）運作狀態：**
  ```sh
  ps
  ```
  *(預期輸出：`1 root /sbin/codex-init`，確認已完全取代傳統 `systemd`)*

* **檢查閒置記憶體佔用（目標 `< 64 MB`）：**
  ```sh
  free -m
  ```

* **查看掛載之檔案系統與目錄結構：**
  ```sh
  ls -la /
  mount
  ```

---

## 四、 如何安全離開（關機）CodexOS

* **正常關機（推薦）：**
  在虛擬機內的 `/ #` 提示字元下直接輸入：
  ```sh
  exit
  ```
  `codex-init` 偵測到主行程結束後，會自動同步快取並呼叫系統關機（`reboot(RB_POWER_OFF)`），安全返回宿主機終端機。

* **強制中斷（備用）：**
  若系統無回應，可依序按下鍵盤 **`Ctrl + A`**，放開後再按 **`X`** 鍵即可強制關閉 QEMU 視窗。

---

## 五、 修改 `codex-init.c` 後如何重新打包更新

若修改了 `codexos-repo/codex-init.c`，在宿主機 `/mnt/d/codeOS` 執行以下指令即可靜態編譯並更新映像檔（請先在虛擬機輸入 `exit` 關機）。
編譯結果會直接寫入 `rootfs-overlay`，之後重新建置時才不會被舊版蓋掉：

```bash
$HOME/codexos-build/buildroot-2025.02/output/host/bin/x86_64-buildroot-linux-gnu-gcc \
  -static -Os codexos-repo/codex-init.c -o codexos-repo/board/codexos/rootfs-overlay/sbin/codex-init && \
rm -rf /tmp/rootfs-work && \
unsquashfs -no-xattrs -d /tmp/rootfs-work rootfs.squashfs && \
cp codexos-repo/board/codexos/rootfs-overlay/sbin/codex-init /tmp/rootfs-work/sbin/codex-init && \
chmod 755 /tmp/rootfs-work/sbin/codex-init && \
mksquashfs /tmp/rootfs-work rootfs.squashfs -comp zstd -noappend -all-root -quiet
```

## 六、 修改 `configs` 後如何重新建置與更新映像檔

當你修改了 `codexos-repo/configs/codexos_defconfig`（套件或 RootFS 設定）或 `codexos-repo/board/codexos/linux.defconfig`（Linux 核心設定）後，請先在虛擬機輸入 `exit` 關機，再於 WSL2 終端機重新建置。

### 一鍵建置（推薦）
`build.sh` 會載入設定，並重新編譯 `codex-init.c`、核心與根檔案系統，完成後再把映像檔複製回來：

```bash
bash /mnt/d/codeOS/codexos-repo/scripts/build.sh && \
cp -v $HOME/codexos-build/buildroot-2025.02/output/images/{vmlinux,rootfs.squashfs} /mnt/d/codeOS/
```

若只想重建其中一部分，改用以下手動步驟：

### 1. 載入最新外部設定（必執行）
讓 Buildroot 讀取 `/mnt/d/codeOS/codexos-repo` 內更新後的 `configs`：

```bash
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
cd $HOME/codexos-build/buildroot-2025.02
make BR2_EXTERNAL=/mnt/d/codeOS/codexos-repo codexos_defconfig
```

### 2. 依修改範圍重新編譯並同步回 `D:\codeOS`

* **情況 A：若修改了核心設定（`board/codexos/linux.defconfig`）**
  清除舊核心快取、重新編譯並移除除錯符號（完成後約 15.8 MB）：
  ```bash
  rm -f output/build/linux-6.12.9/.stamp_configured output/build/linux-6.12.9/.stamp_built output/build/linux-6.12.9/.stamp_images_installed
  make linux-rebuild -j$(nproc)
  cp -v output/images/vmlinux /mnt/d/codeOS/vmlinux
  output/host/bin/x86_64-buildroot-linux-gnu-strip --strip-debug /mnt/d/codeOS/vmlinux
  ```

* **情況 B：若修改了系統套件或 RootFS 設定（`configs/codexos_defconfig`）**
  重新打包 `rootfs.squashfs` 並同步至 `D:\codeOS`（若同時有修改 `codex-init.c`，請先執行第五節的指令）：
  ```bash
  make HOSTCC=gcc-14 HOSTCXX=g++-14 -j$(nproc)
  cp -v output/images/rootfs.squashfs /mnt/d/codeOS/rootfs.squashfs
  ```
