# CodexOS 常用指令，在 Linux / WSL2 執行；直接輸入 make 會列出說明
SCRIPTS := codexos-repo/scripts
CTL     := python3 $(SCRIPTS)/codexosctl.py
# 用 = 而不是 ?=，避免誤用同名環境變數（WSL 會把 NAME 設成電腦名稱）
BUILD   = $(HOME)/codexos-build
MEM     = 1024
NAME    =
MOCK    =

.DEFAULT_GOAL := help
.PHONY: help build layers run codex checkpoint rollback list stop test benchmark strace

help: ## 列出所有指令
	@awk -F ':.*## ' '/^[a-z]+:.*## /{printf "  make %-11s %s\n", $$1, $$2}' $(firstword $(MAKEFILE_LIST))

# 不把這裡的 make 參數傳給 Buildroot；先移除舊檔再複製，避免改到執行中 VM 正在使用的映像
build: ## 建置核心與 BaseOS，並更新 vmlinux、rootfs.squashfs（BUILD=建置資料夾）
	env -u MAKEFLAGS -u MFLAGS -u MAKELEVEL -u MAKEOVERRIDES bash $(SCRIPTS)/build.sh "$(BUILD)"
	cp -v --remove-destination "$(BUILD)"/buildroot-*/output/images/vmlinux "$(BUILD)"/buildroot-*/output/images/rootfs.squashfs .

layers: ## 下載並產生 toolchain.squashfs、codex.squashfs
	bash $(SCRIPTS)/build_layers.sh

run: ## 啟動並進入 shell（MEM=記憶體 MB）
	@$(CTL) start --mem $(MEM)

codex: ## 啟動並進入 Codex CLI（MEM=記憶體 MB）
	@$(CTL) start --codex --mem $(MEM)

checkpoint: ## 儲存目前環境（NAME=名稱）
	@test -n "$(NAME)" || { echo "用法：make checkpoint NAME=名稱"; exit 1; }
	@$(CTL) checkpoint "$(NAME)"

rollback: ## 還原（NAME=名稱，省略則回到剛開機的狀態）
	@$(CTL) rollback $(if $(NAME),"$(NAME)")

list: ## 列出 checkpoint
	@$(CTL) list

stop: ## 關閉執行中的 VM（VM 內未傳出的檔案會消失）
	@$(CTL) stop

test: ## 實際開機測試所有功能
	python3 $(SCRIPTS)/test_vm.py

benchmark: ## 執行對照測試並更新 docs/benchmark.json
	python3 $(SCRIPTS)/benchmark.py --output codexos-repo/docs/benchmark.json

strace: ## 登入 Codex 並記錄它除錯時的系統呼叫（結果放在 strace-test/results）
	@python3 $(SCRIPTS)/trace_codex.py $(if $(MOCK),--mock)
