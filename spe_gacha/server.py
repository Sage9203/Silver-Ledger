# -*- coding: utf-8 -*-
"""Small local HTTP server (stdlib only) exposing the stats app and its JSON API."""
from __future__ import annotations

import json
import mimetypes
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, event_ocr, events, he_sdk
from .backups import BackupError
from .he_sdk import POOL_DEFS, POOL_ORDER, SessionError
from .stats import CRYSTALS_PER_PULL, compute_all
from .exchange import ITEMS, decode, export_spgf
from .store import InputError, Store, parse_csv

MAX_BODY = 8 * 1024 * 1024


def positive_id(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise InputError("无效的档案或记录编号")
    return value


def display_settings(data):
    if (not isinstance(data, dict) or data.get("theme") not in ("dark", "light", "system")
            or not isinstance(data.get("compact"), bool)):
        raise InputError("请选择有效的外观设置")
    return {"theme": data["theme"], "compact": data["compact"]}


class App:
    """Application state: one SQLite store + static assets + API operations."""

    def __init__(self, root_dir: str):
        self.root_dir = os.path.abspath(root_dir)
        self.web_dir = os.path.join(self.root_dir, "web")
        self.db_path = os.environ.get("SPE_GACHA_DB") or os.path.join(self.root_dir, "data", "gacha.db")
        self.store = Store(self.db_path)
        # The desktop server uses a different port on each launch.
        self.display_path = Path(self.db_path).with_suffix(".display.json")
        self.display = {"theme": "system", "compact": False}
        try:
            self.display = display_settings(json.loads(self.display_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        self.write_token = secrets.token_urlsafe(32)
        self.sync_lock = threading.Lock()

    # ------------------------------------------------------------- helpers
    def state(self, account_id: int | None = None) -> dict:
        accounts, account_id, pulls, times, attempts = self.store.snapshot(account_id)
        if accounts:
            stats = compute_all(pulls)
            # newest first: same-time entries keep API order (seen_order asc = newest first)
            records = [
                {"id": p["id"], "poolId": p["pool_id"], "poolName": p["pool_name"], "itemType": p["item_type"],
                 "itemName": p["item_name"], "rarity": p["rarity"],
                 "isUp": None if p["up_unknown"] else bool(p["is_up"] and p["rarity"] >= 4 and POOL_DEFS.get(p["pool_id"], {}).get("up")),
                 "pulledAt": p["pulled_at"], "level": p["level"], "source": p["source"]}
                for p in reversed(pulls)
            ]
        else:
            account_id = None
            stats = compute_all([], POOL_ORDER)
            records = []

        accent_accounts = []
        for a in accounts:
            name = a["display_name"]
            if a["role_id"]:
                name = name.replace(a["role_id"], "…" + a["role_id"][-4:])
            accent_accounts.append({
                "id": a["id"], "displayName": name, "createdAt": a["created_at"], "lastSyncAt": a["last_sync_at"],
                "hasUid": bool(a["role_id"]), "pulls": a["pulls"], "fiveStars": a["five_stars"],
            })

        return {
            "ok": True,
            "version": __version__,
            "accounts": accent_accounts,
            "activeAccountId": account_id,
            "event": events.state(self.store, account_id),
            "display": self.display,
            "stats": stats,
            "records": records,
            "writeToken": self.write_token,
            "poolSync": times,
            "backups": self.store.backups.history(),
            "backupWarning": self.store.backup_warning,
            "poolAttempts": attempts,
            "items": ITEMS,
            "poolDefs": [
                {"poolId": pid, **{k: v for k, v in POOL_DEFS[pid].items()}}
                for pid in POOL_ORDER
            ],
            "crystalsPerPull": CRYSTALS_PER_PULL,
        }

    def sync(self) -> dict:
        if not self.sync_lock.acquire(blocking=False):
            return {"ok": False, "error": "已有同步正在进行"}
        try:
            return self._sync()
        finally:
            self.sync_lock.release()

    def _sync(self):
        try:
            session = he_sdk.load_session()
        except SessionError as exc:
            return {"ok": False, "error": str(exc)}
        account_id = self.store.ensure_official_account(session.server_id, session.role_id)
        try:
            result = he_sdk.sync_all(session)
        except SessionError as exc:
            return {"ok": False, "error": str(exc), "accountId": account_id}
        except Exception:
            return {"ok": False, "error": "同步失败，请检查网络或客户端版本"}

        pools_summary = []
        errors = dict(result["errors"])
        attempts = []
        total = 0
        for pid in POOL_ORDER:
            rows = result["pools"].get(pid)
            if rows is None:
                attempts.append((pid, None, errors.get(pid, "本次未读取")))
                continue
            try:
                merged = self.store.merge_official(account_id, pid, rows, summary=True)
            except InputError as exc:
                errors[pid] = f"本地合并失败：{exc}"
            except sqlite3.Error:
                errors[pid] = "本地数据库写入失败"
            if pid in errors:
                attempts.append((pid, None, errors[pid]))
                continue
            attempts.append((pid, len(rows), None))
            total += len(rows)
            pools_summary.append({"poolId": pid, "poolName": POOL_DEFS[pid]["name"], "fetched": len(rows),
                                  "inserted": merged["inserted"], "conflicts": merged["conflicts"]})
        self.store.save_attempts(account_id, attempts)
        if len(pools_summary) == len(POOL_ORDER):
            self.store.touch_sync(account_id)
        ok = bool(pools_summary)
        out = {"ok": ok, "accountId": account_id, "totalFetched": total, "pools": pools_summary,
               "errors": [f"{POOL_DEFS[pid]['name']}：{msg}" for pid, msg in errors.items()]}
        if not ok:
            out["error"] = "本次未能更新记录，请查看同步详情"
        elif len(pools_summary) < len(POOL_ORDER):
            out["warning"] = "部分卡池未更新"
        self.store.auto_backup()
        return out


# --------------------------------------------------------------------------- HTTP handler


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "SilverPalaceGachaStats/" + __version__

        # ---- low-level helpers
        def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _json(self, obj, status: int = 200):
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self._send(status, data, "application/json; charset=utf-8")

        def _error(self, message: str, status: int = 400, **extra):
            self._json({"ok": False, "error": message, **extra}, status)

        def _allowed_host(self):
            port = self.server.server_port
            return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def _read_json(self) -> dict:
            length = self.headers.get("Content-Length", "")
            if not length.isdecimal() or len(length) > 9 or self.headers.get("Transfer-Encoding"):
                raise InputError("请求长度无效")
            n = int(length)
            if not 0 < n <= MAX_BODY:
                raise InputError("请求长度超出限制")
            raw = self.rfile.read(n)
            try:
                data = json.loads(raw.decode("utf-8"))
            except Exception as exc:  # noqa: BLE001
                raise InputError("无效的 JSON 请求体") from exc
            if not isinstance(data, dict):
                raise InputError("JSON 请求体必须是一个对象")
            return data

        def log_message(self, fmt, *args):  # quieter console
            # uncomment for debugging:
            # super().log_message(fmt, *args)
            pass

        # ---- static files
        def _serve_static(self, rel: str):
            if rel == "brand":
                local = "local-brand/wuning.png"
                rel = local if os.path.isfile(os.path.join(app.web_dir, local)) else "ledger.svg"
            rel = rel.lstrip("/")
            full = os.path.abspath(os.path.join(app.web_dir, rel))
            if not full.startswith(app.web_dir + os.sep) and full != app.web_dir:
                self._error("forbidden", 403)
                return
            if not os.path.isfile(full):
                self._error("not found", 404)
                return
            ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype += "; charset=utf-8"
            with open(full, "rb") as f:
                self._send(200, f.read(), ctype)

        # ---- GET
        def do_GET(self):
            if not self._allowed_host() or self.headers.get("Sec-Fetch-Site") == "cross-site":
                return self._error("请求来源无效", 403)
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)
            try:
                if path in ("/", "/index.html"):
                    self._serve_static("index.html")
                elif path.startswith("/static/"):
                    self._serve_static(path[len("/static/"):])
                elif path == "/api/state":
                    aid = qs.get("accountId", [None])[0]
                    try:
                        account_id = int(aid) if aid not in (None, "") else None
                    except ValueError:
                        return self._error("无效的档案编号", 400)
                    try:
                        self._json(app.state(account_id))
                    except KeyError:
                        self._error("档案已不存在", 404)
                elif path == "/api/health":
                    self._json({"ok": True, "version": __version__})
                elif path == "/api/export":
                    try:
                        account_id = int(qs.get("accountId", ["0"])[0])
                    except ValueError:
                        account_id = 0
                    fmt = (qs.get("format", ["json"])[0] or "json").lower()
                    if app.store.get_account(account_id) is None:
                        self._error("账号不存在", 404)
                        return
                    if fmt == "csv":
                        text = app.store.export_csv(account_id)
                        data = ("\ufeff" + text).encode("utf-8")
                        kind = "text/csv; charset=utf-8"
                        fname = "silverpalace-gacha-%s.csv" % account_id
                    else:
                        payload = app.store.export_payload(account_id)
                        data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
                        kind = "application/json; charset=utf-8"
                        fname = "silverpalace-gacha-%s.json" % account_id
                    self._send(200, data, kind, {"Content-Disposition": 'attachment; filename="%s"' % fname})
                else:
                    self._error("not found", 404)
            except Exception:
                self._error("本地服务内部错误，请重试", 500)

        # ---- POST
        def do_POST(self):
            if (not self._allowed_host() or self.headers.get("Origin") != "http://" + self.headers["Host"]
                    or self.headers.get("X-Write-Token") != app.write_token):
                return self._error("来源或会话无效，请重新加载页面", 403)
            if self.headers.get_content_type() != "application/json":
                return self._error("需要 JSON 请求", 415)
            path = urllib.parse.urlparse(self.path).path
            try:
                data = self._read_json()
            except InputError as exc:
                self._error(str(exc), 400)
                return
            if path == "/api/event/analyze":
                try:
                    self._json({"ok": True, **events.analyze(data.get("owned"), data.get("target"))})
                except InputError as exc:
                    self._error(str(exc), 400)
                return
            # Keep the gate closed on exit so no new write races shutdown.
            if not app.sync_lock.acquire(blocking=False):
                return self._error("正在同步或保存数据，请稍后再试", 409)
            try:
                if self.headers.get("X-Write-Token") != app.write_token:
                    return self._error("账簿已恢复，请刷新页面", 403)
                if path == "/api/exit":
                    try:
                        self._json({"ok": True})
                    finally:
                        self.server.shutdown()
                elif path == "/api/display":
                    settings = display_settings(data)
                    temp = app.display_path.with_suffix(".tmp")
                    temp.write_text(json.dumps(settings), encoding="utf-8")
                    temp.replace(app.display_path)
                    app.display = settings
                    self._json({"ok": True})
                elif path == "/api/sync":
                    self._json(app._sync())
                elif path == "/api/event/ocr":
                    self._json({"ok": True, "rows": event_ocr.recognize(data.get("image"))})
                elif path == "/api/event/save":
                    aid = positive_id(data.get("accountId"))
                    if not app.store.get_account(aid):
                        raise InputError("请选择有效档案。")
                    events.check_rows(data.get("rows"))
                    app.store.save_event(aid, *events.EVENT, data["rows"], data.get("previous"))
                    self._json({"ok": True})
                elif path == "/api/backups/create":
                    app.store.backup()
                    self._json({"ok": True, "backups": app.store.backups.history()})
                elif path == "/api/backups/open":
                    folder = app.store.backups.folder
                    folder.mkdir(parents=True, exist_ok=True)
                    os.startfile(str(folder))
                    self._json({"ok": True})
                elif path == "/api/backups/restore":
                    preview = data.get("confirm") is not True
                    summary = app.store.restore(data.get("id"), preview=preview)
                    if not preview:
                        app.write_token = secrets.token_urlsafe(32)
                    self._json({"ok": True, **summary})
                elif path == "/api/accounts":
                    name = str(data.get("displayName") or "").strip()
                    if not name:
                        raise InputError("档案名称不能为空")
                    aid = app.store.create_manual_account(name)
                    self._json({"ok": True, "accountId": aid})
                elif path == "/api/accounts/delete":
                    aid = positive_id(data.get("accountId"))
                    if app.store.get_account(aid) is None:
                        raise InputError("账号不存在")
                    app.store.delete_account(aid)
                    self._json({"ok": True})
                elif path == "/api/records/add":
                    aid = positive_id(data.get("accountId"))
                    if app.store.get_account(aid) is None:
                        raise InputError("请先选择或创建账号")
                    pid = data.get("poolId")
                    if str(pid) not in POOL_DEFS:
                        raise InputError("未知卡池")
                    if not str(data.get("itemName") or "").strip():
                        raise InputError("请输入名称")
                    rec = {
                        "pool_id": str(pid), "item_name": data.get("itemName"),
                        "item_type": data.get("itemType"), "rarity": data.get("rarity", 3),
                        "is_up": data.get("isUp"), "pulled_at": data.get("pulledAt"),
                    }
                    if not rec["pulled_at"]:
                        raise InputError("请输入时间（YYYY-MM-DD HH:MM:SS）")
                    new_id = app.store.add_manual(aid, rec)
                    app.store.auto_backup()
                    self._json({"ok": True, "id": new_id})
                elif path == "/api/records/delete":
                    pid = positive_id(data.get("id"))
                    ok = app.store.delete_pull(positive_id(data.get("accountId")), pid)
                    self._json({"ok": ok})
                elif path == "/api/spgf":
                    aid = positive_id(data.get("accountId"))
                    if not app.store.get_account(aid):
                        raise InputError("请先选择档案")
                    self._json({"ok": True, "file": export_spgf(app.store.export_payload(aid), data.get("uid"))})
                elif path == "/api/import":
                    aid = positive_id(data.get("accountId"))
                    target = app.store.get_account(aid)
                    if target is None:
                        raise InputError("请先选择或创建账号")
                    fmt = str(data.get("format") or "json").lower()
                    text = str(data.get("text") or "")
                    binding, label = None, ""
                    if fmt == "csv":
                        records = parse_csv(text)
                    else:
                        try:
                            payload = json.loads(text)
                        except ValueError:
                            raise InputError("无法解析 JSON 文件") from None
                        records, binding, label = decode(payload, data.get("selection"))
                    if not records:
                        raise InputError("没有解析到任何抽卡记录（请确认 JSON/CSV 格式）")
                    res = app.store.import_records(aid, records, preview=data.get("preview") is True, binding=binding)
                    res["label"] = label
                    if binding and not target["role_id"]:
                        res["label"] += " 确认后此档案将关联文件中的账号。"
                    if data.get("preview") is not True:
                        app.store.auto_backup()
                    self._json({"ok": True, **res})
                elif path == "/api/accounts/rename":
                    aid = positive_id(data.get("accountId"))
                    name = str(data.get("displayName") or "").strip()
                    if not name:
                        raise InputError("名称不能为空")
                    app.store.rename_account(aid, name)
                    self._json({"ok": True})
                else:
                    self._error("not found", 404)
            except (SessionError, InputError, BackupError) as exc:
                self._error(str(exc), 400)
            except (OSError, sqlite3.Error):
                self._error("操作未完成，请检查备份文件、磁盘空间和读写权限。", 500)
            except (ValueError, KeyError, TypeError, OverflowError):
                self._error("请求参数无效", 400)
            except Exception:
                self._error("本地服务内部错误，请重试", 500)
            finally:
                if path != "/api/exit":
                    app.sync_lock.release()

    return Handler


def make_server(app: App, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    if host not in ("127.0.0.1", "localhost"):
        raise InputError("仅支持本机回环地址")
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    httpd.daemon_threads = True
    return httpd
