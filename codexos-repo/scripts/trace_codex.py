#!/usr/bin/env python3
"""記錄 Codex 在 CodexOS 內除錯時使用的系統呼叫，並產生分析報告。

  trace_codex.py                     啟動 VM，登入後自動執行並分析
  trace_codex.py --mock              改用假模型，不需登入（只檢查流程）
  trace_codex.py --report 結果資料夾  重新分析既有紀錄

測試專案在 strace-test/project，strace 是另外疊上的唯讀層，不會改變正式的映像檔。
所有檔案都放在專案的 strace-test/，暫存只使用記憶體（/dev/shm）。
"""
import argparse
import collections
import datetime
import os
import pathlib
import re
import secrets
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from codexosctl import IMAGES, qemu_command

TEST = IMAGES / "strace-test"
LAYER = TEST / "strace.squashfs"
APK = IMAGES / "downloads" / "apk-tools-static-2.14.15-r0.apk"
KEYS = pathlib.Path(__file__).resolve().parents[1] / "board/codexos/alpine-keys"
REPO = "https://dl-cdn.alpinelinux.org/alpine/v3.22/main"
MAX_UPLOAD = 1 << 30

CATEGORIES = {
    "檔案與目錄": "open openat openat2 creat close close_range read write pread64 pwrite64 readv writev preadv pwritev "
             "preadv2 pwritev2 lseek stat fstat lstat newfstatat statx access faccessat faccessat2 getdents64 "
             "readlink readlinkat unlink unlinkat rename renameat renameat2 link linkat symlink symlinkat "
             "mkdir mkdirat rmdir chmod fchmod fchmodat fchmodat2 chown fchown fchownat lchown utimensat truncate "
             "ftruncate fallocate fsync fdatasync flock fcntl getcwd chdir fchdir umask statfs fstatfs sendfile "
             "copy_file_range fadvise64 dup dup2 dup3 pipe pipe2 ioctl getxattr lgetxattr fgetxattr listxattr "
             "llistxattr setxattr sync syncfs splice tee mknod mknodat",
    "記憶體": "brk mmap munmap mremap mprotect madvise mlock munlock mlock2 msync membarrier mincore memfd_create "
           "get_mempolicy set_mempolicy mbind pkey_alloc pkey_mprotect pkey_free",
    "行程與執行緒": "clone clone3 fork vfork execve execveat exit exit_group wait4 waitid getpid getppid gettid getpgid "
              "getpgrp setpgid setsid getsid set_tid_address set_robust_list get_robust_list rseq prctl arch_prctl "
              "prlimit64 getrlimit setrlimit getrusage sched_yield sched_getaffinity sched_setaffinity "
              "sched_getparam sched_getscheduler sched_setscheduler getpriority setpriority pidfd_open "
              "pidfd_send_signal pidfd_getfd unshare setns capget capset seccomp ptrace",
    "同步與事件": "futex futex_waitv epoll_create epoll_create1 epoll_ctl epoll_wait epoll_pwait epoll_pwait2 poll ppoll "
             "select pselect6 eventfd eventfd2 inotify_init inotify_init1 inotify_add_watch inotify_rm_watch "
             "io_uring_setup io_uring_enter io_uring_register",
    "網路": "socket socketpair connect bind listen accept accept4 getsockname getpeername getsockopt setsockopt sendto "
          "recvfrom sendmsg recvmsg sendmmsg recvmmsg shutdown",
    "訊號": "rt_sigaction rt_sigprocmask rt_sigreturn rt_sigsuspend rt_sigtimedwait rt_sigpending sigaltstack kill tkill "
          "tgkill signalfd signalfd4 pause alarm",
    "時間": "clock_gettime clock_getres clock_nanosleep nanosleep gettimeofday time timerfd_create timerfd_settime "
          "timerfd_gettime timer_create timer_settime timer_delete setitimer getitimer times",
    "使用者與系統資訊": "getuid geteuid getgid getegid getgroups setgroups setuid setgid setresuid setresgid getresuid "
                "getresgid setfsuid setfsgid uname sysinfo getrandom getcpu",
}
CATEGORY = {name: cat for cat, names in CATEGORIES.items() for name in names.split()}
LINE = re.compile(r"^(\d+\.\d+) (\w+)\((.*)\)\s+= (-?\d+|0x[0-9a-f]+|\?)(?:\S*)?(?: (E[A-Z0-9]+))?.*?(?:<(\d+\.\d+)>)?$")
UNSUPPORTED = {"ENOSYS", "EAFNOSUPPORT", "EPROTONOSUPPORT", "EOPNOTSUPP", "ENOPROTOOPT", "ENODEV", "ENXIO"}
FORKS = {"clone", "clone3", "fork", "vfork"}


