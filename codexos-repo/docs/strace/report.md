# Codex 系統呼叫分析（strace）

產生時間：2026-12-27 20:23，核心 6.12.9，codex-cli 0.180.0

## 摘要

| 項目 | 結果 |
| --- | --- |
| 修正前測試 | 3 failed, 3 passed in 0.36s |
| 修正後測試（使用原始測試檔） | 6 passed in 0.04s |
| 記錄時間 | 31.8 秒（strace 會拖慢執行，不能當作效能數據） |
| 行程與執行緒 | 121 |
| 系統呼叫次數 | 82,152 |
| 用到的系統呼叫種類 | 107 |
| 無法解析的紀錄 | 0 行 |

## 用到的系統呼叫

括號內為呼叫次數。

| 類別 | 種類 | 系統呼叫 |
| --- | --- | --- |
| 檔案與目錄 | 43 | `read`（6,400）、`stat`（3,967）、`fcntl`（3,815）、`lseek`（3,621）、`write`（3,134）、`close`（2,953）、`open`（2,546）、`fstat`（2,544）、`pwrite64`（2,272）、`lstat`（2,098）、`readv`（1,125）、`ioctl`（1,023）、`pread64`（964）、`readlink`（844）、`dup2`（510）、`getdents64`（468）、`newfstatat`（455）、`mkdir`（306）、`openat`（285）、`access`（228）、`writev`（149）、`pipe2`（120）、`ftruncate`（97）、`utimensat`（92）、`fchmod`（91）、`getcwd`（75）、`fsync`（73）、`unlink`（51）、`fchown`（35）、`chdir`（25）、`unlinkat`（13）、`flock`（9）、`symlink`（9）、`umask`（9）、`close_range`（8）、`faccessat2`（8）、`rename`（7）、`renameat`（5）、`chmod`（4）、`sendfile`（2）、`statfs`（1）、`renameat2`（1）、`rmdir`（1） |
| 記憶體 | 5 | `mmap`（8,444）、`munmap`（6,775）、`mprotect`（762）、`madvise`（367）、`brk`（252） |
| 行程與執行緒 | 23 | `getpid`（364）、`sched_yield`（359）、`execve`（176）、`clone`（114）、`wait4`（107）、`gettid`（90）、`arch_prctl`（73）、`set_tid_address`（73）、`exit_group`（70）、`set_robust_list`（61）、`prlimit64`（52）、`prctl`（47）、`exit`（44）、`rseq`（33）、`getppid`（26）、`sched_getaffinity`（19）、`setsid`（10）、`setpgid`（8）、`pidfd_open`（8）、`vfork`（6）、`getrusage`（4）、`sched_getparam`（1）、`sched_getscheduler`（1） |
| 同步與事件 | 9 | `futex`（16,229）、`epoll_pwait`（2,514）、`epoll_ctl`（158）、`poll`（64）、`inotify_add_watch`（31）、`inotify_rm_watch`（31）、`epoll_create1`（6）、`eventfd2`（4）、`inotify_init1`（2） |
| 網路 | 11 | `recvfrom`（1,202）、`sendto`（164）、`socket`（134）、`setsockopt`（126）、`connect`（68）、`getsockname`（65）、`recvmsg`（61）、`bind`（22）、`getsockopt`（22）、`getpeername`（21）、`socketpair`（10） |
| 訊號 | 5 | `rt_sigaction`（1,195）、`rt_sigprocmask`（542）、`sigaltstack`（172）、`rt_sigreturn`（44）、`kill`（9） |
| 時間 | 2 | `clock_nanosleep`（3）、`nanosleep`（2） |
| 使用者與系統資訊 | 9 | `getrandom`（160）、`geteuid`（93）、`getuid`（87）、`getgid`（40）、`getegid`（40）、`uname`（28）、`sysinfo`（6）、`setfsuid`（4）、`setfsgid`（4） |

## 次數最多的系統呼叫

