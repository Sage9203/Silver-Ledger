#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""白银之城 · 抽卡统计 — local web app entry point.

Usage:
    python app.py                 # start local server and open the browser
    python app.py --no-browser    # start without opening a browser
    python app.py --port 9000
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from spe_gacha.server import App, make_server  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Silver Palace gacha stats — local web app")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--host", choices=("127.0.0.1", "localhost"), default="127.0.0.1")
    args = parser.parse_args(argv)

    app = App(str(ROOT))
    httpd = None
    port = args.port
    last_err = None
    for _ in range(30):
        try:
            httpd = make_server(app, args.host, port)
            break
        except OSError as exc:
            last_err = exc
            port += 1
    if httpd is None:
        print("无法启动本地服务:", last_err, file=sys.stderr)
        return 1

    url = "http://%s:%d/" % (args.host, httpd.server_address[1])
    print("=" * 56)
    print("  白银之城 · 抽卡统计（本地网页）")
    print("=" * 56)
    print("  本地地址: " + url)
    print("  数据文件: " + app.db_path)
    print("  按 Ctrl+C 退出。关闭本窗口后页面也会停止服务。")
    print("-" * 56)
    print("  首次使用：点「从游戏同步官方记录」按钮")
    print("  需要本机已启动过《白银之城》并登录国服账号。")
    print()

    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        print("\n正在关闭…")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
