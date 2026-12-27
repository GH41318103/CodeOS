/*
 * codex-init：CodexOS 的 PID 1
 *
 *   1. 掛載 /proc、/sys、/dev、/tmp 等虛擬檔案系統
 *   2. 設定 lo 與 eth0
 *   3. 把 BaseOS + 其他唯讀磁碟（Toolchain、Codex）+ tmpfs 用 OverlayFS 合併成單一根目錄
 *   4. 在合併後的根目錄啟動 /bin/sh 或 Codex CLI，並回收所有殭屍行程
 *   5. 透過 virtio-serial 接受 Host 的 checkpoint / rollback / stop 指令
 *
 * PID 1 本身留在唯讀的 BaseOS，不在 OverlayFS 裡，所以環境被破壞時仍能執行回滾。
 *
 * 核心參數（全部可省略）：
 *   codexos.ip=10.0.2.15/24 codexos.gw=10.0.2.2 codexos.dns=10.0.2.3
 *   codexos.session=shell|codex
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <net/if.h>
#include <net/route.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/signalfd.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <sys/xattr.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

#define RUN "/mnt"              /* PID 1 專用的 tmpfs，放各層的掛載點 */
#define ROOT RUN "/root"        /* 合併後的根目錄 */
#define FWCFG "/sys/firmware/qemu_fw_cfg/by_name/opt/codexos/"
#define MAX_CKPT 16
#define OPAQUE "trusted.overlay.opaque"

struct checkpoint {
    char name[32];
    int dir;                    /* 內容放在 RUN/l<dir>/u */
    int parent;                 /* 建立當時所依據的 checkpoint，-1 = clean */
};

static struct checkpoint ckpt[MAX_CKPT];
static int ckpt_count;
static int current = -1;        /* 目前環境疊在哪個 checkpoint 上 */
static int upper_dir = -1;      /* 目前可寫層的編號 */
static int next_dir;
static char ro_layers[256];     /* "/mnt/ro1:/mnt/ro0:/"，最上層在前 */
static pid_t session = -1;
static int stopping;            /* Host 要求關機 */
static sigset_t old_mask;

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1e3 + ts.tv_nsec / 1e6;
}

static int warn(const char *what) {
    fprintf(stderr, "[CodexOS] %s: %s\n", what, strerror(errno));
    return -1;
}

static int write_file(const char *path, const char *text) {
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644);
    if (fd < 0) return -1;
    ssize_t n = write(fd, text, strlen(text));
    close(fd);
    return n == (ssize_t)strlen(text) ? 0 : -1;
}

static int read_file(const char *path, char *buf, size_t size) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return -1;
    size_t used = 0;
    ssize_t n;
    while (used < size - 1 && (n = read(fd, buf + used, size - 1 - used)) > 0) used += n;
    close(fd);
    buf[used] = 0;
    return (int)used;
}

/* 取得核心參數 key=value 的 value，沒有就回傳預設值 */
static const char *cmdline_get(const char *key, const char *fallback, char *out, size_t size) {
    char line[4096];
    size_t klen = strlen(key);
    snprintf(out, size, "%s", fallback);
    if (read_file("/proc/cmdline", line, sizeof line) > 0)
        for (char *p = strtok(line, " \n"); p; p = strtok(NULL, " \n"))
            if (!strncmp(p, key, klen) && p[klen] == '=') snprintf(out, size, "%s", p + klen + 1);
    return out;
}

/* ---------- 1. 虛擬檔案系統 ---------- */

static void mount_base_filesystems(void) {
    mount("proc", "/proc", "proc", 0, "");
    mount("sysfs", "/sys", "sysfs", 0, "");
    mount("devtmpfs", "/dev", "devtmpfs", 0, "");   /* 核心已自動掛載時會回傳 EBUSY */
    mount("tmpfs", "/tmp", "tmpfs", 0, "mode=1777");
    if (mount("tmpfs", RUN, "tmpfs", 0, "mode=0755,size=1m") < 0) warn("mount " RUN);
    mkdir(ROOT, 0755);
}

