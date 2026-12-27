# CodexOS 快速啟動與使用指南

**CodexOS** 是一套專為自主程式碼代理人（Coding Agent）設計的極簡化 Linux 核心與快照型執行環境。透過深度裁剪 Linux 6.12 核心與自研輕量化 `PID 1` 初始化程式（`codex-init`），在 QEMU MicroVM（KVM）架構下實現百毫秒級冷啟動與極低記憶體開銷。

## 專案進度（2026-12-27）

| 目標 | 要求 | 實測 | 狀態 |
| :--- | ---: | ---: | :---: |
| 冷啟動（到提示字元） | < 500 ms | 139 ms | ✅ |
| 閒置記憶體（未執行 Codex） | < 64 MB | 33.2 MB | ✅ |
| 核心 `vmlinux` | < 10 MB | 8.12 MB | ✅ |
| 基礎系統 BaseOS | < 30 MB | 2.8 MB | ✅ |
| 狀態回滾 | < 50 ms | 2.2 ms（Codex 使用後 24.5 ms） | ✅ |

**已完成：** 核心裁剪與 `initcall_debug` 分析、自研 PID 1、`eth0` 網路、OverlayFS 分層、Checkpoint／Rollback、Codex CLI 實際執行、CodexOS／Ubuntu VM／Docker 三組對照測試、主機端停止指令、Makefile、以真實帳號在裁剪後的核心上驗證 Codex、`strace` 系統呼叫分析。

**尚未完成：**
- [ ] 專案工作區（把主機的原始碼掛進 VM）
- [ ] Firecracker（目前使用 QEMU microvm）

---

## 常用指令（Makefile）

在 WSL2 的專案目錄執行（尚未安裝 `make` 時先執行 `sudo apt install make`），直接輸入 `make` 會列出全部指令：

| 指令 | 用途 |
| :--- | :--- |
| `make run` | 啟動並進入 shell（`make run MEM=2048` 可調整記憶體） |
| `make codex` | 啟動並進入 Codex CLI |
| `make checkpoint NAME=名稱` | 儲存目前環境 |
| `make rollback NAME=名稱` | 還原；省略 `NAME` 則回到剛開機的狀態 |
| `make list` | 列出 checkpoint |
| `make stop` | 關閉執行中的 VM |
| `make layers` | 產生 `toolchain.squashfs` 與 `codex.squashfs` |
| `make build` | 重新建置並更新 `vmlinux`、`rootfs.squashfs` |
| `make test` | 執行自動測試 |
| `make benchmark` | 執行對照測試 |
| `make strace` | 登入 Codex，記錄它除錯時的系統呼叫並產生報告 |

`checkpoint`、`rollback`、`list`、`stop` 要在**另一個** WSL 終端機執行。細節見以下各節。

---

## 一、 核心檔案說明（位於 `D:\CodeOS`）

| 檔案 / 目錄 | 用途說明 | 規格與特性 |
| :--- | :--- | :--- |
| **`vmlinux`** | 深度裁剪之 Linux 6.12.9 核心本體 | 支援 PVH 直啟協定、VirtIO、SquashFS（Zstd）、OverlayFS 與 `/proc`（約 8.1 MB） |
| **`rootfs.squashfs`** | 唯讀基礎根檔案系統（`BaseOS.sqfs`） | 內含靜態連結 `/sbin/codex-init`（PID 1）與 BusyBox 基礎工具（僅 2.7 MB） |
| **`toolchain.squashfs`** | 開發工具層（Toolchain） | Python 3.12／pytest、GCC／make、Git（約 76 MB，可省略） |
| **`codex.squashfs`** | Codex CLI 層 | OpenAI 官方 Rust 版 Codex CLI 0.180.0（約 131 MB，可省略） |
| **`Makefile`** | 常用指令入口 | 啟動、快照、關機、建置與測試，直接輸入 `make` 會列出說明 |
| **`codexos-repo/`** | 系統原始碼與建置設定檔 | `codex-init.c`（PID 1）、`board/codexos/`（核心設定與補丁）、`scripts/`（建置、控制、測試）、`docs/`（測試數據） |

### 取得專案

需要 Ubuntu 24.04 或 WSL2，並支援 KVM（可用 `ls -l /dev/kvm` 確認）。

本文以 `/mnt/d/CodeOS` 為專案目錄，若放在其他位置，請將指令中的路徑換成自己的：

```bash
sudo apt install git make python3 qemu-system-x86 fakeroot squashfs-tools curl
git clone https://github.com/GH41318103/CodeOS.git /mnt/d/CodeOS
```

`vmlinux` 與 `rootfs.squashfs` 已包含在儲存庫中。`toolchain.squashfs` 與 `codex.squashfs` 因為體積較大而沒有收錄，請執行以下指令產生（會下載約 200 MB 到 `downloads/`，解壓只使用記憶體）：

