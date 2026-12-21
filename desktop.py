"""Windows desktop entry point. Run with the project virtual environment's pythonw."""
import ctypes
import msvcrt
import os
import sqlite3
import threading
import time
from http.client import HTTPConnection, HTTPException
from pathlib import Path


def alert(message):
    ctypes.windll.user32.MessageBoxW(None, message, "白银账簿", 0x10)


def open_page(port):
    url = f"http://127.0.0.1:{port}/"
    try:
        os.startfile(url)
    except OSError:
        alert(f"无法打开默认浏览器。请检查默认应用设置，或访问 {url}")


def open_when_ready(lock):
    # The first launch may still be preparing the database.
    for _ in range(40):
        lock.seek(1)
        raw = lock.read(5)
        if raw.isdigit() and 0 < int(raw) <= 65535:
            port = int(raw)
            conn = HTTPConnection("127.0.0.1", port, timeout=0.5)
            try:
                conn.request("GET", "/")
                response = conn.getresponse()
                if response.status == 200 and response.getheader("Server", "").startswith("SilverPalaceGachaStats/"):
                    open_page(port)
                    return
            except (OSError, HTTPException):
                pass
            finally:
                conn.close()
        time.sleep(0.1)
    alert("白银账簿正在启动或暂时没有响应，请稍后再试。")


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
        try:
            server = make_server(app, port=8765)
        except OSError:
            server = make_server(app)
        with server:
            lock.seek(1)
            lock.write(str(server.server_port).encode("ascii"))
            threading.Thread(target=open_when_ready, args=(lock,), daemon=True).start()
            server.serve_forever(poll_interval=0.2)


if __name__ == "__main__":
    try:
        main()
    except ImportError:
        alert("缺少运行组件，请检查白银账簿的 Python 环境和依赖。")
    except sqlite3.Error:
        alert("无法打开个人数据库。请检查磁盘空间和文件权限，保留原文件后再试。")
    except OSError:
        alert("无法启动白银账簿，请检查本地文件夹的写入权限和本机端口。")
    except Exception:
        alert("白银账簿未能启动。请确认程序文件完整后再试。")
