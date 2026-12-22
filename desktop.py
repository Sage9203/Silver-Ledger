"""Windows desktop entry point. Run with the project virtual environment's pythonw."""
import ctypes
import msvcrt
import os
import secrets
import sqlite3
import threading
import time
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from spe_gacha.backups import BackupError


def alert(message):
    ctypes.windll.user32.MessageBoxW(None, message, "白银账簿", 0x10)


def open_page(port):
    url = f"http://127.0.0.1:{port}/"
    try:
        os.startfile(url)
    except OSError:
        alert(f"无法打开默认浏览器。请检查默认应用设置，或访问 {url}")


def show_window(lock, port, tag):
    # Serialize browser startup as well as service startup.
    lock.seek(64)
    try:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return
    try:
        from ledger_window import show
        if show(port, tag):
            return True
        open_page(port)
    except TimeoutError:
        alert(f"未检测到应用窗口。请在浏览器打开 http://127.0.0.1:{port}/")
    except Exception:
        open_page(port)
    finally:
        lock.seek(64)
        msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def open_when_ready(lock):
    # The first launch may still be preparing the database.
    for _ in range(40):
        lock.seek(1)
        raw, _, tag = lock.read(48).partition(b" ")
        if raw.isdigit() and 0 < int(raw) <= 65535:
            port = int(raw)
            conn = HTTPConnection("127.0.0.1", port, timeout=0.5)
            try:
                conn.request("GET", "/")
                response = conn.getresponse()
                if response.status == 200 and response.getheader("Server", "").startswith("SilverPalaceGachaStats/"):
                    return show_window(lock, port, tag.decode("ascii") or f"sl-{port:012x}")
            except (OSError, HTTPException):
                pass
            finally:
                conn.close()
        time.sleep(0.1)
    alert("白银账簿正在启动或暂时没有响应，请稍后再试。")


def watch_window(lock, tag, app, server):
    """Only a positively identified app window owns the service lifetime."""
    from ledger_window import find_window, user

    opened = open_when_ready(lock)
    hwnd = None
    while True:
        time.sleep(0.4)
        if hwnd and user.GetPropW(hwnd, tag):
            continue
        hwnd = find_window(tag)
        if hwnd:
            opened = True
        if hwnd or not opened:
            continue
        # Allow a quick relaunch. Never quit while a writer or opener is active.
        time.sleep(0.6)
        if not app.sync_lock.acquire(blocking=False):
            continue
        lock.seek(64)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            app.sync_lock.release()
            continue
        if not find_window(tag):
            server.shutdown()
            return
        lock.seek(64)
        msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        app.sync_lock.release()


def main():
    root = Path(__file__).resolve().parent
    os.chdir(root)
    data = Path(os.environ["LOCALAPPDATA"]) / "Silver Ledger"
    data.mkdir(parents=True, exist_ok=True)
    # Only byte zero is locked. Windows releases it even after an unexpected exit.
    with (data / "service.lock").open("a+b", buffering=0) as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            open_when_ready(lock)
            return
        lock.truncate(1)
        from spe_gacha.server import App, make_server

        os.environ["SPE_GACHA_DB"] = str(data / "ledger.sqlite")
        app = App(str(root))
        # A fixed address can be shared by two HTTPServer instances on Windows.
        with make_server(app, port=0) as server:
            lock.seek(1)
            tag = "sl-" + secrets.token_hex(6)
            lock.write(f"{server.server_port} {tag}".encode("ascii"))
            threading.Thread(target=watch_window, args=(lock, tag, app, server), daemon=True).start()
            server.serve_forever(poll_interval=0.2)
            # In-app exit: never close a normal browser or an unrelated window.
            from ledger_window import find_window, user
            hwnd = find_window(tag)
            if hwnd and user.GetPropW(hwnd, tag):
                user.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE


if __name__ == "__main__":
    try:
        main()
    except ImportError:
        alert("缺少运行组件，请检查白银账簿的 Python 环境和依赖。")
    except BackupError as exc:
        alert(str(exc))
    except sqlite3.Error:
        alert("无法打开个人数据库。请检查磁盘空间和文件权限，保留原文件后再试。")
    except OSError:
        alert("无法启动白银账簿，请检查本地文件夹的写入权限和本机端口。")
    except Exception:
        alert("白银账簿未能启动。请确认程序文件完整后再试。")
