#!/usr/bin/env python3
"""CodexOS、標準 Ubuntu VM、標準 Docker 容器的對照測試。

  benchmark.py [--only codexos ubuntu docker] [--runs 5] [--output 結果.json]

三組依序測試以免互相影響，VM 都使用 2 vCPU、1024 MB，映像先複製到記憶體以排除磁碟速度差異。
  冷啟動：從下達啟動指令，到出現可輸入指令的提示（Ubuntu 為 login:，Docker 為容器內第一個指令的輸出）
  還原  ：把被改過的環境恢復成乾淨狀態且可再次使用
          （CodexOS 用 rollback；Ubuntu 丟棄差異磁碟後重開；Docker 刪除後重建容器）
"""
import argparse
import json
import os
import pathlib
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

from codexosctl import IMAGES
from vm import VM

DOWNLOADS = pathlib.Path(os.environ.get("CODEXOS_DOWNLOADS", IMAGES / "downloads"))
CODEXOS_FILES = ["vmlinux", "rootfs.squashfs", "toolchain.squashfs", "codex.squashfs"]
UBUNTU_URL = "https://cloud-images.ubuntu.com/releases/noble/release/ubuntu-24.04-server-cloudimg-amd64.img"
DOCKER_IMAGE = "ubuntu:24.04"
MB = 1024 * 1024


def summary(values):
    return {"median": round(statistics.median(values), 1), "min": round(min(values), 1),
            "max": round(max(values), 1), "runs": len(values)}


def size_mb(*paths):
    return round(sum(pathlib.Path(p).stat().st_size for p in paths) / MB, 1)


def used_mb(meminfo):
    v = {k: int(n) for k, n in re.findall(r"(\w+):\s+(\d+) kB", meminfo)}
    return round((v["MemTotal"] - v["MemAvailable"]) / 1024, 1)


def bench_codexos(runs, work):
    for name in CODEXOS_FILES:
        shutil.copy(IMAGES / name, work)
    boot, memory, inside, host = [], [], [], []
    for _ in range(runs):
        with VM(images=work) as vm:
            boot.append(vm.wait_prompt())
            time.sleep(1)
            memory.append(used_mb(vm.run("cat /proc/meminfo")[1]))
            for _ in range(3):
                vm.run("dd if=/dev/zero of=/junk bs=1M count=50; rm -rf /usr/lib/python3*")
                text, ms = vm.control("rollback")
                assert text.startswith("ok"), text
                vm.expect(rb"Rolled back to")
                vm.wait_prompt()
                inside.append(float(re.search(r"([\d.]+) ms", text).group(1)))
                host.append(ms)
    layers = [IMAGES / n for n in ("toolchain.squashfs", "codex.squashfs")]
    return {"cold_start_ms": summary(boot), "idle_memory_mb": summary(memory),
            "restore_ms": summary(host), "restore_inside_vm_ms": summary(inside),
            "kernel_mb": size_mb(IMAGES / "vmlinux"),
            "base_image_mb": size_mb(IMAGES / "rootfs.squashfs"),
            "extra_layers_mb": {p.name: size_mb(p) for p in layers}}


class UbuntuVM(VM):
    def __init__(self, disk, seed=None):
        self.tmp = tempfile.TemporaryDirectory(prefix="codexos-")
        self.log, self.pos, self.serial = b"", 0, 0
        cmd = ["qemu-system-x86_64", "-enable-kvm", "-cpu", "host", "-smp", "2", "-m", "1024M",
               "-nographic", "-drive", f"file={disk},if=virtio",
               "-netdev", "user,id=n0", "-device", "virtio-net-pci,netdev=n0"]
        if seed:
            cmd += ["-drive", f"file={seed},if=virtio,format=raw"]
        self.started = time.perf_counter()
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT)

    def wait_login(self):
        self.expect(rb"login: ", 180)
        return (time.perf_counter() - self.started) * 1000

    def login(self):
        self.send("ubuntu")
        self.expect(rb"Password: ")
        self.send("bench")
        self.expect(rb"\$ ")


def overlay(base, path):
    path.unlink(missing_ok=True)
    subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-b", str(base), "-F", "qcow2",
                    str(path), "8G"], check=True)
    return path


def prepare_ubuntu(work):
    """第一次開機要跑 cloud-init，先做完再測，才不會讓 Ubuntu 吃虧。結果存回 downloads/ 供下次使用。"""
    ready = DOWNLOADS / "ubuntu-ready.qcow2"
    if not ready.exists():
        DOWNLOADS.mkdir(parents=True, exist_ok=True)
        base = DOWNLOADS / "ubuntu.img"
        if not base.exists():
            subprocess.run(["curl", "-fL", "-o", f"{base}.part", UBUNTU_URL], check=True)
            os.rename(f"{base}.part", base)
        (work / "user-data").write_text("#cloud-config\npassword: bench\nchpasswd: {expire: false}\n"
                                        "power_state: {mode: poweroff}\n")
        subprocess.run(["cloud-localds", work / "seed.img", work / "user-data"], check=True)
        disk = overlay(base, work / "setup.qcow2")
        with UbuntuVM(disk, work / "seed.img") as vm:
            vm.expect(rb"reboot: Power down", 300)
            vm.proc.wait(30)
        subprocess.run(["qemu-img", "convert", "-c", "-O", "qcow2", disk, f"{ready}.part"], check=True)
        os.rename(f"{ready}.part", ready)
        disk.unlink()
    return pathlib.Path(shutil.copy(ready, work))