/* ---------- 2. 網路 ---------- */

static int set_addr(int fd, const char *ifname, unsigned long req, const char *ip) {
    struct ifreq ifr = {0};
    struct sockaddr_in *sin = (struct sockaddr_in *)&ifr.ifr_addr;
    snprintf(ifr.ifr_name, IFNAMSIZ, "%s", ifname);
    sin->sin_family = AF_INET;
    if (inet_pton(AF_INET, ip, &sin->sin_addr) != 1) { errno = EINVAL; return -1; }
    return ioctl(fd, req, &ifr);
}

static int link_up(int fd, const char *ifname) {
    struct ifreq ifr = {0};
    snprintf(ifr.ifr_name, IFNAMSIZ, "%s", ifname);
    if (ioctl(fd, SIOCGIFFLAGS, &ifr) < 0) return -1;
    ifr.ifr_flags |= IFF_UP | IFF_RUNNING;
    return ioctl(fd, SIOCSIFFLAGS, &ifr);
}

static void setup_network(void) {
    char ip[64], gw[64], mask[INET_ADDRSTRLEN];
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd < 0) { warn("socket"); return; }
    link_up(fd, "lo");

    if (access("/sys/class/net/eth0", F_OK) == 0) {
        cmdline_get("codexos.ip", "10.0.2.15/24", ip, sizeof ip);   /* 預設值為 QEMU user 網路 (NAT) */
        cmdline_get("codexos.gw", "10.0.2.2", gw, sizeof gw);
        char *slash = strchr(ip, '/');
        int prefix = slash ? atoi(slash + 1) : 24;
        if (slash) *slash = 0;
        if (prefix < 1 || prefix > 32) prefix = 24;
        struct in_addr m = { htonl(0xffffffffu << (32 - prefix)) };
        inet_ntop(AF_INET, &m, mask, sizeof mask);

        struct rtentry rt = {0};
        struct sockaddr_in *dst = (struct sockaddr_in *)&rt.rt_dst;
        struct sockaddr_in *gate = (struct sockaddr_in *)&rt.rt_gateway;
        struct sockaddr_in *gmask = (struct sockaddr_in *)&rt.rt_genmask;
        dst->sin_family = gate->sin_family = gmask->sin_family = AF_INET;
        rt.rt_flags = RTF_UP | RTF_GATEWAY;

        if (set_addr(fd, "eth0", SIOCSIFADDR, ip) < 0 ||
            set_addr(fd, "eth0", SIOCSIFNETMASK, mask) < 0 ||
            link_up(fd, "eth0") < 0 ||
            inet_pton(AF_INET, gw, &gate->sin_addr) != 1 ||
            ioctl(fd, SIOCADDRT, &rt) < 0)
            warn("eth0");
        else
            printf("[CodexOS] eth0 %s/%d gateway %s\n", ip, prefix, gw);
    }
    close(fd);
}

/* ---------- 3. 分層根目錄 ---------- */

/* vda 是 BaseOS（已是 /），vdb 之後的 SquashFS 依序疊上去 */
static void mount_readonly_layers(void) {
    char dev[32], dir[32], tmp[512];
    int count = 0;
    strcpy(ro_layers, "/");
    for (char c = 'b'; c <= 'h'; c++) {
        snprintf(dev, sizeof dev, "/dev/vd%c", c);
        if (access(dev, F_OK) < 0) break;
        snprintf(dir, sizeof dir, RUN "/ro%d", count);
        mkdir(dir, 0755);
        if (mount(dev, dir, "squashfs", MS_RDONLY, "") < 0) { warn(dev); rmdir(dir); continue; }
        snprintf(tmp, sizeof tmp, "%s:%s", dir, ro_layers);
        strcpy(ro_layers, tmp);
        count++;
    }
    printf("[CodexOS] %d read-only layer(s) on top of BaseOS\n", count);
}

