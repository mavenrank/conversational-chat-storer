"""Stay out of the owner's way: busy detection, low process priority, one instance.

CCS is a background helper. It must never be what makes a game stutter or a build
slow down, so:

* :func:`busy` says whether the machine is in use for something heavier than CCS:
  a full-screen app or game, CPU or GPU above a threshold, or a battery that is
  nearly empty and not charging. Background work (backups, catching up from other
  machines, search indexing, pricing) waits in :func:`wait_until_idle` and catches
  up afterwards. Being on battery alone is never a reason to pause: some machines
  in the fleet always are.
* :func:`lower_priority` runs the whole process at low CPU and I/O priority, with
  EcoQoS and a hard CPU cap on Windows, ``nice`` and throttled I/O on macOS.
* :func:`single_instance` keeps a second server from starting on the same data.
* :data:`heavy` serialises the heavy jobs, so two never overlap.

Thresholds come from the environment: ``CCSWEB_BUSY_CPU`` (percent, default 50),
``CCSWEB_BUSY_GPU`` (50), ``CCSWEB_BUSY_BATTERY`` (20), and ``CCSWEB_NEVER_PAUSE=1``
turns pausing off (tests, or a machine that only ever runs CCS).
"""

from __future__ import annotations

import ctypes
import logging
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)

#: Held by whichever heavy job runs; the others wait their turn.
heavy = threading.Lock()

_CACHE_SECONDS = 15.0
_cache: tuple[float, str | None] = (0.0, None)
_cache_lock = threading.Lock()
#: What each paused job is waiting for, so each pause is logged once.
_paused: dict[str, str] = {}


def _threshold(name: str, default: float) -> float:
    try:
        return float(os.environ.get(f"CCSWEB_BUSY_{name}", default))
    except ValueError:
        return default


def busy() -> str | None:
    """Why background work should wait now, or ``None`` when the machine is free."""
    global _cache
    if os.environ.get("CCSWEB_NEVER_PAUSE") == "1":
        return None
    now = time.monotonic()
    with _cache_lock:
        if now - _cache[0] < _CACHE_SECONDS:
            return _cache[1]
    reason = _check()
    with _cache_lock:
        _cache = (now, reason)
    return reason


def _check() -> str | None:
    checks: list[Callable[[], str | None]] = [_fullscreen, _cpu, _gpu, _battery]
    for check in checks:
        try:
            reason = check()
        except Exception:  # noqa: BLE001 - a probe that fails must never stop CCS
            reason = None
        if reason:
            return reason
    return None


def wait_until_idle(stop: threading.Event, what: str, check_every: float = 60.0) -> bool:
    """Block while the machine is busy; ``False`` if ``stop`` was set meanwhile."""
    reason = busy()
    if reason is None:
        return not stop.is_set()
    if _paused.get(what) != reason:
        logger.info("Pausing %s: %s", what, reason)
        _paused[what] = reason
    while reason is not None:
        if stop.wait(check_every):
            return False
        reason = busy()
    logger.info("Resuming %s", what)
    _paused.pop(what, None)
    return not stop.is_set()


# --- probes ---------------------------------------------------------------------------------

_last_cpu: tuple[int, int] | None = None


def _cpu() -> str | None:
    limit = _threshold("CPU", 50)
    if sys.platform == "win32":
        global _last_cpu

        class FT(ctypes.Structure):
            _fields_ = [("lo", ctypes.c_uint32), ("hi", ctypes.c_uint32)]

        def read() -> tuple[int, int]:
            idle, kernel, user = FT(), FT(), FT()
            ctypes.windll.kernel32.GetSystemTimes(
                ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
            )

            def v(t: FT) -> int:
                return t.hi << 32 | t.lo

            return v(idle), v(kernel) + v(user)  # kernel time includes idle time

        first = _last_cpu or read()
        if _last_cpu is None:
            time.sleep(1.0)
        second = read()
        _last_cpu = second
        total = second[1] - first[1]
        if total <= 0:
            return None
        used = 100.0 * (1 - (second[0] - first[0]) / total)
    elif hasattr(os, "getloadavg"):
        used = 100.0 * os.getloadavg()[0] / (os.cpu_count() or 1)
    else:
        return None
    return f"CPU at {used:.0f}%" if used > limit else None


