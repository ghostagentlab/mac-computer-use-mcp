"""Natural mouse movement.

Instead of teleporting, the pointer follows a gentle curve and speeds up then
slows down, the way a hand moves. That makes runs easy to follow on screen,
looks right in demos and recordings, and gives apps that track the pointer
(hover menus, drag targets) the in-between positions they expect.

Like a hand, a click also lands a few points from the exact centre of its target
(set MAC_CU_SCATTER=0 for pixel-exact clicks), pauses briefly before pressing, and
holds the button down for a moment instead of an instant click.
"""
from __future__ import annotations

import math
import random
import time

import pyautogui
import Quartz

from . import control

# Slamming the pointer into a screen corner stops the server's next action.
pyautogui.FAILSAFE = True
# pyautogui sleeps 0.1 s after every call by default; we time movement ourselves.
pyautogui.PAUSE = 0
# pyautogui waits 10 ms inside each macOS move; at background priority macOS
# stretches that a lot. 1 ms is still enough for the event to register.
pyautogui.DARWIN_CATCH_UP_TIME = 0.001

# motion style -> (minimum seconds for a move, seconds per 1000 points travelled)
# "slow" is slow enough to watch every move comfortably.
MOTION = {
    "instant": None,
    "natural": (0.15, 0.35),
    "slow": (2.2, 2.5),
}
DEFAULT_MOTION = "natural"
# Pauses (pre-click wait, typing gaps) scale with the motion style.
TIME_SCALE = {"instant": 0.0, "natural": 0.33, "slow": 1.0}

DEFAULT_SCATTER = 5.0  # typical landing distance from the target centre, in points
_STEP_SECONDS = 0.008  # one pointer update roughly every 8 ms (~120 Hz)
_EDGE_MARGIN = 3       # keep the in-between path off the edges (and corners)

_BUTTONS = {
    # button -> (down event, dragged event, up event, Quartz button number)
    "left": (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseDragged,
             Quartz.kCGEventLeftMouseUp, Quartz.kCGMouseButtonLeft),
    "right": (Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseDragged,
              Quartz.kCGEventRightMouseUp, Quartz.kCGMouseButtonRight),
    "middle": (Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseDragged,
               Quartz.kCGEventOtherMouseUp, Quartz.kCGMouseButtonCenter),
}


def precise_sleep(seconds: float) -> None:
    """Sleep accurately for short waits.

    A background-priority process (as an MCP server often is) gets its
    time.sleep() stretched by macOS timer coalescing: 8 ms can become 80 ms.
    So sleep for most of the wait and spin for the last couple of milliseconds.
    """
    deadline = time.perf_counter() + seconds
    if seconds > 0.004:
        time.sleep(seconds - 0.003)
    while time.perf_counter() < deadline:
        pass


def bezier(p0, p1, p2, p3, t: float) -> tuple[float, float]:
    """Point on a cubic Bezier curve at t in [0, 1]."""
    u = 1 - t
    x = u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0]
    y = u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1]
    return x, y


def ease(t: float) -> float:
    """Smoothstep: slow start, fast middle, slow finish."""
    return t * t * (3 - 2 * t)


def scatter(x: int, y: int, sigma: float, screen_w: int, screen_h: int,
            rng: random.Random | None = None) -> tuple[int, int]:
    """A landing point near (x, y): usually within `sigma` points, never more than
    2.4 x sigma away, and always on screen. sigma 0 = exactly (x, y)."""
    if sigma <= 0:
        return x, y
    rng = rng or random.Random()
    cap = max(1, round(sigma * 2.4))

    def off():
        return max(-cap, min(cap, round(rng.gauss(0, sigma))))

    return (min(max(x + off(), 0), screen_w - 1), min(max(y + off(), 0), screen_h - 1))


def plan_path(start, end, screen_w: int, screen_h: int, motion: str = DEFAULT_MOTION,
              rng: random.Random | None = None) -> list[tuple[int, int]]:
    """Points the pointer passes through from start to end (end included, exact).

    In-between points are kept a few points inside the screen so the path can
    never touch a corner and trip the stop switch by accident.
    """
    end = (int(end[0]), int(end[1]))
    profile = MOTION.get(motion)
    if profile is None:
        return [end]
    rng = rng or random.Random()
    min_s, per_1000 = profile
    dist = math.dist(start, end)
    if dist < 2:
        return [end]
    duration = max(min_s, dist / 1000 * per_1000)
    steps = max(8, int(duration / _STEP_SECONDS))

    # Two control points pull the path into a gentle curve. Longer moves bend
    # a bit more, but never wildly.
    bend = min(120.0, max(10.0, dist * 0.15))
    c1 = (start[0] + (end[0] - start[0]) * 0.3 + rng.uniform(-bend, bend),
          start[1] + (end[1] - start[1]) * 0.3 + rng.uniform(-bend, bend))
    c2 = (start[0] + (end[0] - start[0]) * 0.7 + rng.uniform(-bend, bend),
          start[1] + (end[1] - start[1]) * 0.7 + rng.uniform(-bend, bend))

    lo_x, hi_x = _EDGE_MARGIN, screen_w - 1 - _EDGE_MARGIN
    lo_y, hi_y = _EDGE_MARGIN, screen_h - 1 - _EDGE_MARGIN
    path = []
    for i in range(1, steps):
        x, y = bezier(start, c1, c2, end, ease(i / steps))
        path.append((int(min(max(x, lo_x), hi_x)), int(min(max(y, lo_y), hi_y))))
    path.append(end)
    return path