/* 每個可寫層 / checkpoint 各用一個 tmpfs，丟棄時 umount 即可，不必逐檔刪除 */
static void layer_size(char *opt, size_t size) {
    char buf[2048];
    unsigned long avail = 0;
    if (read_file("/proc/meminfo", buf, sizeof buf) > 0) {
        char *p = strstr(buf, "MemAvailable:");
        if (p) avail = strtoul(p + 13, NULL, 10);
    }
    /* 留 16 MB 給系統，讓寫滿時得到 ENOSPC 而不是觸發 OOM */
    avail = avail > 17408 ? avail - 16384 : 1024;
    snprintf(opt, size, "mode=0755,size=%luk", avail);
}

static int new_layer(void) {
    char dir[48], sub[64], opt[64];
    int id = next_dir++;
    layer_size(opt, sizeof opt);
    snprintf(dir, sizeof dir, RUN "/l%d", id);
    if (mkdir(dir, 0755) < 0 || mount("tmpfs", dir, "tmpfs", 0, opt) < 0) { rmdir(dir); return -1; }
    snprintf(sub, sizeof sub, "%s/u", dir);
    mkdir(sub, 0755);
    snprintf(sub, sizeof sub, "%s/w", dir);
    mkdir(sub, 0755);
    return id;
}

static void drop_layer(int id) {
    char dir[48];
    if (id < 0) return;
    snprintf(dir, sizeof dir, RUN "/l%d", id);
    umount2(dir, MNT_DETACH);
    rmdir(dir);
}

/* 工作階段用自己的 /proc、/sys、/dev。/dev 是每次重建的 tmpfs，
 * 即使代理人執行 rm -rf /，回滾後裝置檔也會恢復，且看不到控制通道 */
static void mount_session_filesystems(void) {
    static const struct { const char *name; int major, minor; } nodes[] = {
        {"null", 1, 3}, {"zero", 1, 5}, {"full", 1, 7}, {"random", 1, 8}, {"urandom", 1, 9},
        {"tty", 5, 0}, {"console", 5, 1}, {"ttyS0", 4, 64},
    };
    char path[64];
    mkdir(ROOT "/proc", 0555);
    mkdir(ROOT "/sys", 0555);
    mkdir(ROOT "/dev", 0755);
    if (mount("proc", ROOT "/proc", "proc", 0, "") < 0) warn("session /proc");
    if (mount("sysfs", ROOT "/sys", "sysfs", 0, "") < 0) warn("session /sys");
    if (mount("tmpfs", ROOT "/dev", "tmpfs", 0, "mode=0755") < 0) { warn("session /dev"); return; }
    for (size_t i = 0; i < sizeof nodes / sizeof *nodes; i++) {
        snprintf(path, sizeof path, ROOT "/dev/%s", nodes[i].name);
        mknod(path, S_IFCHR | 0666, makedev(nodes[i].major, nodes[i].minor));
        chmod(path, 0666);
    }
    mkdir(ROOT "/dev/shm", 01777);
    chmod(ROOT "/dev/shm", 01777);
    mkdir(ROOT "/dev/pts", 0755);
    mount("devpts", ROOT "/dev/pts", "devpts", 0, "mode=0620,ptmxmode=0666");
    symlink("pts/ptmx", ROOT "/dev/ptmx");
    symlink("/proc/self/fd", ROOT "/dev/fd");
    symlink("/proc/self/fd/0", ROOT "/dev/stdin");
    symlink("/proc/self/fd/1", ROOT "/dev/stdout");
    symlink("/proc/self/fd/2", ROOT "/dev/stderr");
}