# ---------- 準備 ----------

def build_layer():
    """strace 與它需要的函式庫、測試專案，一起包成 SquashFS。"""
    sources = [p for p in (TEST / "project").rglob("*") if p.is_file()] + [TEST / "run.sh", pathlib.Path(__file__)]
    if LAYER.exists() and all(LAYER.stat().st_mtime >= p.stat().st_mtime for p in sources):
        return
    if not APK.exists():
        sys.exit("缺少 apk 工具，請先執行 make layers")
    print("產生 strace 層…")
    with tempfile.TemporaryDirectory(prefix="codexos-strace-", dir="/dev/shm") as tmp:
        tmp = pathlib.Path(tmp)
        root, layer = tmp / "root", tmp / "layer"
        (tmp / "apk").mkdir()
        subprocess.run(["tar", "-xzf", APK, "-C", tmp / "apk"], check=True, stderr=subprocess.DEVNULL)
        shutil.copytree(KEYS, root / "etc/apk/keys")
        (root / "etc/apk/repositories").write_text(REPO + "\n")
        done = subprocess.run(["fakeroot", tmp / "apk/sbin/apk.static", "--root", root, "--arch", "x86_64", "--initdb",
                               "--no-scripts", "--no-progress", "add", "strace"], capture_output=True, text=True)
        if not (root / "usr/bin/strace").exists():
            sys.exit(f"無法安裝 strace：{done.stdout}{done.stderr}")
        # 只取 strace 與它的函式庫；musl 由 Toolchain 層提供
        for path in [root / "usr/bin/strace", *root.glob("usr/lib/*.so*"), *root.glob("lib/*.so*")]:
            if "musl" in path.name:
                continue
            target = layer / path.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target, follow_symlinks=False)
        opt = layer / "opt/strace-test"
        shutil.copytree(TEST / "project", opt / "project",
                        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "stats"))
        shutil.copy(TEST / "run.sh", opt)
        for path in [layer, *layer.rglob("*")]:
            if not path.is_symlink():
                path.chmod(0o755 if path.is_dir() or path.name in ("strace", "run.sh") or ".so" in path.name else 0o644)
        subprocess.run(["mksquashfs", layer, tmp / "out", "-comp", "zstd", "-noappend", "-all-root", "-quiet",
                        "-no-progress"], check=True)
        shutil.copyfile(tmp / "out", LAYER)


def receiver(target):
    """只接受一次上傳的 HTTP 伺服器；網址含隨機字串，且只聽 127.0.0.1（VM 經由 10.0.2.2 連入）。"""
    path = "/" + secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_PUT(self):
            left = int(self.headers.get("content-length", 0))
            if self.path != path or not 0 < left <= MAX_UPLOAD or target.exists():
                self.send_error(403)
                return
            part = target.with_suffix(".part")
            with open(part, "wb") as f:
                while left and (chunk := self.rfile.read(min(left, 1 << 20))):
                    f.write(chunk)
                    left -= len(chunk)
            if left:
                part.unlink()
                return
            part.rename(target)
            self.send_response(204)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://10.0.2.2:{server.server_port}{path}"


def record(out, mock, mem):
    raw = out / "raw.tgz"
    server, url = receiver(raw)
    env = {"UPLOAD_URL": url}
    servers = [server]
    if mock:
        from test_vm import ScriptedModel
        ScriptedModel.outputs = []
        ScriptedModel.steps = [
            "python3 -m pytest -q",
            "sed -i 's/max = 0;/max = 0;/; s/if (value > max)/if (!count || value > max)/' stats.c && "
            "sed -i 's/< end\\]/<= end]/; s/^import datetime/import csv\\nimport datetime/; "
            "s/for line in \\(.*\\):$/for line in csv.reader(\\1):/; s/line.split(\",\")\\[:3\\]/line/' sales.py && git diff",
            "python3 -m pytest -q"]
        model = ThreadingHTTPServer(("127.0.0.1", 0), ScriptedModel)
        threading.Thread(target=model.serve_forever, daemon=True).start()
        servers.append(model)
        env["MOCK_URL"] = f"http://10.0.2.2:{model.server_port}/v1"
    if sys.stdin.isatty():
        size = os.get_terminal_size(sys.stdin.fileno())
        env.update(COLUMNS=str(size.columns), LINES=str(size.lines))
    with tempfile.TemporaryDirectory(prefix="codexos-", dir="/dev/shm") as tmp:
        fw = {"env": pathlib.Path(tmp, "env"), "cmd": pathlib.Path(tmp, "cmd")}
        fw["env"].write_text("\n".join(f"{k}={v}" for k, v in env.items()))
        fw["cmd"].write_text("exec sh /opt/strace-test/run.sh")
        subprocess.run(qemu_command(IMAGES, None, mem=mem, fw_cfg=fw, extra_layers=[LAYER]))
    for s in servers:
        s.shutdown()
    if not raw.exists():
        sys.exit("沒有收到紀錄（未完成登入或中途關機）")


