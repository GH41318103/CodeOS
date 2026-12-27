#!/usr/bin/env python3
"""實際開機驗證 CodexOS：網路、分層、殭屍回收、checkpoint / rollback、Codex CLI。"""
import json
import re
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from codexosctl import stop
from vm import VM


class ScriptedModel(BaseHTTPRequestHandler):
    """假的 Responses API：依固定腳本要求 Codex 執行指令，不需要 API 金鑰。

    只驗證 Codex 的工具在 VM 內能運作，不代表模型的除錯能力。
    """
    steps = ["cd /root/p && python3 -m pytest -q",
             "cd /root/p && sed -i 's/a - b/a + b/' calc.py && python3 -m pytest -q"]
    outputs = []

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_error(404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        type(self).outputs = [json.dumps(i) for i in body["input"] if i["type"] == "custom_tool_call_output"]
        n = len(self.outputs)
        if n < len(self.steps):
            item = {"type": "custom_tool_call", "id": f"i{n}", "call_id": f"c{n}", "name": "exec",
                    "input": f"text(await tools.exec_command({json.dumps({'cmd': self.steps[n]})}))"}
        else:
            item = {"type": "message", "id": "m", "role": "assistant",
                    "content": [{"type": "output_text", "text": "ALL-DONE"}]}
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        usage = {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}
        for event in ({"type": "response.created", "response": {"id": "r"}},
                      {"type": "response.output_item.done", "output_index": 0, "item": item},
                      {"type": "response.completed", "response": {"id": "r", "usage": usage}}):
            self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())


class CodexOSTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vm = VM()
        cls.addClassCleanup(cls.vm.close)       # 開機失敗時也會關閉 VM
        cls.vm.wait_prompt()

    def setUp(self):
        self.rollback("clean")

    def ok(self, command, timeout=60):
        code, out = self.vm.run(command, timeout)
        self.assertEqual(code, 0, out)
        return out.strip()

    def rollback(self, name):
        text, ms = self.vm.control(f"rollback {name}")
        self.assertTrue(text.startswith("ok"), text)
        self.vm.expect(rb"Rolled back to")
        self.vm.wait_prompt()
        return ms

    def checkpoint(self, name):
        text, _ = self.vm.control(f"checkpoint {name}")
        self.assertTrue(text.startswith("ok"), text)

    def test_network(self):
        self.assertIn("10.0.2.15", self.ok("ip addr show eth0"))
        out = self.ok("python3 -c 'import urllib.request as u,urllib.error as e\n"
                      "try: u.urlopen(\"https://api.openai.com/v1/models\",timeout=20)\n"
                      "except e.HTTPError as x: print(\"HTTP\",x.code)'")
        self.assertIn("HTTP 401", out)  # TLS 與 API 可達，只是沒帶金鑰

    def test_toolchain(self):
        self.ok("cd /tmp && printf '#include <stdio.h>\\nint main(){puts(\"hi\");}' >a.c "
                "&& printf 'a: a.c\\n\\tgcc -o a a.c\\n' >Makefile && make && ./a | grep hi")
        self.ok("cd /tmp && echo 'def test_x(): assert 1+1==2' >test_x.py && python3 -m pytest -q test_x.py")
        self.ok("cd /tmp && git init -q r && cd r && git config user.name a && git config user.email a@b "
                "&& echo x>f && git add f && git commit -qm m && git log --oneline | grep m")

    def test_codex_starts(self):
        self.assertRegex(self.ok("codex --version"), r"codex-cli \d")

    def test_codex_runs_tools_in_vm(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), ScriptedModel)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.ok("mkdir /root/p && cd /root/p && git init -q . "
                "&& printf 'def add(a, b):\\n    return a - b\\n' >calc.py "
                "&& printf 'from calc import add\\ndef test_add(): assert add(2,3)==5\\n' >test_calc.py")
        out = self.ok("cd /root/p && OPENAI_API_KEY= codex exec -c model_provider=mock -c 'model_providers.mock="
                      f"{{name=\"mock\",base_url=\"http://10.0.2.2:{server.server_port}/v1\",wire_api=\"responses\"}}' "
                      "'fix the failing test' </dev/null")
        self.assertIn("ALL-DONE", out)
        self.assertIn("1 failed", ScriptedModel.outputs[0])
        self.assertIn("1 passed", ScriptedModel.outputs[1])
        self.assertIn("a + b", self.ok("cat /root/p/calc.py"))

    def test_zombies_are_reaped(self):
        self.ok("for i in 1 2 3 4 5 6 7 8 9; do (sleep 0.1 & ) ; done; sleep 0.5")
        self.assertEqual(self.ok("grep -l '^State:.Z' /proc/[0-9]*/status 2>/dev/null | wc -l"), "0")

    def test_rollback_restores_destroyed_system(self):
        self.vm.send("rm -rf /bin /sbin /usr /etc /lib /root /dev/* 2>/dev/null; echo GO''NE")
        self.vm.expect(rb"GONE", 60)
        code, _ = self.vm.run("/bin/ls /")
        self.assertNotEqual(code, 0)
        self.rollback("clean")
        self.ok("ls /usr/bin/gcc /etc/passwd /dev/null /dev/ptmx && python3 -c 'import json' && echo x >/dev/null")

    def test_checkpoints(self):
        self.ok("mkdir /work && echo 1 >/work/a && ln -s a /work/l && echo base >/work/gone")
        self.checkpoint("c1")
        # 刪除下層目錄後重建（opaque）、刪除檔案（whiteout）
        self.ok("echo 2 >/work/a && rm /work/gone && rm -rf /usr/lib/python3.12/json "
                "&& mkdir /usr/lib/python3.12/json && rm /etc/profile")
        self.checkpoint("c2")
        self.ok("rm -rf /work")
        self.rollback("c2")
        self.assertEqual(self.ok("cat /work/l; ls /work | tr '\\n' ' '; ls /usr/lib/python3.12/json | wc -l; "
                                 "[ -e /etc/profile ] || echo noprofile"), "2\na l 0\nnoprofile")
        self.rollback("c1")
        self.assertEqual(self.ok("cat /work/a /work/gone; [ -e /etc/profile ] && echo profile"), "1\nbase\nprofile")
        self.ok("ls /usr/lib/python3.12/json/__init__.py")
        self.rollback("c2")
        self.assertEqual(self.ok("cat /work/a"), "2")
        self.assertIn("c1 c2*", self.vm.control("list")[0])
        self.assertIn("exists", self.vm.control("checkpoint c1")[0])
        self.assertIn("error", self.vm.control("rollback nope")[0])

    def test_rollback_under_50ms_with_large_upper(self):
        self.ok("dd if=/dev/zero of=/big bs=1M count=200; (while :; do :; done) & sleep 0.1")
        text, ms = self.vm.control("rollback clean")
        self.vm.expect(rb"Rolled back to")
        self.vm.wait_prompt()
        self.assertLess(ms, 50, text)
        self.assertGreater(int(re.search(r"\d+", self.ok("grep MemAvailable /proc/meminfo")).group()), 700000)