| 系統呼叫 | 次數 | 失敗次數 |
| --- | --- | --- |
| `futex` | 16,229 | 1,776 |
| `mmap` | 8,444 | 0 |
| `munmap` | 6,775 | 0 |
| `read` | 6,400 | 50 |
| `stat` | 3,967 | 826 |
| `fcntl` | 3,815 | 0 |
| `lseek` | 3,621 | 16 |
| `write` | 3,134 | 0 |
| `close` | 2,953 | 0 |
| `open` | 2,546 | 463 |
| `fstat` | 2,544 | 0 |
| `epoll_pwait` | 2,514 | 0 |
| `pwrite64` | 2,272 | 0 |
| `lstat` | 2,098 | 254 |
| `recvfrom` | 1,202 | 69 |

## 各程式

| 程式 | 次數 | 種類 |
| --- | --- | --- |
| `codex` | 45,755 | 90 |
| `python3` | 21,487 | 51 |
| `ld` | 3,893 | 26 |
| `sh` | 2,675 | 36 |
| `codex-code-mode-host` | 2,583 | 36 |
| `cc1` | 2,003 | 24 |
| `git` | 1,269 | 29 |
| `gcc` | 429 | 24 |
| `make` | 348 | 25 |
| `rg` | 335 | 32 |
| `as` | 308 | 22 |
| `collect2` | 270 | 21 |
| `sed` | 251 | 20 |
| `wc` | 96 | 20 |
| `awk` | 94 | 19 |
| `tr` | 94 | 20 |
| `id` | 69 | 26 |
| `stats` | 52 | 10 |
| `head` | 49 | 20 |
| `env` | 46 | 20 |
| `cat` | 46 | 20 |

## 核心回報不支援的功能

裁剪核心時要特別檢查這張表。測試仍通過，表示程式有替代做法或不需要它。

| 系統呼叫 | 錯誤 | 參數 | 程式 | 次數 |
| --- | --- | --- | --- | --- |
| `socket` | EAFNOSUPPORT | `AF_INET6, SOCK_DGRAM\|SOCK_CLOEXEC, IPPROTO_UDP` | `codex` | 44 |
| `rseq` | ENOSYS |  | `sh` | 18 |
| `rseq` | ENOSYS |  | `sed` | 5 |
| `setfsuid` | ENOSYS |  | `python3` | 4 |
| `setfsgid` | ENOSYS |  | `python3` | 4 |
| `rseq` | ENOSYS |  | `awk` | 2 |
| `rseq` | ENOSYS |  | `tr` | 2 |
| `rseq` | ENOSYS |  | `wc` | 2 |
| `rseq` | ENOSYS |  | `id` | 1 |
| `rseq` | ENOSYS |  | `env` | 1 |
| `rseq` | ENOSYS |  | `head` | 1 |
| `rseq` | ENOSYS |  | `cat` | 1 |

## 執行的程式

| 路徑 | 次數 |
| --- | --- |
| `/bin/sh` | 18 |
| `/usr/bin/git` | 8 |
| `/proc/self/exe` | 8 |
| `/bin/sed` | 5 |
| `/root/project/stats` | 4 |
| `/usr/bin/awk` | 2 |
| `/usr/bin/wc` | 2 |
| `/usr/bin/tr` | 2 |
| `/opt/codex/codex-path/rg` | 2 |
| `/usr/bin/python3` | 2 |
| `/usr/bin/make` | 2 |
| `/usr/bin/gcc` | 2 |
| `/usr/libexec/gcc/x86_64-alpine-linux-musl/14.2.0/cc1` | 2 |
| `/usr/lib/gcc/x86_64-alpine-linux-musl/14.2.0/../../../../x86_64-alpine-linux-musl/bin/as` | 2 |
| `/usr/libexec/gcc/x86_64-alpine-linux-musl/14.2.0/collect2` | 2 |
| `/usr/lib/gcc/x86_64-alpine-linux-musl/14.2.0/../../../../x86_64-alpine-linux-musl/bin/ld` | 2 |
| `/usr/bin/codex` | 1 |
| `/usr/bin/id` | 1 |
| `/usr/bin/env` | 1 |
| `/opt/codex/bin/codex-code-mode-host` | 1 |
| `/usr/bin/head` | 1 |
| `/bin/cat` | 1 |

## 載入的動態函式庫

