"""Full-stack smoke test in a real pseudo-terminal (POSIX only): the real `wterm` TUI, the real
Python<->Node subprocess pipe and the real bridge.js - with whatsapp-web.js replaced by the test stub.

Proves the pieces are wired together and shut down cleanly. It does NOT prove live WhatsApp works.
Windows has no pty/fcntl/termios, so this module is skipped there; test_e2e_headless.py is the
cross-platform equivalent and runs on Windows too.
"""
import sys

import pytest

if sys.platform == "win32":
    pytest.skip("POSIX pty test (needs fcntl/termios); see test_e2e_headless.py for the Windows-capable one",
                allow_module_level=True)

import fcntl  # noqa: E402
import os  # noqa: E402
import re
import select
import shutil
import struct
import subprocess
import sys
import termios
import time
from pathlib import Path

import pytest

pty = pytest.importorskip("pty")
pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(sys.platform == "win32" or not shutil.which("node"), reason="needs POSIX pty and node")]
HOOK = Path(__file__).parent / "node_stub" / "hook.js"
SRC = Path(__file__).resolve().parents[1] / "src"
ANSI = re.compile(rb"\x1b\[[0-9;?<>=]*[A-Za-z]|\x1b[()][A-Z0-9]|\x1b[=>]")


def test_tui_with_real_bridge_process_and_stubbed_library(tmp_path):
    env = dict(os.environ, TERM="xterm-256color", COLORTERM="truecolor", WTERM_HOME=str(tmp_path / "home"),
               NODE_OPTIONS=f'-r "{HOOK}"',                                   # quoted: paths may contain spaces
               PYTHONPATH=os.pathsep.join(filter(None, [str(SRC), os.environ.get("PYTHONPATH", "")])))
    # openpty + Popen instead of pty.fork(): fork() in a multi-threaded process is deprecated in Python 3.14
    fd, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 35, 120, 0, 0))
    proc = subprocess.Popen([sys.executable, "-m", "wterm"], stdin=slave, stdout=slave, stderr=slave,
                            env=env, start_new_session=True, close_fds=True)
    os.close(slave)
    buf = bytearray()

    def pump(sec):
        end = time.time() + sec
        while time.time() < end:
            if select.select([fd], [], [], 0.2)[0]:
                try:
                    buf.extend(os.read(fd, 1 << 16))
                except OSError:
                    return

    def text(since=0):
        return ANSI.sub(b"", bytes(buf[since:])).decode("utf-8", "replace")

    def node_pids():
        return subprocess.run(["pgrep", "-x", "node"], capture_output=True, text=True).stdout.split()

    try:
        pump(7)
        t = text()
        assert "Alice" in t and "Connected" in t and "incoming!" in t
        assert len(node_pids()) == 1
        mark = len(buf)
        os.write(fd, b"\r")
        pump(2.5)
        assert "old one" in text(mark)
        mark = len(buf)
        os.write(fd, b"hello from pty")
        pump(0.5)
        os.write(fd, b"\r")
        pump(2.5)
        assert "hello from pty" in text(mark)
        os.write(fd, b"\x11")
        pump(1.5)
        assert "Quit WTerm?" in text()
        os.write(fd, b"y")
        pump(4)
        assert proc.wait(timeout=10) == 0
        time.sleep(1.5)
        assert node_pids() == []
    finally:
        if proc.poll() is None:
            proc.kill()
        os.close(fd)
