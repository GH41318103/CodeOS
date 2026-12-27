#!/bin/sh
# 在 CodexOS 內執行：登入 Codex → 用 strace 記錄它修好 project 的過程 → 把結果傳回主機
# 由 codexos-repo/scripts/trace_codex.py 啟動，不需要自己執行
SRC=/opt/strace-test
OUT=/root/out
PROMPT="This project's tests fail. Find the bugs in the source code, fix them without changing the tests, and run 'python3 -m pytest -q' to confirm that everything passes."

mkdir -p $OUT/trace
cp -r $SRC/project /root/project
cd /root/project || exit 1
git init -q . && git add . && git -c user.name=codexos -c user.email=codexos@localhost commit -qm start
export PYTHONDONTWRITEBYTECODE=1
python3 -m pytest -q -p no:cacheprovider >$OUT/before.txt 2>&1
echo "[strace-test] 修正前：$(tail -1 $OUT/before.txt)"
rm -f stats

if [ -n "$MOCK_URL" ]; then
    export OPENAI_API_KEY=
    set -- -c model_provider=mock -c "model_providers.mock={name=\"mock\",base_url=\"$MOCK_URL\",wire_api=\"responses\"}"
else
    until codex login status >/dev/null 2>&1; do
        echo "[strace-test] 請登入 Codex（登入過程不會被記錄）"
        codex login --device-auth && continue
        printf '[strace-test] 登入失敗，按 Enter 重試，輸入 q 離開：'
        read -r answer
        [ "$answer" = q ] && exit 1
    done
    set --
fi

echo "[strace-test] 開始記錄，請等待 Codex 完成，不需要輸入任何內容"
# -s 0：不記錄 read/write 等資料內容，避免憑證進入紀錄檔；檔案路徑仍會完整保留
strace -ff -ttt -T -s 0 -o $OUT/trace/t codex exec "$@" "$PROMPT" </dev/null 2>&1 | tee $OUT/codex.txt

git diff -- . >$OUT/fix.patch
cp $SRC/project/test_sales.py .            # 用原始測試驗證，避免測試被改過
python3 -m pytest -q -p no:cacheprovider >$OUT/after.txt 2>&1
echo "[strace-test] 修正後：$(tail -1 $OUT/after.txt)"
uname -r >$OUT/kernel.txt
codex --version >$OUT/codex-version.txt 2>/dev/null

echo "[strace-test] 傳回主機…"
python3 - "$OUT" "$UPLOAD_URL" <<'PY' && exit 0
import sys, tarfile, urllib.request
with tarfile.open("/root/out.tgz", "w:gz", compresslevel=6) as tar:
    tar.add(sys.argv[1], ".")
with open("/root/out.tgz", "rb") as f:
    data = f.read()
urllib.request.urlopen(urllib.request.Request(sys.argv[2], data=data, method="PUT"), timeout=60)
PY
echo "[strace-test] 傳回失敗，紀錄仍在 $OUT；輸入 exit 關機"
exec sh
