"""ConsoleGuard logic with a FAKE kernel32. This verifies our call sequence and restore behaviour only;
it cannot prove how a real Windows console reacts - that needs a Windows run (see README checklist)."""
import ctypes

from wterm.cli import ConsoleGuard


class FakeKernel32:
    def __init__(self, cp=437, mode=0x0003, handle=7, mode_ok=True, boom=False):
        self.cp, self.mode, self.handle, self.mode_ok, self.boom = cp, mode, handle, mode_ok, boom
        self.calls = []

    def GetConsoleOutputCP(self):
        if self.boom:
            raise OSError("kaboom")
        return self.cp

    def SetConsoleOutputCP(self, cp):
        self.calls.append(("SetConsoleOutputCP", cp))
        self.cp = cp
        return 1

    def GetStdHandle(self, n):
        self.calls.append(("GetStdHandle", n))
        return self.handle

    def GetConsoleMode(self, handle, ref):
        if not self.mode_ok:
            return 0
        ref._obj.value = self.mode
        return 1

    def SetConsoleMode(self, handle, mode):
        self.calls.append(("SetConsoleMode", mode))
        self.mode = mode
        return 1


def test_enable_sets_utf8_and_vt_then_restore_puts_everything_back():
    k = FakeKernel32(cp=437, mode=0x0003)
    g = ConsoleGuard(kernel32=k, platform="win32")
    assert g.enable() is True
    assert k.cp == 65001 and k.mode == 0x0003 | 0x0004
    assert ("GetStdHandle", 0xFFFFFFF5) in k.calls            # STD_OUTPUT_HANDLE (-11) as an unsigned DWORD
    g.restore()
    assert k.cp == 437 and k.mode == 0x0003


def test_enable_is_idempotent():
    k = FakeKernel32()
    g = ConsoleGuard(kernel32=k, platform="win32")
    g.enable()
    n = len(k.calls)
    assert g.enable() is True and len(k.calls) == n


def test_already_utf8_codepage_is_left_alone_and_not_restored():
    k = FakeKernel32(cp=65001)
    g = ConsoleGuard(kernel32=k, platform="win32")
    g.enable()
    g.restore()
    assert not any(c[0] == "SetConsoleOutputCP" for c in k.calls)


def test_redirected_stdout_gets_no_ansi_but_codepage_is_still_restored():
    k = FakeKernel32(cp=850, mode_ok=False)                   # GetConsoleMode fails when stdout is a pipe/file
    g = ConsoleGuard(kernel32=k, platform="win32")
    assert g.enable() is False
    assert not any(c[0] == "SetConsoleMode" for c in k.calls)
    g.restore()
    assert k.cp == 850


def test_invalid_handle_is_handled():
    k = FakeKernel32(handle=-1)
    assert ConsoleGuard(kernel32=k, platform="win32").enable() is False


def test_api_errors_never_propagate():
    k = FakeKernel32(boom=True)
    g = ConsoleGuard(kernel32=k, platform="win32")
    assert g.enable() is False
    g.restore()                                                # must not raise either


def test_non_windows_never_touches_kernel32():
    class Exploding:
        def __getattr__(self, name):
            raise AssertionError("kernel32 must not be used off Windows")

    g = ConsoleGuard(kernel32=Exploding(), platform="linux")
    g.enable()
    g.restore()


def test_restore_without_enable_is_a_noop():
    ConsoleGuard(kernel32=FakeKernel32(), platform="win32").restore()


def test_ctypes_byref_object_exposes_obj_on_this_python():
    # the fake relies on CPython's CArgObject._obj; fail loudly (not mysteriously) if that ever changes
    v = ctypes.c_ulong(5)
    assert ctypes.byref(v)._obj is v
