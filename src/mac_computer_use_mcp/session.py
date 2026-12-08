"""One AI at a time, a log of every run, and a watchdog.

A "turn" starts with the first screen action and ends after the AI has been idle
for a while. During a turn:

- **Queue.** The screen is locked (a kernel file lock, so a crashed server can
  never leave it locked). A second AI app using this server waits for the turn
  to end, and gives up with a clear message after a while.
- **Run log.** Every action is written to
  ~/.mac-computer-use/runs/<time>/actions.jsonl. With MAC_CU_SAVE_SCREENSHOTS=1
  the screenshots are saved there too.

The **watchdog** cancels any single action that runs far past its time limit
and lets go of held mouse buttons and keys.
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import threading
import time
from pathlib import Path

from . import control

log = logging.getLogger("mac_computer_use_mcp")


def home() -> Path:
    return Path(os.environ.get("MAC_CU_HOME", "~/.mac-computer-use")).expanduser()


class ScreenBusy(Exception):
    """Another AI kept the screen for longer than we were willing to wait."""


class Session:
    def __init__(self, idle_release: float = 30.0, queue_wait: float = 60.0,
                 save_screenshots: bool = False, on_start=None, on_end=None):
        self.idle_release = idle_release
        self.queue_wait = queue_wait
        self.save_screenshots = save_screenshots
        self.lock_path = home() / "locks" / "mac.lock"
        self.on_start = on_start or (lambda: None)
        self.on_end = on_end or (lambda: None)
        self.run_dir: Path | None = None
        self.step = 0
        self._fd: int | None = None
        self._last = 0.0
        self._busy = 0
        self._mu = threading.RLock()
        self._idle_thread: threading.Thread | None = None

    # --- the turn -----------------------------------------------------------
    def holder(self) -> str:
        try:
            info = json.loads(self.lock_path.read_text() or "{}")
        except (OSError, ValueError):
            return "another AI"
        since = time.strftime("%H:%M:%S", time.localtime(info.get("since", 0)))
        return f"another AI app (process {info.get('pid', '?')}, since {since})"

    def _try_lock(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return False
        os.ftruncate(fd, 0)
        os.write(fd, json.dumps({"pid": os.getpid(), "since": time.time()}).encode())
        self._fd = fd
        return True

    def take(self) -> None:
        """Start (or continue) this server's turn on the screen. Waits if busy."""
        with self._mu:
            self._last = time.monotonic()
            if self._fd is not None:
                return
            t0 = time.monotonic()
            while not self._try_lock():
                if time.monotonic() - t0 >= self.queue_wait:
                    raise ScreenBusy(
                        f"The screen is being used by {self.holder()}. Waited "
                        f"{self.queue_wait:.0f}s; try again in a minute.")
                control.sleep(0.5)
            self.run_dir = home() / "runs" / (time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}")
            self.run_dir.mkdir(parents=True, exist_ok=True)
            self.step = 0
            self.record({"event": "start", "pid": os.getpid()})
            log.info("turn started; run log %s", self.run_dir)
            try:
                self.on_start()
            except Exception as e:  # a helper failing must not block the AI
                log.warning("turn start helper failed: %s", e)
            if self._idle_thread is None or not self._idle_thread.is_alive():
                self._idle_thread = threading.Thread(target=self._idle_loop, daemon=True)
                self._idle_thread.start()

    def end(self) -> None:
        """End the turn: put things back and unlock the screen."""
        with self._mu:
            if self._fd is None:
                return
            try:
                self.on_end()
            except Exception as e:
                log.warning("turn end helper failed: %s", e)
            self.record({"event": "end", "steps": self.step})
            fcntl.flock(self._fd, fcntl.LOCK_UN)
            os.close(self._fd)
            self._fd = None
            log.info("turn ended after %d steps", self.step)
            self.run_dir = None

    def _idle_loop(self) -> None:
        while True:
            time.sleep(1.0)
            with self._mu:
                if self._fd is None:
                    return
                if not self._busy and time.monotonic() - self._last > self.idle_release:
                    self.end()
                    return

    @contextlib.contextmanager
    def action(self):
        """Mark an action as running, so the turn can't time out under it."""
        with self._mu:
            self._busy += 1
            self.step += 1
        try:
            yield self.step
        finally:
            with self._mu:
                self._busy -= 1
                self._last = time.monotonic()

    # --- run log --------------------------------------------------------------
    def record(self, rec: dict) -> None:
        if not self.run_dir:
            return
        rec = {"ts": round(time.time(), 3), "step": self.step, **rec}
        try:
            with (self.run_dir / "actions.jsonl").open("a") as f:
                f.write(json.dumps(rec) + "\n")
        except OSError as e:
            log.warning("could not write the run log: %s", e)

    def save_screenshot(self, png: bytes, name: str) -> None:
        if self.save_screenshots and self.run_dir:
            try:
                (self.run_dir / f"{self.step:03d}-{name}.png").write_bytes(png)
            except OSError as e:
                log.warning("could not save screenshot: %s", e)


class Watchdog:
    """Cancels an action that runs far past its time limit."""

    def __init__(self, on_timeout):
        self.on_timeout = on_timeout
        self._deadline: float | None = None
        self._mu = threading.Lock()
        threading.Thread(target=self._loop, daemon=True).start()

    @contextlib.contextmanager
    def limit(self, seconds: float):
        control.TIMED_OUT.clear()
        with self._mu:
            self._deadline = time.monotonic() + seconds
        try:
            yield
        finally:
            with self._mu:
                self._deadline = None

    def _loop(self) -> None:
        while True:
            time.sleep(0.5)
            with self._mu:
                late = self._deadline is not None and time.monotonic() > self._deadline
                if late:
                    self._deadline = None
            if late:
                log.warning("watchdog: action ran past its limit; cancelling it")
                control.TIMED_OUT.set()
                try:
                    self.on_timeout()
                except Exception as e:
                    log.warning("watchdog cleanup failed: %s", e)