def bench_ubuntu(runs, work):
    ready = prepare_ubuntu(work)
    disk = work / "run.qcow2"
    boot, memory, restore, used, kernel = [], [], [], 0, 0
    for _ in range(runs):
        with UbuntuVM(overlay(ready, disk)) as vm:
            boot.append(vm.wait_login())
            vm.login()
            time.sleep(5)
            memory.append(used_mb(vm.run("cat /proc/meminfo")[1]))
            used = int(vm.run("df --output=used -m / | tail -1")[1])
            kernel = int(vm.run("stat -Lc %s /boot/vmlinuz")[1])
            start = time.perf_counter()
        with UbuntuVM(overlay(ready, disk)) as vm:
            vm.wait_login()
            restore.append((time.perf_counter() - start) * 1000)
    return {"cold_start_ms": summary(boot), "idle_memory_mb": summary(memory),
            "restore_ms": summary(restore), "kernel_mb": round(kernel / MB, 1),
            "base_image_mb": used}


def docker(*args):
    return subprocess.run(["docker", *args], check=True, capture_output=True, text=True).stdout.strip()


def bench_docker(runs, _work):
    name = "codexos-bench"
    if subprocess.run(["docker", "image", "inspect", DOCKER_IMAGE], capture_output=True).returncode:
        docker("pull", DOCKER_IMAGE)
    boot, memory, restore, clients = [], [], [], []

    def launch():
        """啟動容器，容器內第一個輸出出現時就回傳，不含結束與刪除的時間。"""
        proc = subprocess.Popen(
            ["docker", "run", "--name", name, "--memory", "1024m", "--cpus", "2",
             DOCKER_IMAGE, "sh", "-c", "echo ready; exec sleep infinity"], stdout=subprocess.PIPE)
        clients.append(proc)
        if proc.stdout.readline() != b"ready\n":
            raise OSError("容器無法啟動")

    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    for _ in range(runs):
        try:
            start = time.perf_counter()
            launch()
            boot.append((time.perf_counter() - start) * 1000)
            time.sleep(1)
            usage = docker("stats", "--no-stream", "--format", "{{.MemUsage}}", name).split("/")[0].strip()
            value, unit = re.match(r"([\d.]+)(\w+)", usage).groups()
            memory.append(float(value) * {"B": 1 / MB, "KiB": 1 / 1024, "MiB": 1, "GiB": 1024}[unit])
            docker("exec", name, "rm", "-rf", "/usr/lib/apt")
            start = time.perf_counter()
            docker("rm", "-f", name)
            launch()
            restore.append((time.perf_counter() - start) * 1000)
        finally:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
            for proc in clients:
                proc.communicate()
            clients.clear()
    # docker image inspect 的 Size 可能是壓縮後的大小，所以直接量展開後的根目錄
    size = docker("run", "--rm", DOCKER_IMAGE, "du", "-sxb", "/").split()[0]
    return {"cold_start_ms": summary(boot), "idle_memory_mb": summary(memory),
            "restore_ms": summary(restore), "kernel_mb": None,
            "base_image_mb": round(int(size) / MB, 1)}


def main():
    groups = {"codexos": bench_codexos, "ubuntu": bench_ubuntu, "docker": bench_docker}
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", nargs="+", choices=groups, default=list(groups))
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--output", type=pathlib.Path)
    args = parser.parse_args()
    results, failed = {}, False
    for name in args.only:
        try:
            with tempfile.TemporaryDirectory(prefix="codexos-bench-", dir="/dev/shm") as work:
                results[name] = groups[name](args.runs, pathlib.Path(work))
        except (subprocess.CalledProcessError, OSError, TimeoutError) as error:
            failed = True
            detail = getattr(error, "stderr", None) or str(error)
            print(f"{name} 測試失敗：{detail.strip()}", file=sys.stderr)
    print("| 環境 | 冷啟動 ms | 閒置記憶體 MB | 還原 ms | 核心 MB | 系統映像 MB |\n|---|---|---|---|---|---|")
    for name, r in results.items():
        print(f"| {name} | {r['cold_start_ms']['median']} | {r['idle_memory_mb']['median']} | "
              f"{r['restore_ms']['median']} | {r['kernel_mb'] or '共用 Host'} | {r['base_image_mb']} |")
    if args.output:
        # 保留檔案中其他環境先前的結果，方便分次測試
        old = json.loads(args.output.read_text()) if args.output.exists() else {}
        args.output.write_text(json.dumps(old | results, indent=2, ensure_ascii=False) + "\n")
    sys.exit(failed)


if __name__ == "__main__":
    main()
