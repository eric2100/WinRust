"""Windows-only selection of genuine, visible browser windows. No title is saved."""
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import secrets
import subprocess as sp
import tempfile
import time

APPS = {"chrome":r"Google\Chrome\Application\chrome.exe",
        "edge":r"Microsoft\Edge\Application\msedge.exe",
        "brave":r"BraveSoftware\Brave-Browser\Application\brave.exe"}
user = c.WinDLL("user32", use_last_error=True)
kernel = c.WinDLL("kernel32", use_last_error=True)
dwm = c.WinDLL("dwmapi", use_last_error=True)


def api(lib, name, res, *args):
    fn = getattr(lib, name)
    fn.argtypes, fn.restype = args, res
    return fn


callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
enum = api(user, "EnumWindows", w.BOOL, callback, w.LPARAM)
foreground = api(user, "GetForegroundWindow", w.HWND)
visible = api(user, "IsWindowVisible", w.BOOL, w.HWND)
title = api(user, "GetWindowTextW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
getpid = api(user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
cloaked = api(dwm, "DwmGetWindowAttribute", c.c_long, w.HWND, w.DWORD, c.c_void_p, w.DWORD)
handle = api(kernel, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
close = api(kernel, "CloseHandle", w.BOOL, w.HANDLE)
image = api(kernel, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))


def identify(h, browser):
    hidden, pid = w.DWORD(), w.DWORD()
    if not h or not visible(h) or cloaked(h, 14, c.byref(hidden), 4) != 0 or hidden.value:
        return None
    getpid(h, c.byref(pid))
    proc = handle(0x1000, False, pid)
    if not proc:
        return None
    try:
        buf, size = c.create_unicode_buffer(32768), w.DWORD(32768)
        if not image(proc, 0, buf, c.byref(size)):
            return None
        path = Path(buf.value)
        if path.name.lower() == Path(APPS[browser]).name:
            return h, pid.value, path
    finally:
        close(proc)


def version(path):
    env = dict(os.environ, WR_BROWSER_PATH=str(path))
    cmd = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        return sp.check_output([cmd, "-NoProfile", "-NonInteractive", "-Command",
                                "(Get-Item -LiteralPath $env:WR_BROWSER_PATH).VersionInfo.FileVersion"],
                               env=env, timeout=10, stderr=sp.DEVNULL).decode("ascii").strip()
    except (OSError, sp.SubprocessError, UnicodeError):
        return "unknown"
