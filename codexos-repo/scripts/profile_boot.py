#!/usr/bin/env python3
"""用 initcall_debug 量測核心每個初始化函式的耗時。

  profile_boot.py --label 名稱 [--vmlinux 檔案] [--system-map 檔案] [--runs 5] [--output 資料夾]

訊息只寫進核心記錄緩衝區（quiet），開機後才用 dmesg 讀出，避免序列埠輸出拖慢數字。
核心沒有內建符號表 (KALLSYMS)，函式名稱由 System.map 或 vmlinux 的 symtab 還原。
"""
import argparse
import bisect
import json
import pathlib
import re
import statistics
import subprocess
import tempfile

from codexosctl import IMAGES
from vm import VM

LINE = re.compile(r"\[\s*([\d.]+)\] initcall (\S+) returned (-?\d+) after (\d+) usecs")


def load_symbols(vmlinux, system_map):
    text = (pathlib.Path(system_map).read_text() if system_map else
            subprocess.run(["nm", vmlinux], check=True, capture_output=True, text=True).stdout)
    pairs = sorted((int(a, 16), n) for a, t, n in (l.split() for l in text.splitlines() if len(l.split()) == 3)
                   if t in "tT")
    if not pairs:
        raise SystemExit("找不到符號，請用 --system-map 指定同一次建置的 System.map")
    return [p[0] for p in pairs], [p[1] for p in pairs]


def resolve(token, symbols):
    m = re.match(r"(?:0x)?([0-9a-f]{16})", token)
    if not m:
        return token.split("+")[0]
    i = bisect.bisect_right(symbols[0], int(m.group(1), 16)) - 1
    return symbols[1][i] if i >= 0 else token


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", required=True)
    p.add_argument("--vmlinux", type=pathlib.Path, default=IMAGES / "vmlinux")
    p.add_argument("--system-map", type=pathlib.Path)
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--output", type=pathlib.Path, default=IMAGES / "codexos-repo/docs/boot-profile")
    args = p.parse_args()
    symbols = load_symbols(args.vmlinux, args.system_map)
    calls, to_init, boot, raw = {}, [], [], ""
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        work = pathlib.Path(tmp)
        (work / "vmlinux").symlink_to(args.vmlinux.resolve())
        for name in ("rootfs.squashfs", "toolchain.squashfs", "codex.squashfs"):
            (work / name).symlink_to(IMAGES / name)
        for _ in range(args.runs):
            with VM(images=work) as vm:                     # 不加剖析參數的實際開機時間
                boot.append(vm.wait_prompt())
        for _ in range(args.runs):
            with VM(images=work, append="initcall_debug printk.time=1 log_buf_len=4M") as vm:
                vm.wait_prompt()
                raw = vm.run("dmesg -s 4194304")[1]
            for _, token, _, usec in LINE.findall(raw):
                calls.setdefault(resolve(token, symbols), []).append(int(usec))
            m = re.search(r"\[\s*([\d.]+)\] Run /sbin/codex-init", raw)
            if m:
                to_init.append(float(m.group(1)) * 1000)
    if not calls:
        raise SystemExit("dmesg 中沒有 initcall 紀錄：\n" + raw[-800:])
    ranked = sorted(((statistics.median(v), n) for n, v in calls.items()), reverse=True)
    result = {"label": args.label, "runs": args.runs, "vmlinux_bytes": args.vmlinux.stat().st_size,
              "boot_to_prompt_ms": round(statistics.median(boot), 1),
              "kernel_to_init_ms": round(statistics.median(to_init), 1) if to_init else None,
              "initcall_count": len(ranked), "initcall_total_us": sum(u for u, _ in ranked),
              "initcalls_us": {n: u for u, n in ranked}}
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / f"{args.label}.json").write_text(json.dumps(result, indent=1) + "\n")
    # 保留最後一次的原始記錄，並附上還原後的函式名稱
    (args.output / f"{args.label}.dmesg.txt").write_text(
        re.sub(r"(initcall|calling)\s+(\S+)", lambda m: f"{m[1]} {resolve(m[2], symbols)}", raw))
    for key in ("vmlinux_bytes", "boot_to_prompt_ms", "kernel_to_init_ms", "initcall_count", "initcall_total_us"):
        print(f"{key}: {result[key]}")
    for usec, name in ranked[:25]:
        print(f"{usec:8.0f} us  {name}")


if __name__ == "__main__":
    main()
