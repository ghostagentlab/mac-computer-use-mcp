"""Switches that halt a running action.

- STOPPED: the user pressed Stop on the badge or moved the pointer into a screen
  corner. Running movements and typing halt at their next step, and new actions
  are refused until the AI calls `resume` because the user told it to carry on.
- TIMED_OUT: the watchdog cancelled an action that ran far too long. Only that
  action is cancelled; the next one runs normally.
"""
import threading

STOPPED = threading.Event()
TIMED_OUT = threading.Event()

STOPPED_MESSAGE = (
    "The user pressed Stop, so control of the Mac is paused. Do not try again on your "
    "own. Tell the user you've stopped and ask what they want. Only if the user tells "
    "you to continue, call `resume` with their words, then carry on.")

TIMED_OUT_MESSAGE = (
    "The action took far too long and was cancelled by the watchdog; any held mouse "
    "buttons and keys were released. Take a screenshot to see the current state.")


class Stopped(Exception):
    """Raised inside an action when the user has pressed Stop."""


class TimedOut(Exception):
    """Raised inside an action the watchdog has cancelled."""


def check() -> None:
    """Call between steps of a long action; raises if it must halt."""
    if STOPPED.is_set():
        raise Stopped()
    if TIMED_OUT.is_set():
        raise TimedOut()


def sleep(seconds: float, step: float = 0.05) -> None:
    """Sleep in small slices, halting early on Stop or a watchdog timeout."""
    import time
    end = time.monotonic() + seconds
    while True:
        check()
        left = end - time.monotonic()
        if left <= 0:
            return
        time.sleep(min(step, left))
