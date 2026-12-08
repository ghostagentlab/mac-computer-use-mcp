"""MCP server: lets an AI app see and control the Mac's main display."""
from __future__ import annotations

import atexit
import logging
import os
import sys
import threading
from typing import Literal

import pyautogui
from mcp.server.mcpserver import Image, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import (__version__, control, indicator, keyboard, mouse, permissions, screen,
               session, windows)

# stdout carries the MCP protocol, so every log line goes to stderr.
logging.basicConfig(stream=sys.stderr, level=logging.INFO,
                    format="%(asctime)s mac-computer-use %(levelname)s %(message)s")
log = logging.getLogger("mac_computer_use_mcp")


# --- settings ---------------------------------------------------------------
def _env_flag(name: str, default: bool) -> bool:
    return os.environ.get(name, "1" if default else "0").strip().lower() not in (
        "0", "false", "no", "off", "")


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        log.warning("bad %s=%r, using %s", name, os.environ.get(name), default)
        return default


MOTION = os.environ.get("MAC_CU_MOTION", mouse.DEFAULT_MOTION)
if MOTION not in mouse.MOTION:
    log.warning("unknown MAC_CU_MOTION=%r, using %r", MOTION, mouse.DEFAULT_MOTION)
    MOTION = mouse.DEFAULT_MOTION
TIME_SCALE = mouse.TIME_SCALE[MOTION]
SCATTER = max(0.0, _env_float("MAC_CU_SCATTER", mouse.DEFAULT_SCATTER))
AIM_ASSIST = _env_flag("MAC_CU_AIM_ASSIST", False)

INSTRUCTIONS = """\
Controls this Mac's main display. Always call `screenshot` first and after each
action to see the result. Coordinates for every action are pixels in the most
recent screenshot image (not the physical screen); the server converts them.
For tiny targets, `zoom` in and then click with in_zoom=true using coordinates
from the zoomed image.
While you act, a red "AI is controlling this Mac" badge with a Stop button sits
in a top corner. It is the user's control: never click it. If the user presses
Stop (or moves the mouse into a screen corner), actions are refused until the
user tells you to continue and you call `resume`.
Only one AI can control the screen at a time; if another is busy, wait and retry.
Screenshots say when the front window is on another monitor; call `bring_window`
only if your task needs it. When you have finished the user's task, call `done`:
it puts back any moved windows and frees the screen."""

server = MCPServer("mac-computer-use", version=__version__, instructions=INSTRUCTIONS)

BADGE = indicator.Indicator(enabled=_env_flag("MAC_CU_INDICATOR", True))
KEEPER = windows.WindowKeeper()

SESSION = session.Session(
    idle_release=_env_float("MAC_CU_TURN_IDLE", 30.0),
    queue_wait=_env_float("MAC_CU_QUEUE_WAIT", 60.0),
    save_screenshots=_env_flag("MAC_CU_SAVE_SCREENSHOTS", False),
    on_start=KEEPER.park_pointer,
    on_end=KEEPER.restore)


def _release_everything() -> None:
    mouse.release_buttons()
    keyboard.release_modifiers()


WATCHDOG = session.Watchdog(on_timeout=_release_everything)
atexit.register(SESSION.end)

_last_zoom: screen.Zoom | None = None
_zoom_mu = threading.Lock()


# --- helpers ----------------------------------------------------------------
def _screen_map() -> screen.ScreenMap:
    w, h = pyautogui.size()
    return screen.ScreenMap.for_screen(w, h)


def _point(x: float, y: float, in_zoom: bool) -> tuple[int, int]:
    """Tool coordinates (screenshot pixels, or the last zoom image) -> screen points."""
    try:
        if in_zoom:
            with _zoom_mu:
                z = _last_zoom
            if z is None:
                raise ValueError("in_zoom needs a `zoom` first.")
            return z.to_screen(x, y)
        return _screen_map().to_screen(x, y)
    except ValueError as e:
        raise ToolError(str(e)) from None


def _aim(sx: int, sy: int, in_zoom: bool) -> tuple[int, int, float]:
    """Apply aim assist; return the point and how much to scatter the landing."""
    if AIM_ASSIST:
        win = windows.front_window()
        px, py = windows.pull_into_window(sx, sy, win[2] if win else None)
        if (px, py) != (sx, sy):
            log.info("aim assist pulled (%d, %d) inside the window -> (%d, %d)", sx, sy, px, py)
            return px, py, 0.0
    # Clicks aimed from a zoom are deliberate and precise: no scatter.
    return sx, sy, 0.0 if in_zoom else SCATTER