class CodexSessionTest(unittest.TestCase):
    """--codex 模式：登入後、回滾後都要能再次啟動。"""

    def test_interactive_codex_restarts_when_logged_in(self):
        with VM(env={"COLUMNS": "100", "LINES": "30"}) as vm:
            vm.wait_prompt()
            self.assertEqual(vm.run("echo sk-invalid | codex login --with-api-key")[0], 0)
            for command in ("codex", "codex --no-daemon"):
                with self.subTest(command):
                    vm.control(f"checkpoint {len(command)}")
                    vm.send(command + "; echo R''C=$?")
                    vm.expect(rb"Ask Codex", 20)
                    with self.assertRaises(TimeoutError):
                        vm.expect(rb"RC=\d", 6)     # 沒有自行結束
                    self.assertTrue(vm.control(f"rollback {len(command)}")[0].startswith("ok"))
                    vm.expect(rb"Rolled back to")
                    vm.wait_prompt()

    def test_session_survives_codex_failure_and_rollback(self):
        with VM(session="codex", env={"COLUMNS": "100", "LINES": "30"}) as vm:
            vm.expect(rb"(?i)sign in", 20)
            vm.control("rollback")
            vm.expect(rb"Rolled back to.*(?i:sign in)", 20)
        with VM(session="codex", layers=False) as vm:       # 沒有 codex 執行檔
            vm.expect(rb"type 'exit'", 20)
            vm.wait_prompt()


class StopTest(unittest.TestCase):
    def assert_stops(self, vm, limit_ms):
        text, ms = stop(vm.sock)
        self.assertEqual(text, "ok stop")
        self.assertLess(ms, limit_ms)
        self.assertEqual(vm.proc.wait(5), 0)
        vm.expect(rb"Stopped by host. Powering off")

    def test_stop_idle_shell(self):
        with VM() as vm:
            vm.wait_prompt()
            self.assert_stops(vm, 3000)

    def test_stop_lets_programs_finish_and_kills_stubborn_ones(self):
        with VM() as vm:
            vm.wait_prompt()
            vm.send("(trap 'echo CLEAN''UP >/dev/ttyS0; exit' TERM; while :; do sleep 0.1; done) & "
                    "(trap '' TERM HUP; echo REA''DY; while :; do sleep 1; done)")
            vm.expect(rb"READY")
            text, ms = stop(vm.sock)
            self.assertEqual(text, "ok stop")
            self.assertLess(ms, 3000)
            vm.expect(rb"CLEANUP.*Stopped by host")
            self.assertEqual(vm.proc.wait(5), 0)

    def test_stop_while_codex_is_open(self):
        with VM(session="codex", env={"COLUMNS": "100", "LINES": "30"}) as vm:
            vm.expect(rb"(?i)sign in", 20)
            self.assert_stops(vm, 3000)
            # Host 的終端機要離開替代畫面並關閉滑鼠回報
            for mode in (b"\x1b[?1049", b"\x1b[?1003"):
                self.assertIn(mode + b"h", vm.log)
                self.assertGreater(vm.log.rfind(mode + b"l"), vm.log.rfind(mode + b"h"))


class BareTest(unittest.TestCase):
    def test_boots_without_layers_or_network(self):
        with VM(layers=False, network=False, mem=128) as vm:
            vm.wait_prompt()
            self.assertEqual(vm.run("echo x >/etc/new && cat /etc/new"), (0, "x\n"))
            vm.send("exit")
            vm.expect(rb"Powering off")
            self.assertEqual(vm.proc.wait(10), 0)


if __name__ == "__main__":
    sys.exit(unittest.main(verbosity=2))
