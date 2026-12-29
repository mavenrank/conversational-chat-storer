"""Background work steps aside while the machine is in use."""

from __future__ import annotations

import threading

import pytest

from ccsweb import quiet


@pytest.fixture
def probes(monkeypatch):
    """Pausing switched on (the suite turns it off) with fake probes."""
    monkeypatch.delenv("CCSWEB_NEVER_PAUSE", raising=False)
    monkeypatch.setattr(quiet, "_cache", (0.0, None))
    state = {"fullscreen": None, "cpu": None, "gpu": None, "battery": None}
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
    probes["fullscreen"] = "a full-screen app"
    monkeypatch.setenv("CCSWEB_NEVER_PAUSE", "1")
    assert quiet.busy() is None


def test_answers_are_cached_between_checks(probes, monkeypatch):
    monkeypatch.setattr(quiet, "_CACHE_SECONDS", 60.0)
    assert quiet.busy() is None
    probes["cpu"] = "CPU at 80%"
    assert quiet.busy() is None  # still the cached answer


def test_waiting_resumes_once_the_machine_is_free(probes):
    probes["fullscreen"] = "a full-screen app"
    stop = threading.Event()
    timer = threading.Timer(0.2, lambda: probes.update(fullscreen=None))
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