# ---------- 分析 ----------

def read_traces(tar):
    """回傳 (依時間排序的呼叫, 行程數, 無法解析的行)。"""
    calls, bad, pids = [], collections.Counter(), 0
    for member in tar:
        m = re.fullmatch(r"(?:\./)?trace/t\.(\d+)", member.name)
        if not m or not member.isfile():
            continue
        pids += 1
        for line in tar.extractfile(member).read().decode(errors="replace").splitlines():
            hit = LINE.match(line)
            if hit:
                ts, name, args, ret, err, took = hit.groups()
                calls.append((float(ts), int(m[1]), name, args, ret, err, float(took or 0)))
            elif " --- " not in line and " +++ " not in line:
                bad[line.split(" ", 1)[-1][:80]] += 1
    calls.sort(key=lambda c: c[0])
    return calls, pids, bad


def attribute(calls):
    """每個呼叫屬於哪支程式：依 fork 關係繼承，execve 成功後更新。"""
    parent = {int(ret): pid for _, pid, name, _, ret, _, _ in calls if name in FORKS and ret.isdigit() and ret != "0"}
    program, result = {}, []
    for ts, pid, name, args, ret, err, took in calls:
        if pid not in program:
            program[pid] = program.get(parent.get(pid), "strace")
        if name in ("execve", "execveat") and ret == "0":
            path = re.search(r'"([^"]*)"', args)[1]
            if path != "/proc/self/exe":        # 重新執行自己，名稱不變
                program[pid] = path.rsplit("/", 1)[-1]
        result.append(program[pid])
    return result


def table(head, rows):
    return "\n".join(["| " + " | ".join(head) + " |", "|" + " --- |" * len(head),
                      *("| " + " | ".join(str(c).replace("|", "\\|") for c in row) + " |" for row in rows)])