/* 以 base 這個 checkpoint 為底，加上全新的空白可寫層，掛載成 ROOT */
static int mount_root(int base) {
    char opt[2048];
    int n, id = new_layer();
    if (id < 0) return warn("tmpfs layer");

    n = snprintf(opt, sizeof opt, "lowerdir=");
    for (int c = base; c >= 0; c = ckpt[c].parent)
        n += snprintf(opt + n, sizeof opt - n, RUN "/l%d/u:", ckpt[c].dir);
    snprintf(opt + n, sizeof opt - n, "%s,upperdir=" RUN "/l%d/u,workdir=" RUN "/l%d/w",
             ro_layers, id, id);
    if (mount("overlay", ROOT, "overlay", 0, opt) < 0) {
        warn("overlay");
        drop_layer(id);
        return -1;
    }
    upper_dir = id;
    current = base;
    mount_session_filesystems();
    if (base < 0) {
        /* /tmp、/run 直接放在可寫層，這樣也會一起被回滾 */
        char dns[64], line[96];
        mkdir(ROOT "/tmp", 01777);
        chmod(ROOT "/tmp", 01777);
        cmdline_get("codexos.dns", "10.0.2.3", dns, sizeof dns);
        snprintf(line, sizeof line, "nameserver %s\n", dns);
        unlink(ROOT "/etc/resolv.conf");
        write_file(ROOT "/etc/resolv.conf", line);
    }
    return 0;
}

/* ---------- 4. 工作階段 ---------- */

static void load_env(void) {
    /* Host 用 fw_cfg 傳入的 KEY=VALUE（例如 OPENAI_API_KEY），不會出現在核心參數裡 */
    static char buf[8192];
    if (read_file(FWCFG "env/raw", buf, sizeof buf) <= 0) return;
    for (char *p = strtok(buf, "\n"); p; p = strtok(NULL, "\n"))
        if (strchr(p, '=')) putenv(p);
}

static void start_session(int first) {
    fflush(stdout);
    session = fork();
    if (session < 0) { warn("fork"); return; }
    if (session > 0) return;

    char mode[16];
    cmdline_get("codexos.session", "shell", mode, sizeof mode);
    sigprocmask(SIG_SETMASK, &old_mask, NULL);
    setsid();
    int tty = open("/dev/ttyS0", O_RDWR);           /* 取得控制終端，Ctrl+C 才有作用 */
    if (tty < 0) tty = open("/dev/console", O_RDWR);
    if (tty >= 0) {
        ioctl(tty, TIOCSCTTY, 0);
        dup2(tty, 0); dup2(tty, 1); dup2(tty, 2);
        if (tty > 2) close(tty);
    }
    clearenv();
    setenv("PATH", "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", 1);
    setenv("HOME", "/root", 1);
    setenv("TERM", "linux", 1);
    setenv("LANG", "C.UTF-8", 1);
    load_env();
    if (getenv("COLUMNS") && getenv("LINES")) {     /* 序列埠沒有視窗大小，由 Host 告知 */
        struct winsize ws = { atoi(getenv("LINES")), atoi(getenv("COLUMNS")), 0, 0 };
        ioctl(0, TIOCSWINSZ, &ws);
        unsetenv("COLUMNS");
        unsetenv("LINES");
    }

    /* Host 指定的指令只在開機時執行一次，回滾後不重跑 */
    char cmd[32768];
    int has_cmd = first && read_file(FWCFG "cmd/raw", cmd, sizeof cmd) > 0;
    if (chroot(ROOT) < 0 || chdir("/root") < 0) { warn("chroot"); _exit(127); }
    if (has_cmd)
        execl("/bin/sh", "sh", "-c", cmd, (char *)NULL);
    else if (!strcmp(mode, "codex"))
        /* 不啟動背景伺服器以節省記憶體；異常結束時改進 shell，避免直接關機遺失資料 */
        execl("/bin/sh", "sh", "-c",
              "codex --no-daemon && exit; "
              "echo \"[CodexOS] Codex exited with status $?; type 'exit' to power off\"; exec /bin/sh",
              (char *)NULL);
    execl("/bin/sh", "/bin/sh", (char *)NULL);
    warn("execve /bin/sh");
    _exit(127);
}

/* ---------- 5. checkpoint / rollback ---------- */

