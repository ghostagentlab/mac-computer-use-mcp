import json
import threading
import time

import pytest

from mac_computer_use_mcp import control, session


@pytest.fixture(autouse=True)
def tmp_home(tmp_path, monkeypatch):
    monkeypatch.setenv("MAC_CU_HOME", str(tmp_path))
    control.STOPPED.clear()
    control.TIMED_OUT.clear()
    return tmp_path


def test_turn_writes_log_then_ends_when_idle(tmp_home):
    started, ended = [], []
    s = session.Session(idle_release=0.5, on_start=lambda: started.append(1),
                        on_end=lambda: ended.append(1))
    s.take()
    with s.action():
        s.record({"tool": "click", "x": 1})
    log_lines = (s.run_dir / "actions.jsonl").read_text().splitlines()
    assert [json.loads(l).get("tool") for l in log_lines] == [None, "click"]
    assert started == [1]
    time.sleep(2.0)  # idle -> turn ends by itself
    assert ended == [1]


def test_second_ai_waits_then_gives_up(tmp_home):
    a = session.Session(idle_release=60)
    b = session.Session(idle_release=60, queue_wait=1.0)
    a.take()
    t0 = time.monotonic()
    with pytest.raises(session.ScreenBusy, match="another AI app"):
        b.take()
    assert time.monotonic() - t0 >= 1.0
    a.end()
    b.take()  # free now
    b.end()


def test_second_ai_gets_the_screen_when_first_finishes(tmp_home):
    a = session.Session(idle_release=60)
    b = session.Session(idle_release=60, queue_wait=5)
    a.take()
    threading.Timer(1.0, a.end).start()
    b.take()
    b.end()


def test_busy_action_keeps_the_turn(tmp_home):
    s = session.Session(idle_release=0.5)
    s.take()
    with s.action():
        time.sleep(1.8)
        assert s.run_dir is not None  # not ended while the action runs
    s.end()


def test_watchdog_cancels_and_cleans_up():
    cleaned = []
    w = session.Watchdog(on_timeout=lambda: cleaned.append(1))
    with pytest.raises(control.TimedOut):
        with w.limit(0.5):
            for _ in range(100):
                control.check()
                time.sleep(0.05)
    assert cleaned == [1]
    with w.limit(5):  # the next action runs normally
        control.check()


def test_ending_the_turn_runs_cleanup_once(tmp_home):
    ended = []
    s = session.Session(idle_release=60, on_end=lambda: ended.append(1))
    s.take()
    s.end()          # what `done` does
    s.end()          # a second call is harmless
    assert ended == [1] and s.run_dir is None
