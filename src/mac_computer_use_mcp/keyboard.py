"""Keyboard input through macOS Quartz events.

Text is typed as finished characters (each event carries the Unicode text),
never as Shift + key presses. Simulated Shift presses can get stuck "down" when
an event is dropped, which turns everything typed afterwards into capitals.
This way '@', 'É' and emoji all type correctly whatever the keyboard layout.

Shortcuts like cmd+space are pressed with real key codes (US layout positions).
"""
from __future__ import annotations

import random
import time

import Quartz

from . import control

# Key codes (US ANSI layout positions).
KEYCODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19,
    "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28,
    "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "return": 36,
    "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45,
    "m": 46, ".": 47, "tab": 48, "space": 49, "`": 50, "delete": 51, "escape": 53,
    "f17": 64, "f18": 79, "f19": 80, "f20": 90, "f5": 96, "f6": 97, "f7": 98, "f3": 99,
    "f8": 100, "f9": 101, "f11": 103, "f13": 105, "f16": 106, "f14": 107, "f10": 109,
    "f12": 111, "f15": 113, "home": 115, "pageup": 116, "forwarddelete": 117, "f4": 118,
    "end": 119, "f2": 120, "pagedown": 121, "f1": 122, "left": 123, "right": 124,
    "down": 125, "up": 126,
}

ALIASES = {
    "enter": "return", "esc": "escape", "backspace": "delete", "del": "forwarddelete",
    "pgup": "pageup", "pgdn": "pagedown", "arrowleft": "left", "arrowright": "right",
    "arrowup": "up", "arrowdown": "down", "spacebar": "space",
    "minus": "-", "comma": ",", "period": ".", "slash": "/",
}

# modifier -> (key code, event flag)
MODIFIERS = {
    "cmd": (55, Quartz.kCGEventFlagMaskCommand),
    "shift": (56, Quartz.kCGEventFlagMaskShift),
    "option": (58, Quartz.kCGEventFlagMaskAlternate),
    "ctrl": (59, Quartz.kCGEventFlagMaskControl),
    "fn": (63, Quartz.kCGEventFlagMaskSecondaryFn),
}
MODIFIER_ALIASES = {
    "command": "cmd", "super": "cmd", "meta": "cmd", "win": "cmd",
    "alt": "option", "opt": "option", "control": "ctrl",
}

# Left and right variants of every modifier, for releasing them all.
_ALL_MODIFIER_CODES = (54, 55, 56, 60, 58, 61, 59, 62, 63)


def parse_keys(spec: str) -> tuple[list[str], str]:
    """'cmd+shift+4' -> (['cmd', 'shift'], '4'). Raises ValueError if unknown.

    The last part is the key; everything before it must be a modifier.
    """
    parts = [p.lower() for p in spec.replace(" ", "").split("+")]
    if not parts[-1]:
        raise ValueError(f"no key in {spec!r}")
    *mods, key = parts
    norm_mods = []
    for m in mods:
        m = MODIFIER_ALIASES.get(m, m)
        if m not in MODIFIERS:
            raise ValueError(f"unknown modifier {m!r} in {spec!r}. Use cmd, shift, option, ctrl or fn.")
        if m not in norm_mods:
            norm_mods.append(m)
    key = ALIASES.get(key, key)
    if key not in KEYCODES:
        raise ValueError(f"unknown key {key!r} in {spec!r}.")
    return norm_mods, key


def _post_key(code: int, down: bool, flags: int) -> None:
    ev = Quartz.CGEventCreateKeyboardEvent(None, code, down)
    Quartz.CGEventSetFlags(ev, flags)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def release_modifiers() -> None:
    """Send key-up for every modifier, so none can be left stuck down."""
    for code in _ALL_MODIFIER_CODES:
        _post_key(code, False, 0)


def press(spec: str) -> None:
    """Press a key or shortcut, e.g. 'return', 'cmd+space', 'cmd+shift+4'."""
    mods, key = parse_keys(spec)
    flags = 0
    try:
        for m in mods:
            code, flag = MODIFIERS[m]
            flags |= flag
            _post_key(code, True, flags)
            time.sleep(0.01)
        _post_key(KEYCODES[key], True, flags)
        time.sleep(0.02)
        _post_key(KEYCODES[key], False, flags)
        time.sleep(0.01)
    finally:
        for m in reversed(mods):
            code, flag = MODIFIERS[m]
            flags &= ~flag
            _post_key(code, False, flags)
        release_modifiers()


def _type_char(ch: str) -> None:
    if ch == "\n":
        press("return")
        return
    if ch == "\t":
        press("tab")
        return
    n = len(ch.encode("utf-16-le")) // 2
    for down in (True, False):
        ev = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
        Quartz.CGEventSetFlags(ev, 0)
        Quartz.CGEventKeyboardSetUnicodeString(ev, n, ch)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)


def char_delay(time_scale: float, rng: random.Random | None = None) -> float:
    """Gap after each typed character.

    time_scale 0 types at a steady machine pace; above 0 the gaps vary like a
    person typing (time_scale 1 is about 20-90 ms per character).
    """
    if time_scale <= 0:
        return 0.01
    return (rng or random).uniform(0.02, 0.09) * time_scale


def type_text(text: str, time_scale: float = 0.0) -> None:
    """Type text into whatever has keyboard focus."""
    release_modifiers()  # a held modifier would turn letters into shortcuts
    try:
        for ch in text:
            control.check()
            _type_char(ch)
            time.sleep(char_delay(time_scale))
    finally:
        release_modifiers()