def _fullscreen() -> str | None:
    if sys.platform != "win32":
        return None  # macOS has no cheap public check; CPU and GPU cover games there
    state = ctypes.c_int(0)
    if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
        return None
    names = {
        2: "a full-screen app",
        3: "a full-screen game",
        4: "presentation mode",
        7: "a full-screen app",
    }
    return f"{names[state.value]} is running" if state.value in names else None


def _battery() -> str | None:
    limit = _threshold("BATTERY", 20)
    if sys.platform == "win32":

        class Power(ctypes.Structure):
            _fields_ = [
                ("ac", ctypes.c_ubyte),
                ("flag", ctypes.c_ubyte),
                ("percent", ctypes.c_ubyte),
                ("saver", ctypes.c_ubyte),
                ("life", ctypes.c_uint32),
                ("full", ctypes.c_uint32),
            ]

        power = Power()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(power)):
            return None
        charging = power.ac == 1 or bool(power.flag & 8)
        if power.percent == 255 or charging:
            return None
        percent = power.percent
    elif sys.platform == "darwin":
        out = subprocess.run(
            ["pmset", "-g", "batt"], capture_output=True, text=True, timeout=3
        ).stdout
        match = re.search(r"(\d+)%;\s*([a-z ]+)", out)
        if not match or "discharging" not in match.group(2):
            return None
        percent = int(match.group(1))
    else:
        return None
    return f"battery at {percent}% and not charging" if percent < limit else None


_gpu_query = None


def _gpu() -> str | None:
    limit = _threshold("GPU", 50)
    used = _gpu_windows() if sys.platform == "win32" else _gpu_mac()
    return f"GPU at {used:.0f}%" if used is not None and used > limit else None


def _gpu_mac() -> float | None:
    if sys.platform != "darwin":
        return None
    out = subprocess.run(
        ["ioreg", "-r", "-d", "1", "-c", "IOAccelerator"], capture_output=True, text=True, timeout=3
    ).stdout
    values = [int(v) for v in re.findall(r'"Device Utilization %"=(\d+)', out)]
    return float(max(values)) if values else None


def _gpu_windows() -> float | None:
    """Busiest GPU's 3D engine load, from the same counter Task Manager shows."""
    global _gpu_query
    pdh = ctypes.windll.pdh
    if _gpu_query is None:
        query, counter = ctypes.c_void_p(), ctypes.c_void_p()
        if pdh.PdhOpenQueryW(None, None, ctypes.byref(query)) != 0:
            _gpu_query = False
            return None
        path = r"\GPU Engine(*engtype_3D)\Utilization Percentage"
        if pdh.PdhAddEnglishCounterW(query, path, None, ctypes.byref(counter)) != 0:
            _gpu_query = False
            return None
        pdh.PdhCollectQueryData(query)
        time.sleep(1.0)
        _gpu_query = (query, counter)
    if _gpu_query is False:
        return None
    query, counter = _gpu_query
    if pdh.PdhCollectQueryData(query) != 0:
        return None

    class Value(ctypes.Structure):
        _fields_ = [
            ("status", ctypes.c_uint32),
            ("pad", ctypes.c_uint32),
            ("value", ctypes.c_double),
        ]

    class Item(ctypes.Structure):
        _fields_ = [("name", ctypes.c_wchar_p), ("value", Value)]

    size, count = ctypes.c_uint32(0), ctypes.c_uint32(0)
    PDH_FMT_DOUBLE = 0x00000200
    pdh.PdhGetFormattedCounterArrayW(
        counter, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), None
    )
    if not size.value:
        return 0.0
    buffer = ctypes.create_string_buffer(size.value)
    if (
        pdh.PdhGetFormattedCounterArrayW(
            counter, PDH_FMT_DOUBLE, ctypes.byref(size), ctypes.byref(count), buffer
        )
        != 0
    ):
        return None
    items = ctypes.cast(buffer, ctypes.POINTER(Item))
    per_gpu: dict[str, float] = {}
    for i in range(count.value):
        name = items[i].name or ""
        gpu = re.search(r"luid_(0x[0-9a-fA-F]+_0x[0-9a-fA-F]+)", name)
        key = gpu.group(1) if gpu else name
        per_gpu[key] = per_gpu.get(key, 0.0) + max(0.0, items[i].value.value)
    return max(per_gpu.values()) if per_gpu else 0.0


