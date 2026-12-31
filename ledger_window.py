"""Open or restore the Windows app window for a single local service."""
import ctypes
import os
import subprocess
import time
import winreg
from ctypes import wintypes
from pathlib import Path

user = ctypes.windll.user32
user.GetForegroundWindow.restype = wintypes.HWND
user.GetPropW.restype = wintypes.HANDLE


def browsers():
    names = {"msedgehtm": ("Microsoft/Edge", "msedge.exe"),
             "chromehtml": ("Google/Chrome", "chrome.exe"),
             "bravehtml": ("BraveSoftware/Brave-Browser", "brave.exe")}
    try:
        key = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as reg:
            default = winreg.QueryValueEx(reg, "ProgId")[0]
    except OSError:
        return
    for name in names:
        if not default.lower().startswith(name):
            continue
        folder, exe = names[name]
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                path = Path(winreg.QueryValue(hive, rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{exe}"))
                if path.name.lower() == exe and path.is_file():
                    yield path
                    return
            except OSError:
                pass
        else:
            for base in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
                if base in os.environ:
                    path = Path(os.environ[base]) / folder / "Application" / exe
                    if path.name.lower() == exe and path.is_file():
                        yield path
                        return


def find_window(tag, launching=False):
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(handle, _):
        hwnd = wintypes.HWND(handle)
        if not user.IsWindowVisible(hwnd):
            return True
        if not user.GetPropW(hwnd, tag):
            if not launching:
                return True
            buf = ctypes.create_unicode_buffer(256)
            user.GetClassNameW(hwnd, buf, len(buf))
            if buf.value != "Chrome_WidgetWin_1":
                return True
            user.GetWindowTextW(hwnd, buf, len(buf))
            if tag not in buf.value:
                return True
            user.SetPropW(hwnd, tag, 1)
        found.append(hwnd)
        return False

    user.EnumWindows(visit, 0)
    return found[0] if found else None


def activate(hwnd):
    if user.IsIconic(hwnd):
        user.ShowWindowAsync(hwnd, 9)  # SW_RESTORE
        time.sleep(0.15)
    if not user.SetForegroundWindow(hwnd) and user.GetForegroundWindow() != hwnd.value:
        user.FlashWindow(hwnd, True)


def show(port, tag):
    hwnd = find_window(tag)
    if not hwnd and tag == f"sl-{port:012x}":
        hwnd = find_window(f"SilverLedger.LocalWindow.{port}")
    if hwnd:
        activate(hwnd)
        return True
    for browser in browsers():
        try:
            subprocess.Popen([str(browser), f"--app=http://127.0.0.1:{port}/#{tag}"])
        except OSError:
            continue
        for _ in range(80):
            time.sleep(0.1)
            hwnd = find_window(tag, launching=True)
            if hwnd:
                activate(hwnd)
                return True
        # A slow browser may still open. Avoid spawning more windows.
        raise TimeoutError
    return False