def _take_turn() -> None:
    try:
        SESSION.take()
    except session.ScreenBusy as e:
        raise ToolError(str(e)) from None
    except control.Stopped:
        raise ToolError(control.STOPPED_MESSAGE) from None


def _act(name: str, action, points=(), details: dict | None = None,
         limit: float = 60.0):
    """Run a mouse/keyboard action: turn, badge, log, watchdog and Stop handling.

    `points` are the screen points the action will touch, so the badge can move
    out of the way first.
    """
    if control.STOPPED.is_set():
        raise ToolError(control.STOPPED_MESSAGE)
    if not permissions.accessibility():
        raise ToolError(permissions.ACCESSIBILITY_HELP)
    _take_turn()
    BADGE.show(points)
    details = details or {}
    with SESSION.action() as step:
        log.info("[%d] %s %s", step, name, details)
        try:
            with WATCHDOG.limit(limit):
                result = action()
        except pyautogui.FailSafeException:
            log.warning("stopped: pointer is in a screen corner")
            control.STOPPED.set()
            BADGE.hide()
            SESSION.record({"tool": name, **details, "result": "stopped (corner)"})
            raise ToolError(control.STOPPED_MESSAGE) from None
        except control.Stopped:
            SESSION.record({"tool": name, **details, "result": "stopped"})
            raise ToolError(control.STOPPED_MESSAGE) from None
        except control.TimedOut:
            SESSION.record({"tool": name, **details, "result": "timed out"})
            raise ToolError(control.TIMED_OUT_MESSAGE) from None
        SESSION.record({"tool": name, **details, "result": "ok"})
        return result


def _capture(notes: list[str]):
    """Turn + full-resolution capture, noting a front window on another monitor."""
    if not permissions.screen_recording():
        raise ToolError(permissions.SCREEN_RECORDING_HELP)
    _take_turn()
    note = KEEPER.off_main_note()
    if note:
        notes.append(note)
    return screen.capture_main_display()