```bash
cd /mnt/d/CodeOS
make layers
```

完成後的資料夾：

```text
CodeOS/
├── Makefile
├── vmlinux
├── rootfs.squashfs
├── toolchain.squashfs   ← 由 make layers 產生
├── codex.squashfs       ← 由 make layers 產生
├── downloads/           ← 下載檔，可刪除
└── codexos-repo/
```

### 重新取得 `vmlinux` 與 `rootfs.squashfs`（選用）

**方式一：下載現成的映像檔**

若本專案的 GitHub **Releases** 頁面有提供，下載後放到上述位置即可。v0.2.0 的 `rootfs.squashfs` 不支援 `make stop`，請使用儲存庫中的版本。

**方式二：自行建置**

首次建置會下載並編譯完整工具鏈，請預留至少 15 GB 磁碟空間。

1. 安裝所需套件：
   ```bash
   sudo apt update
   sudo apt install build-essential gcc-14 g++-14 git wget cpio unzip rsync bc file \
     squashfs-tools qemu-system-x86
   ```
2. 建置並複製映像檔：
   ```bash
   cd /mnt/d/CodeOS
   make build
   ```

---

## 二、 如何啟動並進入 CodexOS

### 1. 開啟 WSL2 (Ubuntu) 終端機
在 Windows 上開啟 **Ubuntu-24.04 (WSL2)** 終端機（或在 VS Code 中按 `Ctrl + ~` 開啟內建 WSL 終端機），切換至專案目錄：

```bash
cd /mnt/d/CodeOS
```

### 2. 啟動 QEMU MicroVM（一鍵進入系統）

以下兩種擇一執行。

進入 shell：
```bash
make run
```

直接進入 Codex CLI（正常結束 Codex 會關機；異常結束則改進 shell）：
```bash
make codex
```

* 加上 `MEM=2048` 可調整記憶體（預設 1024 MB），例如 `make codex MEM=2048`。
* 要在開機後執行指定指令、結束後自動關機，請用 `python3 codexos-repo/scripts/codexosctl.py start --cmd "指令"`。
* 只有 `vmlinux` 與 `rootfs.squashfs` 時也能開機，只是沒有開發工具與 Codex。

### 3. 確認成功進入系統
啟動後約 **0.2 秒** 內，終端機將印出啟動橫幅並出現 `~ #` 提示字元：

```text
==============================================
[CodexOS] PID 1 (codex-init) Booted Successfully!
==============================================

[CodexOS] eth0 10.0.2.15/24 gateway 10.0.2.2
[CodexOS] 2 read-only layer(s) on top of BaseOS
~ #
```

### 4. 登入 Codex

以 `make codex` 啟動後選擇登入方式：

* **ChatGPT 帳號：** 選 **2. Sign in with Device Code**，用瀏覽器開啟畫面上的網址並輸入代碼。若被拒絕，請先到 ChatGPT「設定 → 安全性與登入」最下方，開啟裝置代碼登入。選項 1 需要瀏覽器連回 VM，目前沒有設定連接埠轉送，請勿使用。
* **API 金鑰：** 選 **3**，依用量計費。也可以在 Host 設定環境變數 `OPENAI_API_KEY`，它會傳入 VM 而不寫進映像檔；進入 shell 後執行：
  ```sh
  printenv OPENAI_API_KEY | codex login --with-api-key
  ```

登入資料只存在 VM 的記憶體，關機後需要重新登入。建議登入後立刻建立 checkpoint（見下一節），回滾時才能保留登入狀態。

Codex 在 VM 內執行指令前不會逐一詢問（YOLO mode）。VM 沒有掛載 Host 的檔案，但可以連外網並存有登入資料，請勿用它處理來路不明的專案。

### 5. Checkpoint 與 Rollback

VM 執行時，在**另一個** WSL 終端機先切換資料夾，再依需要**逐行**執行：

```bash
cd /mnt/d/CodeOS
```

儲存目前環境（名稱自訂）：
```bash
make checkpoint NAME=before-fix
```

列出 checkpoint（`*` 為目前所在）：
```bash
make list
```

還原到該 checkpoint：
```bash
make rollback NAME=before-fix
```

還原到剛開機的乾淨狀態（Codex 的登入也會消失）：
```bash
make rollback
```

回滾不必重開機，但會**結束 VM 內所有執行中的程式**，再重新開啟 shell（或 Codex）。所有內容（含 checkpoint）都放在記憶體，關機後就會消失，請先把成果推送到 Git 等外部位置。

---

## 三、 系統內部常用驗證指令（於 `~ #` 提示字元下執行）