static int copy_data(const char *src, const char *dst, const struct stat *st) {
    static char buf[1 << 17];
    ssize_t n;
    int rc = 0;
    int in = open(src, O_RDONLY | O_CLOEXEC);
    int out = open(dst, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (in < 0 || out < 0) rc = -1;
    while (!rc && (n = read(in, buf, sizeof buf)) != 0)
        if (n < 0 || write(out, buf, n) != n) rc = -1;
    if (!rc && fchmod(out, st->st_mode & 07777) < 0) rc = -1;
    if (in >= 0) close(in);
    if (out >= 0) close(out);
    return rc;
}

/* 複製整個 upperdir，包含 OverlayFS 的刪除標記（0:0 字元裝置與 opaque 屬性） */
static int copy_tree(const char *src, const char *dst) {
    DIR *d = opendir(src);
    struct dirent *e;
    int rc = 0;
    if (!d) return -1;
    while (!rc && (e = readdir(d))) {
        char s[4096], t[4096], link[4096];
        struct stat st;
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        if (snprintf(s, sizeof s, "%s/%s", src, e->d_name) >= (int)sizeof s ||
            snprintf(t, sizeof t, "%s/%s", dst, e->d_name) >= (int)sizeof t) {
            errno = ENAMETOOLONG;
            rc = -1;
            break;
        }
        if (lstat(s, &st) < 0) { rc = -1; break; }
        if (S_ISDIR(st.st_mode)) {
            char v[4];
            if (mkdir(t, 0700) < 0 || copy_tree(s, t) < 0 || chmod(t, st.st_mode & 07777) < 0) rc = -1;
            else if (lgetxattr(s, OPAQUE, v, sizeof v) == 1 && lsetxattr(t, OPAQUE, v, 1, 0) < 0) rc = -1;
        } else if (S_ISREG(st.st_mode)) {
            rc = copy_data(s, t, &st);
        } else if (S_ISLNK(st.st_mode)) {
            ssize_t n = readlink(s, link, sizeof link - 1);
            if (n < 0) rc = -1;
            else { link[n] = 0; rc = symlink(link, t); }
        } else {
            rc = mknod(t, st.st_mode, st.st_rdev);
        }
        if (!rc) {
            struct timespec times[2] = { st.st_atim, st.st_mtim };
            utimensat(AT_FDCWD, t, times, AT_SYMLINK_NOFOLLOW);
        }
    }
    int saved = errno;
    closedir(d);
    errno = saved;
    return rc;
}

static int find_checkpoint(const char *name) {
    for (int i = 0; i < ckpt_count; i++)
        if (!strcmp(ckpt[i].name, name)) return i;
    return -1;
}

static void reply(int fd, const char *fmt, ...) {
    char buf[1024];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof buf - 1, fmt, ap);
    va_end(ap);
    if (n > (int)sizeof buf - 2) n = sizeof buf - 2;
    buf[n++] = '\n';
    /* 指令可能比「Host 已連線」的通知先到，此時寫入會得到 EAGAIN，稍等再送 */
    ssize_t w = -1;
    for (int i = 0; i < 1000 && (w = write(fd, buf, n)) < 0 && errno == EAGAIN; i++) {
        struct timespec ms = { 0, 1000000 };
        nanosleep(&ms, NULL);
    }
    if (w != n) warn("control reply");
}

/* 被強制結束的全螢幕程式（如 Codex）來不及還原終端機：關閉滑鼠、焦點、貼上與鍵盤模式，
 * 離開替代畫面並顯示游標。先存游標（ESC 7），原本就不在替代畫面時位置才不會跳掉 */
static void reset_terminal(void) {
    printf("\033[?1000l\033[?1002l\033[?1003l\033[?1006l\033[?1004l\033[?2004l"
           "\033[<9u\033[>4;0m\0337\033[?1049l\033[<9u\033[0m\033[?25h");
}