# --- tools ------------------------------------------------------------------
@server.tool(structured_output=False)
def screenshot() -> list:
    """Take a screenshot of the main display.

    Returns the image plus its size. Use pixel coordinates from this image for
    every other tool. The red/yellow crosshair marks the mouse pointer.
    """
    notes: list[str] = []
    smap = _screen_map()
    raw = _capture(notes)
    cursor = pyautogui.position()
    png = screen.render(raw, smap, cursor)
    with SESSION.action():
        SESSION.record({"tool": "screenshot", "size": [smap.image_w, smap.image_h]})
        SESSION.save_screenshot(png, "screenshot")
    log.info("screenshot %dx%d (%d KB)", smap.image_w, smap.image_h, len(png) // 1024)
    info = (f"Screenshot is {smap.image_w}x{smap.image_h} pixels. "
            f"Use these pixel coordinates for actions.")
    if 0 <= cursor[0] < smap.screen_w and 0 <= cursor[1] < smap.screen_h:
        info += " Pointer at ({}, {}).".format(*smap.to_image(*cursor))
    if control.STOPPED.is_set():
        info += " NOTE: the user pressed Stop; actions are paused until they say to continue."
    return [Image(data=png, format="png"), " ".join([info, *notes])]


@server.tool(structured_output=False)
def zoom(left: int, top: int, right: int, bottom: int) -> list:
    """Look closer at part of the screen, at full Retina sharpness.

    Give the region in screenshot pixels (left, top, right, bottom). Use it to
    read small text, or to aim precisely: click, hold and move_mouse accept
    in_zoom=true to use coordinates from this zoomed image instead.
    """
    global _last_zoom
    notes: list[str] = []
    smap = _screen_map()
    raw = _capture(notes)
    try:
        z = screen.plan_zoom(smap, raw.width, raw.height, left, top, right, bottom)
    except ValueError as e:
        raise ToolError(str(e)) from None
    png = screen.render_zoom(raw, z)
    with _zoom_mu:
        _last_zoom = z
    with SESSION.action():
        SESSION.record({"tool": "zoom", "region": [z.left, z.top, z.right, z.bottom]})
        SESSION.save_screenshot(png, "zoom")
    log.info("zoom (%d, %d)-(%d, %d) -> %dx%d", z.left, z.top, z.right, z.bottom, z.out_w, z.out_h)
    info = (f"Zoomed view of screenshot region ({z.left}, {z.top})-({z.right}, {z.bottom}), "
            f"shown {z.scale:.1f}x larger ({z.out_w}x{z.out_h}). To act on something in this "
            f"image, pass its coordinates here with in_zoom=true (valid until the next zoom).")
    return [Image(data=png, format="png"), " ".join([info, *notes])]


@server.tool()
def click(x: int, y: int, button: Literal["left", "right", "middle"] = "left",
          count: Literal[1, 2, 3] = 1, in_zoom: bool = False) -> str:
    """Click at (x, y) in screenshot pixels (or in the last zoom image with in_zoom=true).

    count: 1 = single click, 2 = double click, 3 = triple click.
    Take a screenshot afterwards to check the result.
    """
    sx, sy = _point(x, y, in_zoom)
    sx, sy, sigma = _aim(sx, sy, in_zoom)
    _act("click", lambda: mouse.click(sx, sy, button=button, count=count, motion=MOTION,
                                      sigma=sigma),
         [(sx, sy)], {"x": x, "y": y, "in_zoom": in_zoom, "screen": [sx, sy],
                      "button": button, "count": count})
    return f"Clicked {button} x{count} at ({x}, {y}){' in the zoom' if in_zoom else ''}."


@server.tool()
def hold(x: int, y: int, seconds: float = 8.0,
         button: Literal["left", "right", "middle"] = "left", in_zoom: bool = False) -> str:
    """Press and hold the mouse button at (x, y) for `seconds` (0.5 to 30), then release.

    For long-press menus and press-and-hold buttons. The pointer doesn't move
    while holding. Coordinates are screenshot pixels, or the last zoom with in_zoom=true.
    """
    seconds = max(0.5, min(30.0, float(seconds)))
    sx, sy = _point(x, y, in_zoom)
    sx, sy, _ = _aim(sx, sy, in_zoom)
    _act("hold", lambda: mouse.hold(sx, sy, seconds, button=button, motion=MOTION),
         [(sx, sy)], {"x": x, "y": y, "in_zoom": in_zoom, "screen": [sx, sy],
                      "seconds": seconds, "button": button},
         limit=seconds + 30)
    return f"Held {button} at ({x}, {y}) for {seconds:g}s."


@server.tool()
def move_mouse(x: int, y: int, in_zoom: bool = False) -> str:
    """Move the pointer to (x, y) without clicking (screenshot pixels, or the last zoom)."""
    sx, sy = _point(x, y, in_zoom)
    _act("move_mouse", lambda: mouse.move_to(sx, sy, motion=MOTION), [(sx, sy)],
         {"x": x, "y": y, "in_zoom": in_zoom, "screen": [sx, sy]})
    return f"Pointer moved to ({x}, {y})."


@server.tool()
def drag(start_x: int, start_y: int, end_x: int, end_y: int,
         button: Literal["left", "right", "middle"] = "left") -> str:
    """Press a mouse button at the start point, move to the end point and release.

    For sliders, moving windows or files, and selecting text or areas.
    Coordinates are screenshot pixels.
    """
    x1, y1 = _point(start_x, start_y, False)
    x2, y2 = _point(end_x, end_y, False)
    _act("drag", lambda: mouse.drag(x1, y1, x2, y2, button=button, motion=MOTION, sigma=SCATTER),
         [(x1, y1), (x2, y2)],
         {"from": [start_x, start_y], "to": [end_x, end_y], "button": button})
    return f"Dragged {button} from ({start_x}, {start_y}) to ({end_x}, {end_y})."


@server.tool()
def scroll(x: int, y: int, direction: Literal["up", "down", "left", "right"],
           amount: int = 3) -> str:
    """Scroll with the pointer over (x, y), in screenshot pixels.

    amount is in mouse-wheel lines (3 is a normal flick, 10 is a long scroll).
    """
    if not 1 <= amount <= 50:
        raise ToolError("amount must be between 1 and 50")
    sx, sy = _point(x, y, False)
    _act("scroll", lambda: mouse.scroll(sx, sy, direction, amount, motion=MOTION), [(sx, sy)],
         {"x": x, "y": y, "direction": direction, "amount": amount})
    return f"Scrolled {direction} {amount} at ({x}, {y})."


@server.tool()
def type_text(text: str) -> str:
    """Type text into whatever currently has keyboard focus.

    Click the field first if needed. Newlines press Return and tabs press Tab.
    Works for any characters (accents, symbols, emoji). For shortcuts use press_key.
    """
    if len(text) > 5000:
        raise ToolError("text is too long (max 5000 characters per call)")
    # The log records only the length: typed text can be a password.
    _act("type_text", lambda: keyboard.type_text(text, TIME_SCALE),
         details={"characters": len(text)},
         limit=30 + len(text) * (0.05 + 0.1 * TIME_SCALE))
    return f"Typed {len(text)} characters."


@server.tool()
def press_key(keys: str) -> str:
    """Press a key or a shortcut.

    Examples: "return", "escape", "tab", "delete", "up", "pagedown", "f5",
    "cmd+space", "cmd+c", "cmd+shift+4", "option+left", "ctrl+a".
    Modifiers: cmd, shift, option (alt), ctrl, fn. Letter keys use US layout positions.
    """
    try:
        keyboard.parse_keys(keys)
    except ValueError as e:
        raise ToolError(str(e)) from None
    _act("press_key", lambda: keyboard.press(keys), details={"keys": keys})
    return f"Pressed {keys}."


@server.tool()
def bring_window() -> str:
    """Move the front window from another monitor onto the main display.

    Only when your task needs that window: screenshots say when the front window
    is on another monitor. It's put back when you call `done`.
    """
    return _act("bring_window", KEEPER.bring_to_main)


@server.tool()
def done() -> str:
    """Call when you've finished the task (or are handing back to the user).

    Puts back any windows that were moved onto the main display for screenshots,
    hides the badge and frees the screen for other AI apps.
    """
    had_turn = SESSION.run_dir is not None
    SESSION.end()
    BADGE.hide()
    return ("Finished: windows are back where they were and the screen is free."
            if had_turn else "Nothing to finish.")


@server.tool()
def resume(user_message: str) -> str:
    """Allow actions again after the user pressed Stop.

    Only call this when the user has told you to continue. Pass their words in
    user_message, e.g. "ok carry on".
    """
    if not control.STOPPED.is_set():
        return "Not stopped; nothing to resume."
    control.STOPPED.clear()
    SESSION.record({"tool": "resume", "user_message": user_message[:200]})
    log.info("resumed; user said: %r", user_message[:200])
    return "Resumed. You can act again."


@server.tool()
def screen_info() -> str:
    """Screen size, screenshot size, pointer position, settings and macOS permissions."""
    smap = _screen_map()
    cx, cy = pyautogui.position()
    lines = [
        f"Main display: {smap.screen_w}x{smap.screen_h} points.",
        f"Screenshot size: {smap.image_w}x{smap.image_h} pixels (use these coordinates).",
    ]
    if 0 <= cx < smap.screen_w and 0 <= cy < smap.screen_h:
        lines.append("Pointer: ({}, {}) in screenshot pixels.".format(*smap.to_image(cx, cy)))
    else:
        lines.append("Pointer: on another display (only the main display is supported).")
    stopped = control.STOPPED.is_set()
    lines += [
        f"Motion: {MOTION}; click scatter: {SCATTER:g} points; aim assist: "
        f"{'on' if AIM_ASSIST else 'off'}.",
        "Stopped by the user: "
        + ("YES (call resume only if the user says to continue)." if stopped else "no."),
        f"Screen Recording permission: {'yes' if permissions.screen_recording() else 'NO'}.",
        f"Accessibility permission: {'yes' if permissions.accessibility() else 'NO'}.",
    ]
    if SESSION.run_dir:
        lines.append(f"Run log: {SESSION.run_dir}")
    return "\n".join(lines)


def main() -> None:
    if sys.platform != "darwin":
        sys.exit("mac-computer-use-mcp only runs on macOS.")
    log.info("starting v%s (motion=%s, scatter=%g)", __version__, MOTION, SCATTER)
    server.run()


if __name__ == "__main__":
    main()
