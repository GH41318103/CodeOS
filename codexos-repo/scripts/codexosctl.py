#!/usr/bin/env python3
"""CodexOS Host 端控制器（在 Linux / WSL2 執行）。

  codexosctl.py start [--codex] [--mem 1024] [--cmd 指令]   啟動 MicroVM
  codexosctl.py checkpoint 名稱                              儲存目前環境
  codexosctl.py rollback [名稱]                              還原（省略名稱 = 剛開機的乾淨狀態）
  codexosctl.py list                                         列出 checkpoint（* 為目前所在）
  codexosctl.py stop                                         關機（VM 內未傳出的檔案會消失）

若環境變數有 OPENAI_API_KEY，start 會經由 fw_cfg 傳入 VM，不會寫入映像檔。
"""
import argparse
import os
import pathlib
import socket
import sys
import tempfile
import threading
import time

IMAGES = pathlib.Path(__file__).resolve().parents[2]
RUNTIME = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/codexos-{os.getuid()}"
DEFAULT_SOCKET = os.path.join(RUNTIME, "codexos.sock")


def qemu_command(images, sock, mem=1024, session="shell", layers=True, network=True,
                 fw_cfg=None, cpus=2, append="", extra_layers=()):
    """組出 QEMU 指令；fw_cfg 為 {名稱: 檔案路徑}，extra_layers 為要疊在最上層的 SquashFS 路徑。"""
    images = pathlib.Path(images)
    cmd = ["qemu-system-x86_64", "-M", "microvm,pit=off,pic=off,rtc=off",
           "-cpu", "host", "-enable-kvm", "-m", f"{mem}M", "-smp", str(cpus),
           "-nodefaults", "-no-user-config", "-display", "none",
           "-serial", "mon:stdio", "-kernel", str(images / "vmlinux"),
           "-append", "console=ttyS0 root=/dev/vda ro init=/sbin/codex-init quiet "
                      f"codexos.session={session} {append}".rstrip()]
    disks = ["rootfs.squashfs"]
    if layers:
        disks += [n for n in ("toolchain.squashfs", "codex.squashfs") if (images / n).exists()]
    disks += extra_layers
    for i, name in enumerate(disks):
        cmd += ["-drive", f"id=d{i},file={images / name},format=raw,readonly=on,if=none",
                "-device", f"virtio-blk-device,drive=d{i}"]
    if network:
        cmd += ["-netdev", "user,id=n0", "-device", "virtio-net-device,netdev=n0"]
    if sock:
        cmd += ["-chardev", f"socket,id=ctl,path={sock},server=on,wait=off",
                "-device", "virtio-serial-device",
                "-device", "virtserialport,chardev=ctl,name=codexos.control"]
    for name, path in (fw_cfg or {}).items():
        cmd += ["-fw_cfg", f"name=opt/codexos/{name},file={path}"]
    return cmd


def request(sock, line, timeout=30):
    """送出一行指令，回傳 (回應, 往返毫秒)。"""
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(timeout)
        s.connect(sock)
        start = time.perf_counter()
        s.sendall(line.encode() + b"\n")
        data = b""
        while not data.endswith(b"\n"):
            chunk = s.recv(4096)
            if not chunk:
                raise ConnectionError("VM 已關閉")
            data += chunk
        return data.decode().strip(), (time.perf_counter() - start) * 1000


def stop(sock, timeout=15):
    """要求 VM 正常關機，等到 QEMU 結束才回傳；回傳 (回應, 毫秒)。"""
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(timeout)
        s.connect(sock)
        begin = time.perf_counter()
        s.sendall(b"stop\n")
        data = b""
        try:
            while chunk := s.recv(4096):        # QEMU 結束時連線會關閉
                data += chunk
                if data.startswith(b"error") and data.endswith(b"\n"):
                    break
        except ConnectionResetError:
            pass
        return data.decode().strip(), (time.perf_counter() - begin) * 1000


def start(args):
    missing = [n for n in ("vmlinux", "rootfs.squashfs") if not (args.images / n).exists()]
    if missing:
        sys.exit(f"{args.images} 缺少 {', '.join(missing)}")
    if args.codex and not (args.images / "codex.squashfs").exists():
        sys.exit("缺少 codex.squashfs，請先執行 scripts/build_layers.sh")
    os.makedirs(os.path.dirname(args.socket), mode=0o700, exist_ok=True)
    if os.path.exists(args.socket):
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.connect(args.socket)
            sys.exit(f"已有 CodexOS 正在使用 {args.socket}，可用 --socket 指定其他路徑")
        except ConnectionRefusedError:
            os.unlink(args.socket)

    env = {k: os.environ[k] for k in ("OPENAI_API_KEY",) if os.environ.get(k)}
    if sys.stdin.isatty():
        size = os.get_terminal_size(sys.stdin.fileno())
        env.update(COLUMNS=str(size.columns), LINES=str(size.lines))
    # 暫存目錄只有自己能讀，QEMU 載入完就刪除
    tmp = tempfile.TemporaryDirectory(prefix="codexos-")
    fw = {}
    for name, text in (("env", "\n".join(f"{k}={v}" for k, v in env.items())), ("cmd", args.cmd)):
        if text:
            path = pathlib.Path(tmp.name, name)
            path.write_text(text)
            fw[name] = path
    cmd = qemu_command(args.images, args.socket, args.mem, "codex" if args.codex else "shell",
                       fw_cfg=fw)
    pid = os.spawnvp(os.P_NOWAIT, cmd[0], cmd)

    def cleanup():
        for _ in range(100):
            if os.path.exists(args.socket):
                break
            time.sleep(0.05)
        time.sleep(1)
        tmp.cleanup()
    threading.Thread(target=cleanup, daemon=True).start()
    while True:
        try:
            _, status = os.waitpid(pid, 0)
            break
        except KeyboardInterrupt:
            pass
    tmp.cleanup()
    if os.path.exists(args.socket):
        os.unlink(args.socket)
    sys.exit(os.waitstatus_to_exitcode(status))


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--socket", default=DEFAULT_SOCKET)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("start")
    p.add_argument("--images", type=pathlib.Path, default=IMAGES)
    p.add_argument("--mem", type=int, default=1024, help="記憶體 MB")
    p.add_argument("--codex", action="store_true", help="開機後直接進入 Codex CLI")
    p.add_argument("--cmd", help="開機後執行的 shell 指令，結束後關機")
    sub.add_parser("checkpoint").add_argument("name")
    sub.add_parser("rollback").add_argument("name", nargs="?", default="clean")
    sub.add_parser("list")
    sub.add_parser("stop")
    args = parser.parse_args()
    if args.action == "start":
        start(args)
    line = args.action
    if hasattr(args, "name"):
        if any(c.isspace() for c in args.name):
            sys.exit("名稱不可包含空白")
        line += " " + args.name
    try:
        text, ms = stop(args.socket) if args.action == "stop" else request(args.socket, line)
    except (FileNotFoundError, ConnectionRefusedError):
        sys.exit(f"找不到執行中的 CodexOS（{args.socket}）")
    except TimeoutError:
        sys.exit("VM 沒有回應；可在 VM 的終端機依序按 Ctrl+A、X 強制關閉")
    print(f"{text}（Host 端往返 {ms:.1f} ms）")
    sys.exit(0 if text.startswith("ok") else 1)


if __name__ == "__main__":
    main()