static void do_checkpoint(int fd, const char *name) {
    char src[64], dst[64];
    double t0 = now_ms();
    if (!*name || strlen(name) >= sizeof ckpt[0].name || !strcmp(name, "clean")) {
        reply(fd, "error invalid checkpoint name");
        return;
    }
    if (find_checkpoint(name) >= 0) { reply(fd, "error checkpoint exists: %s", name); return; }
    if (ckpt_count == MAX_CKPT) { reply(fd, "error too many checkpoints (max %d)", MAX_CKPT); return; }

    int id = new_layer();
    if (id < 0) { reply(fd, "error %s", strerror(errno)); return; }
    snprintf(src, sizeof src, RUN "/l%d/u", upper_dir);
    snprintf(dst, sizeof dst, RUN "/l%d/u", id);

    kill(-1, SIGSTOP);                              /* 複製期間凍結所有行程，內容才會一致 */
    int rc = copy_tree(src, dst);
    int saved = errno;
    kill(-1, SIGCONT);
    if (rc < 0) {
        drop_layer(id);
        reply(fd, "error checkpoint: %s", strerror(saved));
        return;
    }
    struct checkpoint *c = &ckpt[ckpt_count];
    strcpy(c->name, name);
    c->dir = id;
    c->parent = current;
    ckpt_count++;
    reply(fd, "ok checkpoint %s %.3f ms", name, now_ms() - t0);
}

static void do_rollback(int fd, const char *name) {
    int target = -1;
    double t0 = now_ms();
    if (*name && strcmp(name, "clean")) {
        target = find_checkpoint(name);
        if (target < 0) { reply(fd, "error no such checkpoint: %s", name); return; }
    }
    int old = upper_dir;

    kill(-1, SIGKILL);                              /* 結束 PID 1 以外的所有行程 */
    while (waitpid(-1, NULL, 0) > 0 || errno == EINTR) {}
    session = -1;
    umount2(ROOT, MNT_DETACH);                      /* 連同底下的 /proc、/sys、/dev */
    if (mount_root(target) < 0) {
        reply(fd, "error rollback failed, powering off");
        sync();
        reboot(RB_POWER_OFF);
    }
    reset_terminal();
    printf("\n[CodexOS] Rolled back to '%s'\n", target < 0 ? "clean" : ckpt[target].name);
    start_session(0);
    reply(fd, "ok rollback %s %.3f ms", target < 0 ? "clean" : ckpt[target].name, now_ms() - t0);

    /* 釋放舊的可寫層可能較久，放在回覆之後；完成後再用釋出的記憶體放大新的可寫層 */
    char dir[48], opt[64];
    drop_layer(old);
    layer_size(opt, sizeof opt);
    snprintf(dir, sizeof dir, RUN "/l%d", upper_dir);
    mount("tmpfs", dir, "tmpfs", MS_REMOUNT, opt);
}

/* 先請所有行程自行結束，最多等 1 秒，剩下的（包含閒置的互動式 shell）強制結束 */
static void do_stop(int fd) {
    double t0 = now_ms();
    stopping = 1;
    reply(fd, "ok stop");
    kill(-1, SIGTERM);
    while (now_ms() - t0 < 1000) {
        struct timespec ms = { 0, 1000000 };
        pid_t pid = waitpid(-1, NULL, WNOHANG);
        if (pid < 0 && errno == ECHILD) return;
        if (pid <= 0) nanosleep(&ms, NULL);
    }
    kill(-1, SIGKILL);
    while (waitpid(-1, NULL, 0) > 0 || errno == EINTR) {}
}

static void handle_command(int fd, char *line) {
    char *arg = strchr(line, ' ');
    if (arg) *arg++ = 0; else arg = "";
    if (!strcmp(line, "ping")) reply(fd, "ok pong");
    else if (!strcmp(line, "checkpoint")) do_checkpoint(fd, arg);
    else if (!strcmp(line, "rollback")) do_rollback(fd, arg);
    else if (!strcmp(line, "stop")) do_stop(fd);
    else if (!strcmp(line, "list")) {
        char out[900];
        int n = snprintf(out, sizeof out, "clean%s", current < 0 ? "*" : "");
        for (int i = 0; i < ckpt_count; i++)
            n += snprintf(out + n, sizeof out - n, " %s%s", ckpt[i].name, current == i ? "*" : "");
        reply(fd, "ok %s", out);
    } else reply(fd, "error unknown command: %s", line);
}

