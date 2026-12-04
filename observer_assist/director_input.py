"""Ordinary Windows spectator keystrokes, never activate a window."""
import ctypes as C
from ctypes import wintypes as W
from pathlib import PureWindowsPath
import sys

from .auto_director import KEYS


class WindowsCameraInput:
    def __init__(self):
        if sys.platform!='win32':
            raise RuntimeError('Windows required')
        self.u=C.WinDLL('user32',use_last_error=True)
        self.k=C.WinDLL('kernel32',use_last_error=True)
        self.u.GetForegroundWindow.restype=W.HWND
        self.u.GetWindowThreadProcessId.argtypes=[W.HWND,C.POINTER(W.DWORD)]
        self.u.GetAsyncKeyState.argtypes=[C.c_int]
        self.u.GetAsyncKeyState.restype=C.c_short
        self.k.OpenProcess.argtypes=[W.DWORD,W.BOOL,W.DWORD]
        self.k.OpenProcess.restype=W.HANDLE
        self.k.QueryFullProcessImageNameW.argtypes=[W.HANDLE,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD)]
        self.k.CloseHandle.argtypes=[W.HANDLE]
        self.u.keybd_event.argtypes=[W.BYTE,W.BYTE,W.DWORD,C.c_size_t]
        self.u.MapVirtualKeyW.argtypes=[W.UINT,W.UINT]
        self.u.MapVirtualKeyW.restype=W.UINT

    def foreground(self):
        hwnd=self.u.GetForegroundWindow()
        if not hwnd: return None
        pid=W.DWORD()
        self.u.GetWindowThreadProcessId(hwnd,C.byref(pid))
        process=self.k.OpenProcess(0x1000,False,pid.value)
        if not process: return None
        try:
            buf=C.create_unicode_buffer(32768); size=W.DWORD(len(buf))
            if not self.k.QueryFullProcessImageNameW(process,0,buf,C.byref(size)): return None
            if PureWindowsPath(buf.value).name.casefold()!='deadlock.exe': return None
            return hwnd
        finally: self.k.CloseHandle(process)

    def operator_busy(self):
        # Never combine camera shortcuts with a held modifier, key or mouse
        # button. No hooks, no focus stealing, no synthetic mouse movement.
        return any(self.u.GetAsyncKeyState(key)&0x8000 for key in range(1,255))

    def cut(self, slot):
        if type(slot) is not int or not 1<=slot<=len(KEYS): return False
        hwnd=self.foreground()
        if not hwnd or self.operator_busy() or self.u.GetForegroundWindow()!=hwnd: return False
        key=KEYS[slot-1]
        vk={'-':0xbd,'=':0xbb}.get(key,ord(key))
        scan=self.u.MapVirtualKeyW(vk,0)
        # Stock camera key down/up; game acknowledgement is required before
        # another cut. Never type a console command or target an HWND.
        self.u.keybd_event(vk,scan,0,0)
        self.u.keybd_event(vk,scan,2,0)
        return True
