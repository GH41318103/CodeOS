"""測試與基準測試共用：啟動 CodexOS 並透過序列埠下指令。"""
import os
import pathlib
import re
import select
import subprocess
import tempfile
import time

from codexosctl import IMAGES, qemu_command, request


class VM:
    def __init__(self, images=IMAGES, env=None, **options):
        self.tmp = tempfile.TemporaryDirectory(prefix="codexos-")
        self.sock = os.path.join(self.tmp.name, "ctl")
        fw = {}
        if env:
            fw["env"] = os.path.join(self.tmp.name, "env")
            pathlib.Path(fw["env"]).write_text("\n".join(f"{k}={v}" for k, v in env.items()))
        self.log = b""
        self.pos = 0
        self.serial = 0
        self.started = time.perf_counter()
        self.proc = subprocess.Popen(qemu_command(images, self.sock, fw_cfg=fw, **options),
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT)

    def expect(self, pattern, timeout=30):
        """等待輸出符合 pattern，回傳 match；只搜尋尚未處理過的輸出。"""
        end = time.monotonic() + timeout
        while True:
            m = re.compile(pattern, re.S).search(self.log, self.pos)
            if m:
                self.pos = m.end()
                return m
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.proc.stdout], [], [], left)[0]:
                raise TimeoutError(f"等不到 {pattern!r}，最後輸出：{self.log[-1500:]!r}")
            data = os.read(self.proc.stdout.fileno(), 65536)
            if not data:
                raise ConnectionError(f"VM 已結束，最後輸出：{self.log[-1500:]!r}")
            self.log += data

    def wait_prompt(self, timeout=30):
        self.expect(rb"/?~? # ", timeout)
        return (time.perf_counter() - self.started) * 1000

    def send(self, text):
        self.proc.stdin.write(text.encode() + b"\n")
        self.proc.stdin.flush()

    def run(self, command, timeout=60):
        """在 VM 內執行指令，回傳 (結束碼, 輸出)。command 不可超過 tty 單行上限（約 4000 字元）。"""
        self.serial += 1
        n = self.serial
        # 標記拆開寫，避免比對到 tty 回顯的指令本身
        self.send(f"echo B''EGIN{n}; {{ {command}\n}} 2>&1; echo E''ND{n}:$?:")
        m = self.expect(rb"BEGIN%d\r?\n(.*?)END%d:(\d+):" % (n, n), timeout)
        text = m.group(1).decode(errors="replace").replace("\r\n", "\n")
        return int(m.group(2)), re.sub(r"^> ", "", text)

    def control(self, line):
        return request(self.sock, line)

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
        self.proc.wait(10)
        self.proc.stdin.close()
        self.proc.stdout.close()
        self.tmp.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