def _step_pause() -> None:
    # A little irregular, like a hand, rather than a metronome.
    precise_sleep(_STEP_SECONDS * random.uniform(0.85, 1.15))


def _off_corner(x: int, y: int, w: int, h: int) -> tuple[int, int]:
    # Parking exactly on a corner pixel would trip the stop switch on the next
    # action, so aim one point in from the corner instead.
    if x in (0, w - 1) and y in (0, h - 1):
        return min(max(x, 1), w - 2), min(max(y, 1), h - 2)
    return x, y


def move_to(x: int, y: int, motion: str = DEFAULT_MOTION, sigma: float = 0) -> tuple[int, int]:
    """Move the pointer to about (x, y) in screen points. Returns where it landed."""
    w, h = pyautogui.size()
    if motion != "instant":
        x, y = scatter(x, y, sigma, w, h)
    x, y = _off_corner(x, y, w, h)
    path = plan_path(pyautogui.position(), (x, y), w, h, motion)
    for px, py in path[:-1]:
        control.check()
        pyautogui.moveTo(px, py)
        _step_pause()
    control.check()
    pyautogui.moveTo(*path[-1])
    return path[-1]


def _post(kind, x, y, button_no) -> None:
    ev = Quartz.CGEventCreateMouseEvent(None, kind, (x, y), button_no)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def release_buttons() -> None:
    """Let go of every mouse button (used when an action is cut short)."""
    x, y = pyautogui.position()
    for _down, _drag, up, no in _BUTTONS.values():
        _post(up, x, y, no)


def click(x: int, y: int, button: str = "left", count: int = 1,
          motion: str = DEFAULT_MOTION, sigma: float = 0) -> tuple[int, int]:
    """Move to about (x, y) and click `count` times (1, 2 or 3). Returns the landing point."""
    if count not in (1, 2, 3):
        raise ValueError("count must be 1, 2 or 3")
    lx, ly = move_to(x, y, motion, sigma)
    scale = TIME_SCALE.get(motion, 0)
    if scale:
        precise_sleep(random.uniform(0.05, 0.18) * scale)  # brief pause before pressing
    control.check()
    if count == 1 and scale:
        down, _drag, up, no = _BUTTONS[button]
        _post(down, lx, ly, no)
        precise_sleep(random.uniform(0.06, 0.12))  # a real press lasts a moment
        _post(up, lx, ly, no)
    elif count == 1:
        pyautogui.click(lx, ly, button=button)
    elif count == 2:
        pyautogui.doubleClick(lx, ly, button=button)
    else:
        pyautogui.tripleClick(lx, ly, button=button)
    return lx, ly


def drag(x1: int, y1: int, x2: int, y2: int, button: str = "left",
         motion: str = DEFAULT_MOTION, sigma: float = 0) -> None:
    """Press `button` at (x1, y1), move to (x2, y2), release.

    While a button is down, macOS apps expect "dragged" events rather than plain
    moves, so we post those ourselves. The start gets only a tiny scatter so the
    drag still grabs its handle; the end is exact.
    """
    down, dragged, up, no = _BUTTONS[button]
    x1, y1 = move_to(x1, y1, motion, min(sigma, 2))
    w, h = pyautogui.size()
    # Even "instant" drags need a few in-between points, or apps don't see a drag.
    path = plan_path((x1, y1), (x2, y2), w, h, motion if motion != "instant" else "natural")
    last = (x1, y1)
    _post(down, *last, no)
    try:
        precise_sleep(0.08)  # many apps wait a moment before treating it as a drag
        for last in path:
            control.check()
            _post(dragged, *last, no)
            _step_pause()
        precise_sleep(0.05)
    finally:
        # Always let go of the button, even when stopped halfway.
        _post(up, *last, no)


def hold(x: int, y: int, seconds: float, button: str = "left",
         motion: str = DEFAULT_MOTION) -> None:
    """Press and hold `button` at exactly (x, y) for `seconds`, without moving."""
    down, _drag, up, no = _BUTTONS[button]
    x, y = move_to(x, y, motion)  # no scatter: a small target must stay under the pointer
    _post(down, x, y, no)
    try:
        control.sleep(seconds)
    finally:
        _post(up, x, y, no)


def scroll_amounts(direction: str, amount: int) -> tuple[int, int]:
    """(vertical, horizontal) wheel lines. Up and left are positive, as on macOS."""
    if amount < 1:
        raise ValueError("amount must be at least 1")
    return {
        "up": (amount, 0), "down": (-amount, 0),
        "left": (0, amount), "right": (0, -amount),
    }[direction]


def scroll(x: int, y: int, direction: str, amount: int = 3,
           motion: str = DEFAULT_MOTION) -> None:
    """Move to (x, y), then scroll `amount` lines in `direction`."""
    move_to(x, y, motion)
    dy, dx = scroll_amounts(direction, amount)
    step_y = (dy > 0) - (dy < 0)
    step_x = (dx > 0) - (dx < 0)
    # One line per event, spaced out, so apps animate it like a real wheel.
    for _ in range(max(abs(dy), abs(dx))):
        control.check()
        ev = Quartz.CGEventCreateScrollWheelEvent(
            None, Quartz.kCGScrollEventUnitLine, 2, step_y, step_x)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)
        precise_sleep(0.03)