# --- process caps ---------------------------------------------------------------------------

_job = None  # the Windows job object must stay open for its cap to hold


def lower_priority(cpu_cap_percent: int = 10) -> list[str]:
    """Run this process in the background; returns what was applied (for the log)."""
    applied: list[str] = []
    if sys.platform == "win32":
        applied += _lower_windows(cpu_cap_percent)
    else:
        try:
            current = os.nice(0)
            if current < 10:
                os.nice(10 - current)
            applied.append(f"nice {os.nice(0)}")
        except OSError:
            pass
        if sys.platform == "darwin":
            try:
                libc = ctypes.CDLL("libc.dylib")
                # IOPOL_TYPE_DISK, IOPOL_SCOPE_PROCESS, IOPOL_THROTTLE
                if libc.setiopolicy_np(0, 0, 3) == 0:
                    applied.append("throttled disk I/O")
            except OSError:
                pass
    return applied


def _lower_windows(cpu_cap_percent: int) -> list[str]:
    global _job
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    me = ctypes.c_void_p(k32.GetCurrentProcess())
    applied: list[str] = []
    BELOW_NORMAL, BACKGROUND_BEGIN = 0x00004000, 0x00100000
    if k32.SetPriorityClass(me, BELOW_NORMAL):
        applied.append("below-normal priority")
    # Background mode: very low I/O and memory priority for the whole process.
    if k32.SetPriorityClass(me, BACKGROUND_BEGIN):
        applied.append("low I/O priority")

    class Throttle(ctypes.Structure):
        _fields_ = [
            ("version", ctypes.c_uint32),
            ("mask", ctypes.c_uint32),
            ("state", ctypes.c_uint32),
        ]

    # ProcessPowerThrottling = 4; EXECUTION_SPEED = 1: EcoQoS (efficiency cores, low clocks).
    eco = Throttle(1, 1, 1)
    if k32.SetProcessInformation(me, 4, ctypes.byref(eco), ctypes.sizeof(eco)):
        applied.append("EcoQoS")

    class CpuRate(ctypes.Structure):
        _fields_ = [("flags", ctypes.c_uint32), ("rate", ctypes.c_uint32)]

    k32.CreateJobObjectW.restype = ctypes.c_void_p
    job = k32.CreateJobObjectW(None, None)
    if job:
        # JobObjectCpuRateControlInformation = 15; ENABLE | HARD_CAP; rate in 1/100 percent.
        rate = CpuRate(0x1 | 0x4, max(1, min(100, cpu_cap_percent)) * 100)
        if k32.SetInformationJobObject(
            ctypes.c_void_p(job), 15, ctypes.byref(rate), ctypes.sizeof(rate)
        ) and k32.AssignProcessToJobObject(ctypes.c_void_p(job), me):
            _job = job
            applied.append(f"CPU capped at {cpu_cap_percent}% of the machine")
    return applied


# --- one server per data folder --------------------------------------------------------------

_lock_file = None


def single_instance(folder: Path) -> bool:
    """Take the folder's server lock; ``False`` when another server already holds it."""
    global _lock_file
    folder.mkdir(parents=True, exist_ok=True)
    handle = open(folder / "server.lock", "a+b")  # noqa: SIM115 - held for the process lifetime
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return False
    _lock_file = handle
    return True
