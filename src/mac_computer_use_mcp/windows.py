"""Window helpers for the front app, via System Events (AppleScript).

- The server only sees the main display, so a window on another monitor is
  invisible to the AI. Screenshots tell the AI when the front window is
  elsewhere; if its task needs that window, it calls `bring_window`, which moves
  it onto the main display (shrunk to fit if needed). It goes back where it was
  when the AI calls `done` or its turn ends. Nothing moves unless the AI asks.
- pull_into_window: a click that lands in the thin drop-shadow band just outside
  the front window would hit whatever is behind it; pull it inside instead
  (MAC_CU_AIM_ASSIST=1).

These need the host app to be allowed to control "System Events" (macOS asks
once). If that's refused they quietly do nothing.
"""
from __future__ import annotations

import logging
import subprocess

import pyautogui

log = logging.getLogger("mac_computer_use_mcp")

MENU_BAR = 25           # leave room for the menu bar when placing a window
INSET_TOP_LEFT = 22     # traffic lights sit ~18-26 points in from the top-left
INSET_EDGE = 10         # shallow on the right/bottom so scrollbars stay reachable
NEAR = 24               # how far outside a window still counts as "its shadow"

Frame = tuple[int, int, int, int]  # x, y, w, h in screen points (top-left origin)

_FRONT_SCRIPT = '''tell application "System Events"
  set p to first application process whose frontmost is true
  if (count of windows of p) is 0 then return ""
  set w to window 1 of p
  set pos to position of w
  set sz to size of w
  return (name of p) & "|" & (name of w as text) & "|" & (item 1 of pos as text) & "," & (item 2 of pos as text) & "," & (item 1 of sz as text) & "," & (item 2 of sz as text)
end tell'''


def _osascript(script: str, timeout: float = 3) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["osascript", "-e", script], capture_output=True,
                              text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def front_window() -> tuple[str, str, Frame] | None:
    """(app name, window title, frame) of the front app's front window, or None."""
    r = _osascript(_FRONT_SCRIPT, timeout=2)
    if not r or r.returncode != 0:
        return None
    out = (r.stdout or "").strip()
    try:
        proc, rest = out.split("|", 1)
        title, frame = rest.rsplit("|", 1)  # titles may contain '|'
        vals = tuple(int(float(v)) for v in frame.split(","))
    except ValueError:
        return None
    return (proc, title, vals) if len(vals) == 4 else None


def _quote(s) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


def set_frame(proc: str, title: str, frame: Frame, match_title: bool) -> bool:
    x, y, w, h = (int(v) for v in frame)
    target = (f"(first window of p whose name is {_quote(title)})" if match_title
              else "window 1 of p")
    # Position, then size, then position again: moving across displays can clamp
    # the size to the old display, and resizing can nudge the origin.
    script = "\n".join([
        'tell application "System Events"',
        f"  set p to application process {_quote(proc)}",
        f"  set w to {target}",
        f"  set position of w to {{{x}, {y}}}",
        f"  set size of w to {{{w}, {h}}}",
        f"  set position of w to {{{x}, {y}}}",
        "end tell",
    ])
    r = _osascript(script)
    return bool(r and r.returncode == 0)


def fit_on_main(frame: Frame, screen_w: int, screen_h: int) -> Frame | None:
    """Where to put a window so it's on the main display, or None if it already is."""
    x, y, w, h = frame
    cx, cy = x + w / 2, y + h / 2
    if 0 <= cx < screen_w and 0 <= cy < screen_h:
        return None
    nw = min(w, screen_w)
    nh = min(h, screen_h - MENU_BAR)
    return (max(0, (screen_w - nw) // 2), MENU_BAR, nw, nh)


def pull_into_window(x: int, y: int, win: Frame | None) -> tuple[int, int]:
    """If (x, y) is in the drop-shadow band just outside `win`, pull it inside.

    Points far from the window (menu bar, Dock, other windows) are unchanged.
    """
    if not win:
        return x, y
    wx, wy, ww, wh = win
    if not (wx - NEAR <= x <= wx + ww + NEAR and wy - NEAR <= y <= wy + wh + NEAR):
        return x, y
    left, top = wx + INSET_TOP_LEFT, wy + INSET_TOP_LEFT
    right, bottom = wx + ww - INSET_EDGE, wy + wh - INSET_EDGE
    if right < left or bottom < top:
        return x, y
    return min(max(x, left), right), min(max(y, top), bottom)


class WindowKeeper:
    """Moves a front window onto the main display when asked, and back later."""

    def __init__(self):
        self._moved: dict[tuple[str, str], Frame] = {}

    def off_main_note(self) -> str | None:
        """A note for the AI if the front window is on another display, else None."""
        info = front_window()
        if not info:
            return None
        proc, _title, frame = info
        w, h = pyautogui.size()
        if fit_on_main(frame, w, h) is None:
            return None
        return (f"The front window ({proc}) is on another monitor, so it is not in this "
                "screenshot. If your task needs it, call `bring_window`; otherwise ignore it.")

    def bring_to_main(self) -> str:
        """Move the front window onto the main display. Returns what happened."""
        info = front_window()
        if not info:
            return "There is no front window to move."
        proc, title, frame = info
        w, h = pyautogui.size()
        target = fit_on_main(frame, w, h)
        if target is None:
            return f"The {proc} window is already on the main display."
        if not set_frame(proc, title, target, match_title=False):
            log.warning("%r window is off the main display and could not be moved", proc)
            return (f"The {proc} window could not be moved (it may be full screen, or this "
                    "app isn't allowed to control System Events).")
        self._moved.setdefault((proc, title), frame)
        log.info("moved %r window onto the main display (was %s)", proc, frame)
        return (f"Moved the {proc} window onto the main display. It goes back when you "
                "call `done`. Take a screenshot to see it.")

    def restore(self) -> None:
        """Put every moved window back where it was."""
        for (proc, title), frame in self._moved.items():
            set_frame(proc, title, frame, match_title=bool(title))
            log.info("put %r window back at %s", proc, frame)
        self._moved = {}

    def park_pointer(self) -> None:
        """Bring the pointer onto the main display (pop-ups open where it is)."""
        w, h = pyautogui.size()
        x, y = pyautogui.position()
        if not (0 <= x < w and 0 <= y < h):
            pyautogui.moveTo(w // 2, h // 2)