/* 找出名為 codexos.control 的 virtio-serial port */
static int open_control(void) {
    char path[320], name[64];
    int fd = -1;
    DIR *d = opendir("/sys/class/virtio-ports");
    struct dirent *e;
    if (!d) return -1;
    while (fd < 0 && (e = readdir(d))) {
        if (e->d_name[0] == '.') continue;
        snprintf(path, sizeof path, "/sys/class/virtio-ports/%s/name", e->d_name);
        if (read_file(path, name, sizeof name) <= 0) continue;
        name[strcspn(name, "\n")] = 0;
        if (strcmp(name, "codexos.control")) continue;
        snprintf(path, sizeof path, "/dev/%s", e->d_name);
        fd = open(path, O_RDWR | O_NONBLOCK | O_CLOEXEC);
        if (fd < 0) warn(path);
    }
    closedir(d);
    if (fd >= 0) {
        /* Host 未連線時 poll 會一直回報 HUP，所以改由 SIGIO 通知，閒置時不耗 CPU */
        fcntl(fd, F_SETOWN, getpid());
        fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_ASYNC);
    }
    return fd;
}

static void read_control(int fd) {
    static char buf[256];
    static size_t used;
    ssize_t n;
    while (!stopping && (n = read(fd, buf + used, sizeof buf - 1 - used)) > 0) {
        char *nl;
        used += n;
        buf[used] = 0;
        while (!stopping && (nl = strchr(buf, '\n'))) {
            *nl = 0;
            handle_command(fd, buf);
            used -= nl + 1 - buf;
            memmove(buf, nl + 1, used + 1);
        }
        if (used == sizeof buf - 1) used = 0;       /* 過長的指令直接丟棄 */
    }
}

int main(void) {
    /* PID 1 不能結束；SIGCHLD 與控制通道都透過 signalfd 在主迴圈處理 */
    sigset_t mask;
    sigemptyset(&mask);
    sigaddset(&mask, SIGCHLD);
    sigaddset(&mask, SIGIO);
    sigprocmask(SIG_BLOCK, &mask, &old_mask);
    int sfd = signalfd(-1, &mask, SFD_NONBLOCK | SFD_CLOEXEC);

    umask(022);
    mount_base_filesystems();

    printf("\n==============================================\n");
    printf("[CodexOS] PID 1 (codex-init) Booted Successfully!\n");
    printf("==============================================\n\n");

    setup_network();
    mount_readonly_layers();
    if (mount_root(-1) < 0) printf("[CodexOS] OverlayFS unavailable\n");
    int cfd = open_control();
    start_session(1);

    for (;;) {
        struct pollfd pfd = { sfd, POLLIN, 0 };
        struct signalfd_siginfo si;
        poll(&pfd, 1, cfd >= 0 ? 1000 : -1);
        while (read(sfd, &si, sizeof si) > 0) {}

        int status, done = 0;
        pid_t pid;
        while ((pid = waitpid(-1, &status, WNOHANG)) > 0)   /* 回收所有殭屍行程 */
            if (pid == session) done = 1;
        if (done) break;
        if (cfd >= 0) read_control(cfd);
        if (stopping) break;
    }

    if (stopping) reset_terminal();
    printf("\n[CodexOS] %s. Powering off MicroVM...\n", stopping ? "Stopped by host" : "Main agent exited");
    fflush(stdout);
    tcdrain(STDOUT_FILENO);                         /* 等序列埠送完，避免與核心訊息交錯 */
    sync();
    reboot(RB_POWER_OFF);
    return 0;
}