進入 CodexOS 的 `~ #` 互動式環境後，可執行以下指令驗證系統狀態：

* **驗證自研 PID 1（`codex-init`）運作狀態：**
  ```sh
  ps
  ```
  *(預期輸出：`1 root /sbin/codex-init`，確認已完全取代傳統 `systemd`)*

* **檢查閒置記憶體佔用（目標 `< 64 MB`）：**
  ```sh
  free -m
  ```

* **檢查網路與開發工具：**
  ```sh
  ip addr show eth0
  python3 --version; gcc --version; git --version; codex --version
  ```

* **查看掛載之檔案系統與目錄結構：**
  ```sh
  ls -la /
  mount
  ```

---

## 四、 如何安全離開（關機）CodexOS

* **正常關機（推薦）：**
  在虛擬機內的 `~ #` 提示字元下直接輸入：
  ```sh
  exit
  ```
  `codex-init` 偵測到主行程結束後，會自動同步快取並呼叫系統關機（`reboot(RB_POWER_OFF)`），安全返回宿主機終端機。

* **使用 `make codex` 啟動時：**
  在 Codex 輸入 `/quit`，Codex 正常結束後會自動關機。

* **從主機端關機：**
  在另一個 WSL 終端機執行：
  ```bash
  cd /mnt/d/CodeOS
  make stop
  ```
  VM 內的程式會收到 `SIGTERM`，最多有 1 秒可以收尾，之後強制結束並關機。VM 內未傳出的檔案與 checkpoint 會消失。

* **強制中斷（備用）：**
  若系統無回應，可依序按下鍵盤 **`Ctrl + A`**，放開後再按 **`X`** 鍵即可強制關閉 QEMU 視窗。

---

## 五、 修改 `codex-init.c` 後如何重新打包更新

先關閉執行中的 VM，再執行：

```bash
cd /mnt/d/CodeOS
make build
```

它會重新編譯 `codex-init.c`、打包並更新 `rootfs.squashfs`。已經建置過時約 20 秒；第一次執行會下載並編譯完整工具鏈，需要的套件見第一節「自行建置」。

## 六、 修改 `configs` 後如何重新建置與更新映像檔

當你修改了 `codexos-repo/configs/codexos_defconfig`（套件或 RootFS 設定）或 `codexos-repo/board/codexos/linux.defconfig`（Linux 核心設定）後，請先在虛擬機輸入 `exit` 關機，再於 WSL2 終端機重新建置。

### 一鍵建置（推薦）
`make build` 會呼叫 `build.sh` 載入設定，重新編譯 `codex-init.c`、核心與根檔案系統，完成後再把映像檔複製回來：

```bash
cd /mnt/d/CodeOS
make build
```

若只想重建其中一部分，改用以下手動步驟：

### 1. 載入最新外部設定（必執行）
讓 Buildroot 讀取 `/mnt/d/CodeOS/codexos-repo` 內更新後的 `configs`：

```bash
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
cd $HOME/codexos-build/buildroot-2025.02
make BR2_EXTERNAL=/mnt/d/CodeOS/codexos-repo codexos_defconfig
```

### 2. 依修改範圍重新編譯並同步回 `D:\CodeOS`

* **情況 A：若修改了核心設定（`board/codexos/linux.defconfig`）**
  清除舊核心快取、重新編譯並移除符號表（完成後約 8.1 MB）：
  ```bash
  rm -f output/build/linux-6.12.9/.stamp_configured output/build/linux-6.12.9/.stamp_built output/build/linux-6.12.9/.stamp_images_installed
  make linux-rebuild -j$(nproc)
  cp -v output/images/vmlinux /mnt/d/CodeOS/vmlinux
  output/host/bin/x86_64-buildroot-linux-gnu-strip -s /mnt/d/CodeOS/vmlinux
  ```

* **情況 B：若修改了系統套件或 RootFS 設定（`configs/codexos_defconfig`）**
  重新打包 `rootfs.squashfs` 並同步至 `D:\CodeOS`（若同時有修改 `codex-init.c`，請先執行第五節的指令）：
  ```bash
  make HOSTCC=gcc-14 HOSTCXX=g++-14 -j$(nproc)
  cp -v output/images/rootfs.squashfs /mnt/d/CodeOS/rootfs.squashfs
  ```

---

## 七、 自動測試與對照測試

先切換資料夾：
```bash
cd /mnt/d/CodeOS
```

實際開機驗證所有功能（14 項，約 35 秒，需要網路）：
```bash
make test
```

CodexOS／Ubuntu VM／Docker 對照，結果會寫入 `codexos-repo/docs/benchmark.json`：
```bash
make benchmark
```

