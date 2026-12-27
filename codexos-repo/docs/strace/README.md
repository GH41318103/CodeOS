# Codex 除錯任務與系統呼叫分析（2026-12-27）

在 CodexOS（裁剪後的 Linux 6.12.9，`vmlinux` 8.12 MB）內，以真實 ChatGPT 帳號登入 Codex CLI 0.180.0（模型 gpt-6-luna），讓它修正 `strace-test/project`，並用 `strace` 記錄過程。重現方式：在專案根目錄執行 `make strace`。

## 除錯結果

| 項目 | 結果 |
| --- | --- |
| 修正前 | 3 failed、3 passed |
| 修正後（換回原始測試檔重跑） | 6 passed |

專案中的 3 個 bug 事先放入，沒有告訴 Codex 位置；Codex 全部找到並修正，沒有修改測試檔。修改內容見 [fix.patch](fix.patch)。

| bug | 修正 |
| --- | --- |
| CSV 欄位含逗號時切錯 | 改用 `csv.reader` |
| 日期範圍漏掉最後一天 | `<` 改為 `<=` |
| 全部為負數時最大值算成 0（C 程式） | 從第一筆資料開始比較 |

## 系統呼叫

共 82,152 次、107 種，121 個行程與執行緒。完整清單見 [report.md](report.md)。

核心回報不支援的功能：

| 功能 | 使用者 | 影響 |
| --- | --- | --- |
| IPv6 socket | Codex | 無，改用 IPv4 連線 |
| `rseq` | `sh`、`sed` 等 BaseOS 工具 | 無，正常執行 |
| `setfsuid`、`setfsgid` | Python | 無，測試全部通過 |

結論：這次任務中，沒有任何被裁掉的核心功能影響 Codex 工作。

## 限制

- 計畫書原定以 `strace` 結果作為裁剪依據；實際順序是先裁剪核心，再以 `strace` 驗證。
- 只執行一次，且為小型專案。沒有出現的系統呼叫，不代表對應的核心功能都能安全移除。
- `strace` 會拖慢執行，報告中的時間不能當作效能數據。
