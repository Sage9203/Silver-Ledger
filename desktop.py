"""Windows desktop entry point. Run from pythonw or the portable distribution."""
import ctypes
import msvcrt
import os
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from spe_gacha.backups import BackupError


def alert(message):
    ctypes.windll.user32.MessageBoxW(None, message, "白银账簿", 0x10)


# The service owns byte 0. Bytes 1..48 advertise its port and window tag.
# Browser launches serialize on byte 64. A normal tab needs explicit exit.
OPENER = 64
TAB = 65


def open_page(lock, port):
    url = f"http://127.0.0.1:{port}/"
    try:
        os.startfile(url + "#browser-tab")
    except OSError:
        alert("无法打开默认浏览器，请检查系统默认应用设置后重新启动。")
        return False
    lock.seek(TAB)
    lock.write(b"T")
    return True


def show_window(lock, port, tag):
    # Serialize browser startup as well as service startup.
    lock.seek(OPENER)
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return
    try:
        from ledger_window import show
        try:
            if show(port, tag):
                return True
        except OSError:
            pass
        return open_page(lock, port)
    finally:
        lock.seek(OPENER)
        msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def open_when_ready(lock, browser=False):
    from ledger_window import activate, find_window

    # The first launch may still be preparing the database.
    for _ in range(160):
        lock.seek(1)
        raw, _, tag = lock.read(48).partition(b" ")
        if raw.isdigit() and 0 < int(raw) <= 65535:
            port = int(raw)
            conn = HTTPConnection("127.0.0.1", port, timeout=0.5)
            try:
                conn.request("GET", "/")
                response = conn.getresponse()
                if response.status == 200 and response.getheader("Server", "").startswith("SilverPalaceGachaStats/"):
                    name = tag.rstrip(b"\0").decode("ascii") or f"sl-{port:012x}"
                    native = find_window("wv-" + name)
                    if native and not browser:
                        activate(native)
                        return
                    return show_window(lock, port, name)
            except (OSError, HTTPException):
                pass
            finally:
                conn.close()
        time.sleep(0.1)
    alert("白银账簿正在启动或暂时没有响应，请稍后再试。")


def start_native(port, tag):
    """Keep GUI initialization failures isolated from the running service."""
    from ledger_window import find_window

    try:
        host = "--webview" if getattr(sys, "frozen", False) else str(Path(__file__).with_name("webview_window.py"))
        child = subprocess.Popen([sys.executable, host, str(port), "wv-" + tag])
    except OSError:
        return None
    for _ in range(120):
        if find_window("wv-" + tag):
            return child
        if child.poll() is not None:
            return None
        time.sleep(.1)
    # Only the unresponsive host just launched by this service.
    hwnd = find_window("starting-" + tag)
    if hwnd:
        from ledger_window import user
        user.PostMessageW(hwnd, 0x0010, 0, 0)
        try:
            child.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
    if child.poll() is None:
        child.terminate()
        child.wait()
    return None


def watch_window(lock, tag, app, server, browser):
    from ledger_window import find_window, user

    port = server.server_port
    native = None if browser else start_native(port, tag)
    if not native and not show_window(lock, port, tag):
        server.shutdown()
        return
    lock.seek(1)
    lock.write(f"{port} {tag}".encode("ascii"))
    if native:
        native.wait()
    lock.seek(TAB)
    if lock.read(1):
        return
    hwnd = None
    while True:
        time.sleep(0.4)
        if hwnd and user.GetPropW(hwnd, tag):
            continue
        hwnd = find_window(tag)
        if hwnd:
            continue
        # Allow a quick relaunch. Never quit while a writer or opener is active.
        time.sleep(0.6)
        if not app.sync_lock.acquire(blocking=False):
            continue
        lock.seek(OPENER)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            app.sync_lock.release()
            continue
        lock.seek(TAB)
        tab = lock.read(1)
        if not tab and not find_window(tag):
            server.shutdown()
            return
        lock.seek(OPENER)
        msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        app.sync_lock.release()
        if tab:
            return


def main(browser=False):
    root = Path(__file__).resolve().parent
    os.chdir(root)
    data = Path(os.environ["LOCALAPPDATA"]) / "Silver Ledger"
    data.mkdir(parents=True, exist_ok=True)
    # Windows releases the service lock even after an unexpected exit.
    path = data / "service.lock"
    path.touch(exist_ok=True)
    with path.open("r+b", buffering=0) as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            open_when_ready(lock, browser)
            return
        lock.truncate(1)
        from spe_gacha.server import App, make_server

        os.environ["SPE_GACHA_DB"] = str(data / "ledger.sqlite")
        app = App(str(root))
        # A fixed address can be shared by two HTTPServer instances on Windows.
        with make_server(app, port=0) as server:
            tag = "sl-" + secrets.token_hex(6)
            threading.Thread(target=watch_window, args=(lock, tag, app, server, browser), daemon=True).start()
            server.serve_forever(poll_interval=0.2)
            # In-app exit: never close a normal browser or an unrelated window.
            from ledger_window import find_window, user
            for name in (tag, "wv-" + tag):
                hwnd = find_window(name)
                if hwnd and user.GetPropW(hwnd, name):
                    user.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE


if __name__ == "__main__":
    try:
        if getattr(sys, "frozen", False) and sys.argv[1:2] == ["--webview"]:
            from webview_window import run
            sys.exit(run(int(sys.argv[2]), sys.argv[3]))
        main("--browser" in sys.argv or Path(sys.executable).stem.endswith("（浏览器版）"))
    except ImportError:
        alert("缺少运行组件，请重新完整解压白银账簿，或检查源码运行环境。")
    except BackupError as exc:
        alert(str(exc))
    except sqlite3.Error:
        alert("无法打开个人数据库。请检查磁盘空间和文件权限，保留原文件后再试。")
    except OSError:
        alert("无法启动白银账簿，请检查本地文件夹的写入权限和本机端口。")
    except Exception:
        alert("白银账簿未能启动。请确认程序文件完整后再试。")