只測其中一組：
```bash
python3 codexos-repo/scripts/benchmark.py --only docker --output codexos-repo/docs/benchmark.json
```

Ubuntu 對照組需要 `sudo apt install cloud-image-utils`，第一次會下載約 580 MB 映像到 `downloads/`；Docker 對照組需要目前使用者有權限執行 `docker`。

實測中位數（CodexOS 與 Docker 為 2026-12-27，Ubuntu 為 2026-12-23；WSL2 + KVM，每組皆限制 2 vCPU、1024 MB；VM 映像放在記憶體，Docker 使用預設儲存位置；原始數據見 `codexos-repo/docs/benchmark.json`）：

| 環境 | 冷啟動 | 閒置記憶體 | 還原成乾淨狀態 | 核心檔案 | 系統映像 |
| :--- | ---: | ---: | ---: | ---: | ---: |
| CodexOS | 139 ms | 33.2 MB | 2.2 ms | 7.7 MB（未壓縮） | 2.7 MB + 工具與 Codex 206.8 MB |
| Ubuntu 24.04 VM | 9161 ms | 299.4 MB | 8809 ms | 14.4 MB（壓縮） | 1638 MB（磁碟使用量） |
| Docker（ubuntu:24.04） | 245 ms | 1.4 MB | 495 ms | 共用 Host 核心 | 74.6 MB（展開後，不含開發工具） |

* 此表的 MB 以 1024×1024 位元組計，核心的 7.7 MB 即前文的 8.12 MB（以 1,000,000 位元組計）。
* 冷啟動量到出現 shell 提示字元（Ubuntu 為 `login:`，Docker 為容器內第一個輸出），不含 Codex 本身的啟動時間。
* Ubuntu 的還原方式是丟棄差異磁碟後重新開機。CodexOS 測 5 次開機、15 次回滾；Ubuntu 各測 3 次；Docker 各測 10 次。
* Docker 的還原方式是刪除容器後重新建立。
* Docker 的閒置記憶體只有容器內的行程，不含共用的 Host 核心與 Docker 背景服務；CodexOS 與 Ubuntu VM 則包含各自的核心，所以不能直接比較。容器與 Host 共用核心，隔離程度也低於 VM。

### Codex 系統呼叫分析（strace）

```bash
make strace
```

依畫面指示登入後，Codex 會自動修正 `strace-test/project`（內含 3 個 bug 的 Python 與 C 專案），過程由 `strace` 記錄，完成後自動關機。報告與原始紀錄放在 `strace-test/results/日期-時間/`，先看其中的 `report.md`。

2026-12-27 以真實帳號執行的結果：Codex 修好全部 3 個 bug（3 failed → 6 passed）；共 82,152 次、107 種系統呼叫，被裁掉的核心功能都沒有影響任務。詳見 `codexos-repo/docs/strace/README.md`。

* 登入過程不會被記錄，紀錄中也不含讀寫的資料內容，只有系統呼叫、檔案路徑與連線位址。
* `strace` 是額外疊上的唯讀層，只在此時掛載，不影響正式映像的大小與效能。
* `make strace MOCK=1` 改用假模型檢查流程，不需登入。

### 核心裁剪與開機剖析

以 `initcall_debug` 找出瓶頸後再次裁剪，`vmlinux` 由 15.86 MB 降到 8.12 MB（目標小於 10 MB），核心啟動到執行 `codex-init` 由 96.7 ms 降到 73.3 ms。詳細紀錄見 `codexos-repo/docs/boot-profile/README.md`。

### Codex 實際除錯測試

2026-12-23，在 CodexOS 內以 ChatGPT 帳號登入 Codex CLI 0.180.0（畫面顯示模型為 GPT-6 Luna），要求它在 `/root/demo` 建立含 2 個 bug 的 Python 專案並自行修正（核心裁剪前進行）：

| 項目 | 結果 |
| :--- | :--- |
| 修正前 | 3 failed、3 passed（折扣計算錯誤 2 個案例、滿 50 元免運的邊界條件 1 個案例） |
| 修正後 | 6 passed |
| Codex 工作時間 | 22 秒 |

以上數字取自 Codex 的回報。bug 由 Codex 自己放入，所以這項測試證明的是「建立、執行測試、修改、再測試」的流程能在 CodexOS 內完成，不代表它對未知 bug 的除錯能力。

登入 Codex 並實際使用後，建立 checkpoint 花 123.0 ms，回滾花 24.5 ms（目標 50 ms；各 1 次）。比上表的 2 ms 久，因為上表是在只有 shell 的情況下測量。

回滾實測（使用者以真實 ChatGPT 帳號手動操作）：登入後建立 checkpoint，讓 Codex 建立檔案，再執行 `rollback logged-in`，環境成功還原。
