#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <signal.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <sys/reboot.h>

// 1. SIGCHLD 訊號處理：即時回收所有殭屍行程 (PID 1 核心職責)
static void sigchld_handler(int sig) {
    (void)sig;
    while (waitpid(-1, NULL, WNOHANG) > 0) {
        // 持續回收所有已結束的子行程
    }
}

// 2. 掛載基礎虛擬檔案系統
static void mount_base_filesystems(void) {
    mkdir("/proc", 0555);
    mkdir("/sys", 0555);
    mkdir("/dev", 0755);
    mkdir("/tmp", 01777);

    mount("proc", "/proc", "proc", 0, "");
    mount("sysfs", "/sys", "sysfs", 0, "");
    mount("devtmpfs", "/dev", "devtmpfs", 0, "");
    mount("tmpfs", "/tmp", "tmpfs", 0, "");
}

int main(int argc, char *argv[]) {
    (void)argc;
    (void)argv;

    // 註冊殭屍行程回收器
    struct sigaction sa = {0};
    sa.sa_handler = sigchld_handler;
    sa.sa_flags = SA_RESTART | SA_NOCLDSTOP;
    sigaction(SIGCHLD, &sa, NULL);

    // 掛載核心虛擬目錄
    mount_base_filesystems();

    printf("\n==============================================\n");
    printf("[CodexOS] PID 1 (codex-init) Booted Successfully!\n");
    printf("==============================================\n\n");
    fflush(stdout);

    // 3. 建立子行程啟動目標環境 (目前先啟動 /bin/sh 驗證，後續改為 Codex CLI)
    pid_t pid = fork();
    if (pid == 0) {
        char *sh_argv[] = {"/bin/sh", NULL};
        char *sh_envp[] = {"PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "TERM=linux", NULL};
        execve("/bin/sh", sh_argv, sh_envp);
        perror("execve /bin/sh failed");
        _exit(127);
    } else if (pid > 0) {
        // PID 1 進入主迴圈持續守護並回收行程，直到主工作結束
        int status;
        while (waitpid(pid, &status, 0) < 0) {
            // 若被 SIGCHLD 中斷則繼續等待主子行程
        }
    }

    printf("[CodexOS] Main agent exited. Powering off MicroVM...\n");
    fflush(stdout);
    sync();
    reboot(RB_POWER_OFF);
    return 0;
}