| 函式庫 | 使用的程式 |
| --- | --- |
| `/lib64/libc.so.6` | awk、cat、env、head、id、sed、sh、tr、wc |
| `/lib64/libresolv.so.2` | awk、cat、env、head、id、sed、sh、tr、wc |
| `/usr/lib/libbfd-2.44.so` | as、ld |
| `/usr/lib/libbz2.so.1` | python3 |
| `/usr/lib/libc.so` | ld |
| `/usr/lib/libctf.so.0` | ld |
| `/usr/lib/libexpat.so.1` | python3 |
| `/usr/lib/libgcc_s.so` | ld |
| `/usr/lib/libgcc_s.so.1` | ld |
| `/usr/lib/libgmp.so.10` | cc1 |
| `/usr/lib/libisl.so.23` | cc1 |
| `/usr/lib/libjansson.so.4` | ld |
| `/usr/lib/liblzma.so.5` | python3 |
| `/usr/lib/libmpc.so.3` | cc1 |
| `/usr/lib/libmpdec.so.4` | python3 |
| `/usr/lib/libmpfr.so.6` | cc1 |
| `/usr/lib/libncursesw.so.6` | python3 |
| `/usr/lib/libpcre2-8.so.0` | git |
| `/usr/lib/libpython3.12.so.1.0` | python3 |
| `/usr/lib/libreadline.so.8` | python3 |
| `/usr/lib/libsframe.so.1` | as、ld |
| `/usr/lib/libz.so.1` | as、cc1、git、ld、python3 |
| `/usr/lib/libzstd.so.1` | as、ld |
| `/usr/lib/python3.12/lib-dynload/_bisect.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/_bz2.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/_csv.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/_datetime.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/_decimal.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/_elementtree.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/_heapq.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/_json.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/_lzma.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/_opcode.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/_posixsubprocess.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/_random.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/_sha2.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/_socket.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/_struct.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/array.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/binascii.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/fcntl.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/math.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/pyexpat.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/readline.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/select.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/termios.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/unicodedata.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/lib/python3.12/lib-dynload/zlib.cpython-312-x86_64-linux-musl.so` | python3 |
| `/usr/libexec/gcc/x86_64-alpine-linux-musl/14.2.0/liblto_plugin.so` | ld |

## 虛擬檔案系統（/proc、/sys、/dev）

| 路徑 | 開啟次數 |
| --- | --- |
| `/dev/null` | 131 |
| `/dev/urandom` | 44 |
| `/proc/sys/vm/overcommit_memory` | 11 |
| `/proc/self/fd` | 6 |
| `/proc/version` | 3 |

## 開啟檔案的位置

| 目錄 | 開啟次數 |
| --- | --- |
| `/usr/lib` | 1086 |
| `/root/.codex` | 619 |
| `/dev/null` | 131 |
| `（相對路徑）` | 94 |
| `/dev/urandom` | 44 |
| `/root/project` | 44 |
| `/lib64/libresolv.so.2` | 33 |
| `/lib64/libc.so.6` | 33 |
| `/tmp/pytest-of-root` | 26 |
| `/etc/hosts` | 22 |
| `/etc/resolv.conf` | 22 |
| `/etc/ssl` | 20 |
| `/etc/passwd` | 13 |
| `/proc/sys` | 11 |
| `/opt/codex` | 10 |
| `/usr/include` | 8 |
| `/proc/self` | 6 |
| `/etc/os-release` | 4 |
| `/tmp` | 4 |
| `/tmp/cckhePkG.o` | 4 |

## 網路

| socket | 次數 |
| --- | --- |
| `AF_INET, SOCK_DGRAM` | 66 |
| `AF_INET, SOCK_STREAM` | 22 |
| `AF_UNIX, SOCK_STREAM` | 2 |

| 連線目標 | 次數 |
| --- | --- |
| 172.64.155.209 連接埠 65535 | 19 |
| 104.18.32.47 連接埠 65535 | 19 |
| 104.18.32.47 連接埠 443 | 19 |
| 104.18.43.204 連接埠 65535 | 3 |
| 172.64.144.52 連接埠 65535 | 3 |
| 104.18.43.204 連接埠 443 | 3 |