def analyse(out):
    with tarfile.open(out / "raw.tgz") as tar:
        calls, pids, bad = read_traces(tar)
        text = {}
        for name in ("before", "after", "codex", "kernel", "codex-version"):
            try:
                text[name] = tar.extractfile(f"./{name}.txt").read().decode(errors="replace").strip()
            except KeyError:
                text[name] = ""
        patch = tar.extractfile("./fix.patch").read().decode(errors="replace")
    if not calls:
        sys.exit("紀錄中沒有任何系統呼叫")
    for name in ("before", "after", "codex"):
        (out / f"{name}.txt").write_text(text[name] + "\n")
    (out / "fix.patch").write_text(patch)

    programs = attribute(calls)
    count = collections.Counter(c[2] for c in calls)
    failed = collections.Counter(c[2] for c in calls if c[5])
    per_program = collections.defaultdict(collections.Counter)
    for prog, call in zip(programs, calls):
        per_program[prog][call[2]] += 1
    executed = collections.Counter(re.search(r'"([^"]*)"', c[3])[1] for c in calls
                                   if c[2] == "execve" and c[4] == "0")
    unsupported = collections.Counter()
    for prog, (_, _, name, args, _, err, _) in zip(programs, calls):
        if err in UNSUPPORTED:
            # ioctl、socket、prctl 等要看參數才知道是哪個功能；指標位址沒有意義，去掉
            detail = re.sub(r"0x[0-9a-f]+", "…", args)[:90] if name in (
                "ioctl", "socket", "prctl", "setsockopt", "getsockopt", "open", "openat") else ""
            unsupported[(name, err, detail, prog)] += 1
    libs, files, special = collections.defaultdict(set), collections.Counter(), collections.Counter()
    for prog, (_, _, name, args, _, err, _) in zip(programs, calls):
        if name not in ("open", "openat", "openat2") or err:
            continue
        path = re.search(r'"([^"]*)"', args)
        if not path:
            continue
        path = path[1]
        if re.search(r"\.so(\.|$)", path):
            libs[os.path.normpath(path)].add(prog)
        elif re.match(r"/(proc|sys|dev)/", path):
            special[re.sub(r"/\d+(?=/|$)", "/N", path)] += 1
        files["/".join(path.split("/")[:3]) if path.startswith("/") else "（相對路徑）"] += 1
    sockets = collections.Counter(", ".join(re.sub(r"\|SOCK_(CLOEXEC|NONBLOCK)", "", c[3]).split(", ")[:2])
                                  for c in calls if c[2] == "socket" and not c[5])
    remote = collections.Counter(
        f"{m[2] or m[3]} 連接埠 {m[1]}" for c in calls if c[2] == "connect"
        if (m := re.search(r"sin6?_port=htons\((\d+)\).*?(?:inet_addr\(\"([^\"]+)|inet_pton\(AF_INET6, \"([^\"]+))", c[3])))

    last = lambda s: s.splitlines()[-1] if s else "（無）"
    groups = collections.defaultdict(list)
    for name, n in count.most_common():
        groups[CATEGORY.get(name, "其他")].append((name, n))
    parts = [
        "# Codex 系統呼叫分析（strace）",
        f"產生時間：{datetime.datetime.now():%Y-%m-%d %H:%M}，核心 {text['kernel']}，{text['codex-version']}",
        "## 摘要",
        table(["項目", "結果"], [
            ("修正前測試", last(text["before"])), ("修正後測試（使用原始測試檔）", last(text["after"])),
            ("記錄時間", f"{calls[-1][0] - calls[0][0]:.1f} 秒（strace 會拖慢執行，不能當作效能數據）"),
            ("行程與執行緒", pids), ("系統呼叫次數", f"{len(calls):,}"), ("用到的系統呼叫種類", len(count)),
            ("無法解析的紀錄", f"{sum(bad.values())} 行")]),
        "## 用到的系統呼叫",
        "括號內為呼叫次數。",
        table(["類別", "種類", "系統呼叫"], [
            (cat, len(groups[cat]), "、".join(f"`{n}`（{c:,}）" for n, c in groups[cat]))
            for cat in [*CATEGORIES, "其他"] if groups[cat]]),
        "## 次數最多的系統呼叫",
        table(["系統呼叫", "次數", "失敗次數"], [(f"`{n}`", f"{c:,}", f"{failed[n]:,}") for n, c in count.most_common(15)]),
        "## 各程式",
        table(["程式", "次數", "種類"], [(f"`{p}`", f"{sum(c.values()):,}", len(c)) for p, c in
                                 sorted(per_program.items(), key=lambda i: -sum(i[1].values()))]),
        "## 核心回報不支援的功能",
        "裁剪核心時要特別檢查這張表。測試仍通過，表示程式有替代做法或不需要它。" if unsupported else "沒有。",
    ]
    if unsupported:
        parts.append(table(["系統呼叫", "錯誤", "參數", "程式", "次數"], [
            (f"`{n}`", e, f"`{d}`" if d else "", f"`{p}`", c) for (n, e, d, p), c in unsupported.most_common(40)]))
    parts += [
        "## 執行的程式", table(["路徑", "次數"], [(f"`{p}`", n) for p, n in executed.most_common()]),
        "## 載入的動態函式庫",
        table(["函式庫", "使用的程式"], [(f"`{p}`", "、".join(sorted(v))) for p, v in sorted(libs.items())]) if libs else "沒有。",
        "## 虛擬檔案系統（/proc、/sys、/dev）", table(["路徑", "開啟次數"], [(f"`{p}`", n) for p, n in special.most_common(40)]),
        "## 開啟檔案的位置", table(["目錄", "開啟次數"], [(f"`{p}`", n) for p, n in files.most_common(20)]),
        "## 網路", table(["socket", "次數"], [(f"`{p}`", n) for p, n in sockets.most_common()]),
    ]
    if remote:
        parts.append(table(["連線目標", "次數"], remote.most_common(20)))
    (out / "report.md").write_text("\n\n".join(parts) + "\n")
    print(f"\n修正前：{last(text['before'])}\n修正後：{last(text['after'])}")
    print(f"{len(calls):,} 次系統呼叫，{len(count)} 種；報告：{out / 'report.md'}")
    if bad:
        print("無法解析：", bad.most_common(5))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mock", action="store_true", help="用假模型檢查流程，不需登入")
    parser.add_argument("--mem", type=int, default=2048)
    parser.add_argument("--report", type=pathlib.Path)
    args = parser.parse_args()
    if args.report:
        return analyse(args.report)
    build_layer()
    out = TEST / "results" / (f"{datetime.datetime.now():%Y%m%d-%H%M%S}" + ("-mock" if args.mock else ""))
    out.mkdir(parents=True)
    try:
        record(out, args.mock, args.mem)
    except SystemExit:
        out.rmdir()
        raise
    analyse(out)


if __name__ == "__main__":
    main()
