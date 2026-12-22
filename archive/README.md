# archive：歷史檔案

這裡是從 `CodsOS_ALL` 合併進來的舊產物和設定，只供查閱。**開機、修改和編譯都不會用到這個資料夾。**

| 資料夾 | 內容 |
|---|---|
| `full-kernel-build/` | 早期 Buildroot 2025.02 建置的產物，以及瘦身前的核心設定。`SHA256SUMS.old` 與這些產物不符。`vmlinux` 是 12/22 14:34 的瘦身版，未移除除錯符號 |
| `previous-images/` | 12/22 換上新版前使用的 `vmlinux`（沒有 `DEVTMPFS`）與 `rootfs.squashfs` |
| `buildroot-git-attempt/` | 用 Git 版 Buildroot 做的嘗試，核心 6.12.119，版本見 `COMMIT.txt` |
| `early-attempts/` | 更早的建置設定，以及 `CodeOS_Build` 的失敗紀錄 |
| `settings/` | 12/22 的完整 Buildroot 與核心設定、舊的瘦身設定、根檔案系統展開後的內容 |
| `downloads/` | Buildroot 2025.02 原始碼壓縮檔，官網無法下載時可用 |

目前使用的版本：

- 可開機的映像檔：上一層的 `vmlinux`、`rootfs.squashfs`
- 原始碼與建置設定：上一層的 `codexos-repo/`
