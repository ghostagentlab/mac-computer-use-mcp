"""The on-screen badge: "AI is controlling this Mac" with a Stop button.

The badge runs as a small separate process, because a macOS window needs the
main thread and its own event loop, and the MCP server's main thread is busy.

Protocol over the helper's stdin/stdout, one line per message:
  server -> badge:  "show left" | "show right" | "hide"
  badge -> server:  "frames <left x y w h> <right x y w h>" once at start
                    (screen points, top-left origin), then "stop" on each click.
The badge hides itself after LINGER seconds without a "show", and quits when
the server goes away (stdin closes).
"""
from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time

from . import control

log = logging.getLogger("mac_computer_use_mcp")

LINGER = 5.0         # seconds the badge stays up after the last action
WIDTH, HEIGHT = 290, 34
MARGIN = 10          # gap from the screen edge / menu bar
AVOID = 24           # treat points this close to the badge as "on" it

Rect = tuple[int, int, int, int]  # x, y, w, h (top-left origin, points)


def hits(rect: Rect, x: float, y: float, pad: float = AVOID) -> bool:
    rx, ry, rw, rh = rect
    return rx - pad <= x <= rx + rw + pad and ry - pad <= y <= ry + rh + pad


def choose_side(frames: dict[str, Rect], points, current: str = "right") -> str:
    """Pick the badge corner that doesn't cover any point the action will touch."""
    if not any(hits(frames[current], x, y) for x, y in points):
        return current
    other = "left" if current == "right" else "right"
    if not any(hits(frames[other], x, y) for x, y in points):
        return other
    return current  # both sides are in the way (e.g. a drag across the top)


class Indicator:
    """Server-side handle that starts and drives the badge process."""

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._proc: subprocess.Popen | None = None
        self._frames: dict[str, Rect] | None = None
        self._ready = threading.Event()
        self._side = "right"
        self._lock = threading.Lock()

    def _start(self) -> None:
        self._proc = subprocess.Popen(
            [sys.executable, "-m", "mac_computer_use_mcp.indicator"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1)
        threading.Thread(target=self._read, args=(self._proc,), daemon=True).start()
        self._ready.wait(5)

    def _read(self, proc: subprocess.Popen) -> None:
        for line in proc.stdout:
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "stop":
                log.warning("stopped: the user pressed Stop on the badge")
                control.STOPPED.set()
            elif parts[0] == "frames" and len(parts) == 9:
                v = [int(float(p)) for p in parts[1:]]
                self._frames = {"left": tuple(v[:4]), "right": tuple(v[4:])}
                self._ready.set()
        self._ready.set()

    def _send(self, msg: str) -> None:
        try:
            self._proc.stdin.write(msg + "\n")
            self._proc.stdin.flush()
        except (OSError, ValueError, AttributeError):
            self._proc = None

    def show(self, points=()) -> None:
        """Show the badge (or keep it up), out of the way of `points`."""
        if not self.enabled:
            return
        with self._lock:
            if self._proc is None or self._proc.poll() is not None:
                try:
                    self._start()
                except OSError as e:
                    log.warning("badge unavailable: %s", e)
                    self.enabled = False
                    return
            if self._frames:
                self._side = choose_side(self._frames, points, self._side)
            self._send(f"show {self._side}")

    def hide(self) -> None:
        if self._proc is not None:
            with self._lock:
                self._send("hide")


# --------------------------------------------------------------------------
# The badge process itself (python -m mac_computer_use_mcp.indicator)
# --------------------------------------------------------------------------

def _run_badge() -> None:
    import AppKit
    import objc
    import Quartz
    from PyObjCTools import AppHelper

    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)  # no Dock icon

    screen = AppKit.NSScreen.screens()[0]  # the main display (has the menu bar)
    full, vis = screen.frame(), screen.visibleFrame()
    top = vis.origin.y + vis.size.height - HEIGHT - MARGIN
    xs = {"left": vis.origin.x + MARGIN,
          "right": vis.origin.x + vis.size.width - WIDTH - MARGIN}

    def report(msg):
        sys.stdout.write(msg + "\n")
        sys.stdout.flush()

    # Frames in top-left-origin screen points, the space the server clicks in.
    tl_y = full.size.height - (top + HEIGHT)
    report("frames " + " ".join(f"{xs[s]:.0f} {tl_y:.0f} {WIDTH} {HEIGHT}"
                                for s in ("left", "right")))

    panel = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
        ((xs["right"], top), (WIDTH, HEIGHT)),
        AppKit.NSWindowStyleMaskBorderless | AppKit.NSWindowStyleMaskNonactivatingPanel,
        AppKit.NSBackingStoreBuffered, False)
    panel.setLevel_(AppKit.NSStatusWindowLevel)
    panel.setCollectionBehavior_(
        AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces
        | AppKit.NSWindowCollectionBehaviorStationary
        | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
    panel.setOpaque_(False)
    panel.setBackgroundColor_(AppKit.NSColor.clearColor())
    panel.setHasShadow_(True)
    panel.setHidesOnDeactivate_(False)
    panel.setBecomesKeyOnlyIfNeeded_(True)

    box = AppKit.NSView.alloc().initWithFrame_(((0, 0), (WIDTH, HEIGHT)))
    box.setWantsLayer_(True)
    box.layer().setBackgroundColor_(Quartz.CGColorCreateSRGB(0.80, 0.11, 0.11, 0.95))
    box.layer().setCornerRadius_(9)

    label = AppKit.NSTextField.labelWithString_("🤖  AI is controlling this Mac")
    label.setFont_(AppKit.NSFont.systemFontOfSize_weight_(13, AppKit.NSFontWeightSemibold))
    label.setTextColor_(AppKit.NSColor.whiteColor())
    label.setFrame_(((12, 8), (WIDTH - 90, 18)))
    box.addSubview_(label)

    class Target(AppKit.NSObject):
        def stop_(self, sender):
            report("stop")
            panel.orderOut_(None)

    target = Target.alloc().init()
    button = AppKit.NSButton.buttonWithTitle_target_action_("Stop", target, objc.selector(
        target.stop_, signature=b"v@:@"))
    button.setBezelStyle_(AppKit.NSBezelStyleRounded)
    button.setFrame_(((WIDTH - 74, 3), (66, 28)))
    box.addSubview_(button)
    panel.setContentView_(box)

    state = {"last": 0.0}

    def handle(line):
        parts = line.split()
        if not parts:
            return
        if parts[0] == "show":
            side = parts[1] if len(parts) > 1 and parts[1] in xs else "right"
            panel.setFrameOrigin_((xs[side], top))
            panel.orderFrontRegardless()
            state["last"] = time.monotonic()
        elif parts[0] == "hide":
            panel.orderOut_(None)

    def tick():
        if panel.isVisible() and time.monotonic() - state["last"] > LINGER:
            panel.orderOut_(None)
        AppHelper.callLater(1.0, tick)

    def read_stdin():
        for line in sys.stdin:
            AppHelper.callAfter(handle, line)
        AppHelper.callAfter(AppHelper.stopEventLoop)  # server is gone

    threading.Thread(target=read_stdin, daemon=True).start()
    AppHelper.callLater(1.0, tick)
    AppHelper.runEventLoop(installInterrupt=True)


if __name__ == "__main__":
    _run_badge()
