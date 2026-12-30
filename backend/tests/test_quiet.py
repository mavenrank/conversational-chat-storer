"""Background work steps aside while the machine is in use."""

from __future__ import annotations

import subprocess
import sys
import threading

import pytest

from ccsweb import quiet


@pytest.fixture
def probes(monkeypatch):
    """Pausing switched on (the suite turns it off) with fake probes."""
    monkeypatch.delenv("CCSWEB_NEVER_PAUSE", raising=False)
    monkeypatch.setattr(quiet, "_cache", (0.0, None))
    state = {"game": None, "cpu": None, "gpu": None, "battery": None}
    for name in state:
        monkeypatch.setattr(quiet, f"_{name}", lambda name=name: state[name])
    monkeypatch.setattr(quiet, "_CACHE_SECONDS", 0.0)
    return state


def test_the_first_busy_reason_wins_and_a_broken_probe_is_ignored(probes, monkeypatch):
    assert quiet.busy() is None
    probes["gpu"] = "GPU at 90%"
    probes["battery"] = "battery at 10% and not charging"
    assert quiet.busy() == "GPU at 90%"

    def broken():
        raise OSError("no such counter")

    monkeypatch.setattr(quiet, "_gpu", broken)
    assert quiet.busy() == "battery at 10% and not charging"


def test_never_pause_overrides_everything(probes, monkeypatch):
    probes["game"] = "a full-screen game is running"
    monkeypatch.setenv("CCSWEB_NEVER_PAUSE", "1")
    assert quiet.busy() is None


def test_answers_are_cached_between_checks(probes, monkeypatch):
    monkeypatch.setattr(quiet, "_CACHE_SECONDS", 60.0)
    assert quiet.busy() is None
    probes["cpu"] = "CPU at 80%"
    assert quiet.busy() is None  # still the cached answer


def test_waiting_resumes_once_the_machine_is_free(probes):
    probes["game"] = "a full-screen game is running"
    stop = threading.Event()
    timer = threading.Timer(0.2, lambda: probes.update(game=None))
    timer.start()
    assert quiet.wait_until_idle(stop, "test", check_every=0.05) is True
    timer.cancel()


def test_waiting_gives_up_when_asked_to_stop(probes):
    probes["cpu"] = "CPU at 99%"
    stop = threading.Event()
    threading.Timer(0.1, stop.set).start()
    assert quiet.wait_until_idle(stop, "test", check_every=0.05) is False


def test_only_one_server_per_data_folder(tmp_path):
    assert quiet.single_instance(tmp_path) is True
    held = quiet._lock_file
    try:
        assert quiet.single_instance(tmp_path) is False
    finally:
        held.close()
        quiet._lock_file = None
    assert quiet.single_instance(tmp_path) is True
    quiet._lock_file.close()
    quiet._lock_file = None


def test_a_long_pause_ends_in_a_short_catch_up(probes, monkeypatch):
    monkeypatch.setattr(quiet, "CATCH_UP_SECONDS", 0.1)
    probes["cpu"] = "CPU at 99%"
    stop = threading.Event()
    assert quiet.wait_until_idle(stop, "backups", check_every=0.02, max_defer=0.1) is True
    assert quiet.yielding("backups") is False  # the catch-up has its time...
    import time

    time.sleep(0.15)
    assert quiet.yielding("backups") is True  # ...then gives way while still busy
    probes["cpu"] = None
    assert quiet.yielding("backups") is False
    assert quiet.wait_until_idle(stop, "backups") is True
    assert quiet.yielding("backups") is False  # a normal pass is never cut short


@pytest.mark.skipif(not hasattr(quiet.ctypes, "windll"), reason="Windows probes")
def test_only_games_count_as_full_screen_busy(monkeypatch):
    shell = quiet.ctypes.windll.shell32

    def notification(state):
        def query(out):
            quiet.ctypes.cast(out, quiet.ctypes.POINTER(quiet.ctypes.c_int))[0] = state
            return 0

        return query

    monkeypatch.setattr(shell, "SHQueryUserNotificationState", notification(2))
    browser = (100, r"C:\Program Files\Zen Browser\zen.exe")
    game = (200, r"D:\SteamLibrary\steamapps\common\Some Game\game.exe")
    loads = {100: 8.0, 300: 85.0}
    monkeypatch.setattr(quiet, "_gpu_by_process", lambda: loads)

    monkeypatch.setattr(quiet, "_fullscreen_window", lambda: browser)
    assert quiet._game() is None  # full-screen browsing or video is not busy
    monkeypatch.setattr(quiet, "_fullscreen_window", lambda: game)
    assert quiet._game() == "a game is running (game.exe)"
    monkeypatch.setattr(quiet, "_fullscreen_window", lambda: (300, r"C:\Tools\viewer.exe"))
    assert "3D app" in quiet._game()  # unknown, but the 3D engine is busy
    monkeypatch.setattr(quiet, "_fullscreen_window", lambda: None)
    assert quiet._game() is None
    monkeypatch.setattr(shell, "SHQueryUserNotificationState", notification(3))
    assert quiet._game() == "a full-screen game is running"  # exclusive full-screen 3D


@pytest.mark.skipif(sys.platform != "win32", reason="Windows priority classes")
def test_background_mode_keeps_below_normal_priority_and_very_low_io():
    """Background mode resets the priority class to Normal; below-normal must survive it.

    Runs in its own process: the CPU cap's job object would otherwise hold this one.
    """
    probe = (
        "import ctypes\n"
        "from ccsweb import quiet\n"
        "applied = quiet.lower_priority()\n"
        "k = ctypes.windll.kernel32\n"
        "k.GetCurrentProcess.restype = ctypes.c_void_p\n"
        "me = ctypes.c_void_p(k.GetCurrentProcess())\n"
        "io = ctypes.c_ulong()\n"
        "ctypes.windll.ntdll.NtQueryInformationProcess(me, 33, ctypes.byref(io), 4, None)\n"
        "print(hex(k.GetPriorityClass(me)), io.value, '|'.join(applied))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, check=True, timeout=60
    ).stdout.split(maxsplit=2)
    assert out[0] == "0x4000"  # BELOW_NORMAL_PRIORITY_CLASS, not NORMAL (0x20)
    assert out[1] == "0"  # IoPriorityVeryLow
    assert "below-normal priority" in out[2] and "low I/O priority" in out[2]
