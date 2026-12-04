"""Copy explicit user-selected text into the host OS clipboard.

Qt's in-process clipboard may report success while Windows clipboard ownership
is delayed or temporarily locked. Use the ordinary Windows Unicode clipboard
format and verify the exact bytes before telling the operator it was copied.
"""
import ctypes
import sys
from time import sleep

from PySide6.QtWidgets import QApplication


CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


def write_windows_text(text, hwnd):
    """Write and verify CF_UNICODETEXT; never read unrelated clipboard contents."""
    from ctypes import wintypes

    if not isinstance(text, str) or not text or '\0' in text:
        return False
    payload = text.encode('utf-16-le') + b'\0\0'
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    # Explicit pointer-sized signatures are essential on 64-bit Windows.
    for dll, name, result, args in (
        (user32, 'OpenClipboard', wintypes.BOOL, [wintypes.HWND]),
        (user32, 'CloseClipboard', wintypes.BOOL, []),
        (user32, 'EmptyClipboard', wintypes.BOOL, []),
        (user32, 'SetClipboardData', wintypes.HANDLE, [wintypes.UINT, wintypes.HANDLE]),
        (user32, 'GetClipboardData', wintypes.HANDLE, [wintypes.UINT]),
        (kernel32, 'GlobalAlloc', wintypes.HGLOBAL, [wintypes.UINT, ctypes.c_size_t]),
        (kernel32, 'GlobalLock', ctypes.c_void_p, [wintypes.HGLOBAL]),
        (kernel32, 'GlobalUnlock', wintypes.BOOL, [wintypes.HGLOBAL]),
        (kernel32, 'GlobalFree', wintypes.HGLOBAL, [wintypes.HGLOBAL]),
    ):
        macro = getattr(dll, name)
        macro.restype, macro.argtypes = result, args
    memory = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
    if not memory:
        return False
    owned = True
    opened = False
    try:
        pointer = kernel32.GlobalLock(memory)
        if not pointer:
            return False
        try:
            ctypes.memmove(pointer, payload, len(payload))
        finally:
            kernel32.GlobalUnlock(memory)
        # Clipboard managers/Office/remote desktop can hold it briefly.
        for attempt in range(12):
            if user32.OpenClipboard(hwnd):
                opened = True
                break
            if attempt < 11:
                sleep(.02)
        if not opened or not user32.EmptyClipboard():
            return False
        if not user32.SetClipboardData(CF_UNICODETEXT, memory):
            return False
        owned = False  # Windows owns the HGLOBAL after SetClipboardData succeeds.
        transferred = user32.GetClipboardData(CF_UNICODETEXT)
        pointer = kernel32.GlobalLock(transferred) if transferred else None
        if not pointer:
            return False
        try:
            verified = ctypes.string_at(pointer, len(payload)) == payload
        finally:
            kernel32.GlobalUnlock(transferred)
        return verified
    finally:
        if opened:
            user32.CloseClipboard()
        if owned:
            kernel32.GlobalFree(memory)


def copy_text(widget, value):
    if not isinstance(value, str) or not value:
        return False
    try:
        if sys.platform == 'win32' and QApplication.platformName().lower() == 'windows':
            return write_windows_text(value, int(widget.winId()))
        clipboard = QApplication.clipboard()
        clipboard.setText(value)
        return clipboard.text() == value
    except (OSError, RuntimeError, ValueError, UnicodeError):
        return False
