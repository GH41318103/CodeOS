# 核心裁剪與 initcall_debug 分析紀錄

日期：2026-12-23。環境：WSL2 + KVM、Intel i7-12700H、QEMU 8.2.2 `-M microvm`、2 vCPU、1024 MB。數字皆為 5 次開機的中位數，映像檔由 D 槽讀取。

## 結果

| 項目 | 裁剪前 | 裁剪後 | 變化 |
| :--- | ---: | ---: | ---: |
| `vmlinux` 檔案 | 15.86 MB | 8.12 MB | -49% |
| initcall 數量 | 292 | 238 | -18% |
| initcall 總耗時 | 54.6 ms | 25.7 ms | -53% |
| 核心啟動 → 執行 codex-init | 96.7 ms | 73.3 ms | -24% |
| QEMU 啟動 → 提示字元 | 253.1 ms | 196.5 ms | -22% |

`vmlinux` 達成小於 10 MB 的目標。

## 最耗時的初始化函式（毫秒）

| 函式 | 裁剪前 | 裁剪後 |
| :--- | ---: | ---: |
| `pty_init` | 20.64 | 0.08 |
| `virtio_console_init` | 11.82 | 12.87 |
| `virtio_blk_init` | 6.08 | 3.80 |
| `acpi_init` | 4.00 | 0.00 |
| `cpu_stop_init` | 4.00 | 4.00 |
| `chr_dev_init` | 3.18 | 0.34 |
| `virtio_mmio_init` | 0.92 | 1.01 |
| `virtio_net_driver_init` | 0.81 | 0.89 |
| `ged_driver_init` | 0.43 | 0.55 |
| `inet_init` | 0.41 | 0.39 |

## 發現與處理

1. **`pty_init` 是最大瓶頸**：它在建立 256 組舊式 BSD pty。現代程式只使用 `/dev/pts`，關閉 `CONFIG_LEGACY_PTYS` 後幾乎不花時間。
2. **`virtio_console_init` 仍需約 13 ms**，是目前最大的一項。它負責 Host 的 checkpoint / rollback 控制通道，因此保留。
3. **檔案體積主要浪費在對齊空隙與符號表**：裁剪前實際內容約 8.4 MiB，另有約 5 MB 是 2 MB 對齊的空隙、約 1.5 MB 是符號表。`patches/linux/0001-x86-pack-vmlinux-segments.patch` 將檔案內的對齊改為 4 KB（載入位址不變），`post-image.sh` 移除符號表。體積縮小**大多來自這兩項**，移除功能則主要減少初始化時間。
4. **移除的功能**：鍵盤、滑鼠、HID、VGA 終端、CPU 調頻、溫控、電源、Intel MEI、分割表、I/O 排程器、swap、無線網路，以及非 Intel／AMD 的 CPU 支援。完整清單在 `board/codexos/codexos-slim.fragment`。
5. **PCI 無法移除**：Linux 6.12 的 ACPICA 在 `CONFIG_PCI=n` 時初始化失敗，會找不到磁碟而 kernel panic，所以保留 PCI 核心，只關閉其中用不到的部分。開機時的 `PCI: Fatal: No config space access function found` 是 microvm 沒有 PCI 匯流排的提示，不影響運作。

## 檔案

* `before.json`、`after.json`：每個 initcall 的中位數耗時。
* `before.dmesg.txt`、`after.dmesg.txt`：其中一次開機的完整核心記錄，位址已還原成函式名稱。

核心記錄先存在記憶體，開機後才讀出，所以耗時不含序列埠輸出。initcall 的時間會重疊或受排程影響，加總不等於開機時間。

開機早期的計時只有 4 ms 精度（HZ=250），所以 `acpi_init`、`cpu_stop_init` 顯示的 4.00 或 0.00 只是一個刻度，不能解讀成真正的改善或退步。

## 重新量測

```bash
cd codexos-repo/scripts
python3 profile_boot.py --label after \
  --system-map ~/codexos-build/buildroot-2025.02/output/images/System.map
```

`System.map` 必須與 `vmlinux` 來自同一次建置。
