"""Checks for the two macOS privacy permissions this server needs.

macOS grants these to the app that launched the server (Terminal, Claude
Desktop, Cursor, ...), not to Python itself.
"""
import ApplicationServices
import Quartz

SCREEN_RECORDING_HELP = (
    "macOS Screen Recording permission is missing, so screenshots would only show the "
    "wallpaper. Ask the user to open System Settings > Privacy & Security > Screen & System "
    "Audio Recording, turn on the app running this server (e.g. Terminal or Claude), "
    "then restart that app.")

ACCESSIBILITY_HELP = (
    "macOS Accessibility permission is missing, so mouse and keyboard control won't work. "
    "Ask the user to open System Settings > Privacy & Security > Accessibility, turn on the "
    "app running this server (e.g. Terminal or Claude), then restart that app.")


def screen_recording() -> bool:
    return bool(Quartz.CGPreflightScreenCaptureAccess())


def accessibility() -> bool:
    return bool(ApplicationServices.AXIsProcessTrusted())
