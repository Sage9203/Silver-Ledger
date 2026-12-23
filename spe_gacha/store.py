# -*- coding: utf-8 -*-
"""SQLite storage for Silver Palace gacha records."""
from __future__ import annotations

import csv
import io
import json
import os
import sqlite3
import threading
import uuid
from collections import defaultdict, deque
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone

from .backups import VERSION, BackupError, Backups, validate
from .he_sdk import LEVEL_IS_UP, LEVEL_RARITY, POOL_DEFS

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL UNIQUE,
    server_id TEXT NOT NULL DEFAULT '',
    role_id TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_sync_at TEXT
);

CREATE TABLE IF NOT EXISTS pulls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    pool_id TEXT NOT NULL,
    pool_name TEXT NOT NULL DEFAULT '',
    item_type TEXT NOT NULL DEFAULT '',
    item_name TEXT NOT NULL,
    level INTEGER NOT NULL DEFAULT 0,
    rarity INTEGER NOT NULL DEFAULT 3,
    is_up INTEGER NOT NULL DEFAULT 0,
    pulled_at TEXT NOT NULL,
    seen_order INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'official',
    imported_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS event_draws (
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    event_id TEXT NOT NULL,
    edition TEXT NOT NULL,
    position INTEGER NOT NULL,
    prize TEXT NOT NULL,
    drawn_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(account_id,event_id,edition,position),
    UNIQUE(account_id,event_id,edition,prize)
);

CREATE TABLE IF NOT EXISTS pool_attempt (
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    pool_id TEXT NOT NULL,
    fetched INTEGER,
    error TEXT,
    PRIMARY KEY(account_id,pool_id)
);

CREATE TABLE IF NOT EXISTS pool_sync (
    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    pool_id TEXT NOT NULL,
    synced_at TEXT NOT NULL,
    PRIMARY KEY(account_id,pool_id)
);

CREATE INDEX IF NOT EXISTS idx_pulls_account_pool ON pulls(account_id, pool_id, pulled_at);
CREATE INDEX IF NOT EXISTS idx_pulls_account ON pulls(account_id);
"""


BEIJING = timezone(timedelta(hours=8))


def now_str() -> str:
    return datetime.now(BEIJING).strftime("%Y-%m-%d %H:%M:%S")


def normalize_level(rarity: int, is_up: bool) -> int:
    if rarity <= 3:
        return 0
    if rarity == 4:
        return 2 if is_up else 1
    return 4 if is_up else 3


def pool_name(pool_id: str) -> str:
    return POOL_DEFS.get(str(pool_id), {}).get("name", str(pool_id))


class InputError(ValueError):
    """Validation message safe to show to the local user."""


def parse_flag(value) -> bool:
    if value is None:
        return False
    flag = str(value).strip().lower()
    if flag in ("1", "true"):
        return True
    if flag in ("0", "false", ""):
        return False
    raise InputError("UP 标记应为 0/1 或 true/false")


def parse_time(value) -> str:
    text = str(value or "").strip().replace("/", "-")
    if len(text) < 16 or text[10] not in (" ", "T"):
        raise InputError("时间需要包含日期和时分")
    try:
        dt = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
        if dt.tzinfo:
            dt = dt.astimezone(BEIJING)
        if dt.microsecond or dt.year < 1000:
            raise ValueError
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError):
        raise InputError("无效日期或时间，请使用 YYYY-MM-DD HH:MM:SS") from None


def parse_record(raw: dict) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("item_name") or raw.get("name") or "").strip()
    pid = str(raw.get("pool_id") or raw.get("pool") or raw.get("poolId") or "").strip()
    if not pid:
        pid = next((k for k, v in POOL_DEFS.items() if v["name"] == raw.get("pool_name")), "")
    date = raw.get("pulled_at") or raw.get("date") or raw.get("time")
    if not name or not date or not pid:
        return None
    if pid not in POOL_DEFS:
        raise InputError("未知卡池")
    definition = POOL_DEFS[pid]
    level = raw.get("level")
    stars = raw.get("rarity")
    if stars in (None, ""):
        stars = raw.get("rarity_num")
    up = raw.get("is_up")
    if level not in (None, ""):
        if str(level) not in ("0", "1", "2", "3", "4"):
            raise InputError("无法识别记录中的星级编码")
        level = int(level)
        rarity, is_up = LEVEL_RARITY[level], LEVEL_IS_UP[level]
        if stars not in (None, "") and str(stars) != str(rarity):
            raise InputError("星级与记录中的编码不符")
        if up not in (None, "") and parse_flag(up) != is_up:
            raise InputError("UP 标记与星级编码不符")
    else:
        if str(stars) not in ("3", "4", "5"):
            raise InputError("星级应为 3、4 或 5")
        rarity, is_up = int(stars), parse_flag(up)
        level = normalize_level(rarity, is_up)
    if is_up and (rarity == 3 or not definition["up"]):
        raise InputError("该卡池或星级不支持 UP")
    kind = str(raw.get("item_type") or raw.get("item_type_name") or raw.get("type") or "").strip()
    if not kind:
        kind = "动机" if rarity == 3 or definition["kind"] == "motive" else "角色"
    order = raw.get("seen_order")
    if order in (None, ""):
        order = None
    else:
        try:
            order = int(str(order))
            if abs(order) > 2**53:
                raise ValueError
        except ValueError:
            raise InputError("同秒位置无效") from None
    unknown = parse_flag(raw.get("up_unknown"))
    if unknown and (is_up or rarity == 3 or not definition["up"]):
        raise InputError("UP 状态冲突")
    meta = raw.get("exchange") or ""
    if meta:
        try:
            fields = json.loads(meta)
            if not isinstance(fields, dict) or any(
                not (k in ("item_id", "raw_item_id", "remote_id", "banner_id") and isinstance(v, str)
                     or k == "is_manual_override" and type(v) is bool
                     or k == "seq_in_batch" and type(v) is int and v >= 0
                     or k == "source_order" and type(v) is int) for k, v in fields.items()
            ):
                raise ValueError
        except (TypeError, ValueError):
            raise InputError("交换标识无效") from None
    return dict(up_unknown=int(unknown), exchange=meta, pool_id=pid, pool_name=definition["name"], item_name=name, item_type=kind,
                level=level, rarity=rarity, is_up=int(is_up), pulled_at=parse_time(date), seen_order=order,
                gap_before=int(parse_flag(raw.get("gap_before", False))),
                order_unknown=int(parse_flag(raw.get("order_unknown", False))))


def _identity(row):
    # Within one account, pool and second. Each occurrence is consumed at most once.
    return row["item_name"], row["item_type"], row["level"]


class Store:
    def __init__(self, db_path: str):
        self.db_path = os.path.abspath(db_path)
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self._lock = threading.RLock()
        self.backups = Backups(self.db_path)
        self.backup_warning = None
        self._init_schema()
        self.auto_backup()

    # --------------------------------------------------------------- basic
    @contextmanager
    def _connect(self):
        """Yield a connection and always close it (sqlite3's own context manager does not close)."""
        con = sqlite3.connect(self.db_path, timeout=15)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        try:
            yield con
        finally:
            con.close()

    @staticmethod
    def _migrate(con):
        con.executescript("BEGIN IMMEDIATE;\n" + SCHEMA)
        columns = {row[1] for row in con.execute("PRAGMA table_info(pulls)")}
        for field in ("gap_before", "order_unknown", "up_unknown"):
            if field not in columns:
                con.execute(f"ALTER TABLE pulls ADD COLUMN {field} INTEGER NOT NULL DEFAULT 0")
        if "exchange" not in columns:
            con.execute("ALTER TABLE pulls ADD COLUMN exchange TEXT NOT NULL DEFAULT ''")
        con.execute(f"PRAGMA user_version={VERSION}")
        validate(con)
        con.commit()

    def _init_schema(self):
        with self._lock, self._connect() as con:
            if con.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                if validate(con) == VERSION:
                    return
                self.backups.save(con, "upgrade")
            self._migrate(con)

    def auto_backup(self, kind="daily"):
        try:
            self.backup(kind)
            self.backup_warning = None
        except (OSError, sqlite3.Error, BackupError):
            self.backup_warning = "自动备份未完成，请检查磁盘空间和文件权限。"

    def backup(self, kind="manual"):
        with self._lock, self._connect() as con:
            return self.backups.save(con, kind)

    def restore(self, name, *, preview=True):
        with self._lock, closing(sqlite3.connect(":memory:")) as stage:
            if self.backups.read(name, stage) < VERSION:
                self._migrate(stage)
            counts = dict(accounts=stage.execute("SELECT count(*) FROM accounts").fetchone()[0],
                          pulls=stage.execute("SELECT count(*) FROM pulls").fetchone()[0])
            counts["events"] = stage.execute("SELECT count(*) FROM event_draws").fetchone()[0]
            if not preview:
                with self._connect() as live:
                    self.backups.save(live, "restore")
                    # SQLite's backup API writes the entire destination in one transaction.
                    stage.backup(live)
            return counts

    # --------------------------------------------------------------- accounts
    def event_rows(self, account_id, event, edition):
        with self._lock, self._connect() as con:
            return [dict(row) for row in con.execute(
                "SELECT prize AS name, drawn_at AS time FROM event_draws "
                "WHERE account_id=? AND event_id=? AND edition=? ORDER BY position",
                (account_id, event, edition))]

    def save_event(self, account_id, event, edition, rows, previous):
        with self._lock:
            current = self.event_rows(account_id, event, edition)
            if current == rows:
                return
            if current != previous:
                raise InputError("活动记录已变化，请刷新后重新核对。")
            key = (account_id, event, edition)
            with self._connect() as con:
                con.execute("DELETE FROM event_draws WHERE account_id=? AND event_id=? AND edition=?", key)
                con.executemany("INSERT INTO event_draws(account_id,event_id,edition,position,prize,drawn_at) "
                                "VALUES(?,?,?,?,?,?)",
                                [(*key, i, r["name"], r["time"]) for i, r in enumerate(rows, 1)])
                con.commit()
            self.auto_backup("event")

    def list_accounts(self) -> list[dict]:
        with self._lock, self._connect() as con:
            return self._accounts(con)

    def snapshot(self, account_id):
        with self._lock, self._connect() as con:
            con.execute("BEGIN")
            accounts = self._accounts(con)
            if not accounts:
                if account_id is not None:
                    raise KeyError("unknown account")
                return [], None, [], {}, {}
            if account_id is None:
                account_id = accounts[0]["id"]
            if not any(a["id"] == account_id for a in accounts):
                raise KeyError("unknown account")
            pulls = [dict(r) for r in con.execute(
                "SELECT * FROM pulls WHERE account_id=? ORDER BY pulled_at,seen_order DESC,id", (account_id,))]
            times = dict(con.execute("SELECT pool_id,synced_at FROM pool_sync WHERE account_id=?", (account_id,)))
            attempts = {r["pool_id"]: {"fetched": r["fetched"], "error": r["error"]}
                        for r in con.execute("SELECT * FROM pool_attempt WHERE account_id=?", (account_id,))}
            return accounts, account_id, pulls, times, attempts

    def save_attempts(self, account_id, attempts):
        with self._lock, self._connect() as con:
            con.executemany("INSERT OR REPLACE INTO pool_attempt VALUES (?,?,?,?)",
                            [(account_id, pid, count, error) for pid, count, error in attempts])
            con.commit()

    @staticmethod
    def _accounts(con):
        rows = con.execute(
            """SELECT a.*,
                      (SELECT COUNT(*) FROM pulls p WHERE p.account_id = a.id) AS pulls,
                      (SELECT COUNT(*) FROM pulls p WHERE p.account_id = a.id AND p.rarity = 5) AS five_stars
               FROM accounts a ORDER BY a.id"""
        ).fetchall()
        return [dict(r) for r in rows]

    def get_account(self, account_id: int) -> dict | None:
        with self._lock, self._connect() as con:
            row = con.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            return dict(row) if row else None

    def ensure_official_account(self, server_id: str, role_id: str) -> int:
        key = "%s:%s" % (server_id, role_id)
        with self._lock, self._connect() as con:
            row = con.execute("SELECT id FROM accounts WHERE key = ?", (key,)).fetchone()
            if row:
                return int(row["id"])
            display = "国服档案 · 尾号 " + role_id[-4:]
            cur = con.execute(
                "INSERT INTO accounts(key, server_id, role_id, display_name, created_at) VALUES (?,?,?,?,?)",
                (key, server_id, role_id, display, now_str()),
            )
            con.commit()
            return int(cur.lastrowid)

    def create_manual_account(self, display_name: str, server_id: str = "", role_id: str = "") -> int:
        name = display_name.strip()
        if not name:
            raise InputError("档案名称不能为空")
        key = "manual:" + uuid.uuid4().hex[:12]
        with self._lock, self._connect() as con:
            cur = con.execute(
                "INSERT INTO accounts(key, server_id, role_id, display_name, created_at) VALUES (?,?,?,?,?)",
                (key, str(server_id), str(role_id), name, now_str()),
            )
            con.commit()
            return int(cur.lastrowid)

    def rename_account(self, account_id, name):
        with self._lock, self._connect() as con:
            cur = con.execute("UPDATE accounts SET display_name=? WHERE id=?", (name, account_id))
            if not cur.rowcount:
                raise InputError("档案不存在")
            con.commit()

    def touch_sync(self, account_id: int):
        with self._lock, self._connect() as con:
            con.execute("UPDATE accounts SET last_sync_at = ? WHERE id = ?", (now_str(), account_id))
            con.commit()

    def delete_account(self, account_id: int):
        with self._lock, self._connect() as con:
            self.backups.save(con, "delete")
            con.execute("DELETE FROM pulls WHERE account_id = ?", (account_id,))
            con.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
            con.commit()

    # --------------------------------------------------------------- reads
    def get_pulls(self, account_id: int, pool_id: str | None = None) -> list[dict]:
        q = "SELECT * FROM pulls WHERE account_id = ?"
        args: list = [account_id]
        if pool_id is not None:
            q += " AND pool_id = ?"
            args.append(pool_id)
        q += " ORDER BY pulled_at ASC, seen_order DESC, id ASC"
        with self._lock, self._connect() as con:
            return [dict(r) for r in con.execute(q, args).fetchall()]

    def get_pulls_newest(self, account_id: int, limit: int | None = None) -> list[dict]:
        q = "SELECT * FROM pulls WHERE account_id = ? ORDER BY pulled_at DESC, seen_order ASC, id DESC"
        args: list = [account_id]
        if limit:
            q += " LIMIT ?"
            args.append(limit)
        with self._lock, self._connect() as con:
            return [dict(r) for r in con.execute(q, args).fetchall()]

    def _merge(self, account_id, records, source, preview=False, pool_id=None, binding=None):
        """Match occurrences per second, never delete history. Caller supplies chronological rows."""
        groups = defaultdict(list)
        for row in records:
            groups[row["pool_id"], row["pulled_at"]].append(row)
        official = source == "official"
        inserted = skipped = conflicts = 0
        updated = set()
        ts = now_str()
        with self._lock, self._connect() as con:
            if preview:
                con.execute("PRAGMA query_only = ON")
            con.execute("BEGIN IMMEDIATE" if not preview else "BEGIN")
            if binding:
                server, uid = binding
                target = con.execute("SELECT * FROM accounts WHERE id=?", (account_id,)).fetchone()
                if target["role_id"]:
                    regional = server == "cn" and not target["key"].startswith("manual:")
                    if regional and con.execute(
                            "SELECT 1 FROM accounts WHERE role_id=? AND server_id<>? AND key NOT LIKE 'manual:%'",
                            (uid, target["server_id"])).fetchone():
                        raise InputError("多个服务器使用相同 UID，请新建独立档案导入")
                    if uid != target["role_id"] or (server != target["server_id"] and not regional):
                        raise InputError("文件所属账号或区服不同，请切换或新建档案")
                elif server == "unspecified" and con.execute(
                        "SELECT 1 FROM pulls WHERE account_id=? LIMIT 1", (account_id,)).fetchone():
                    raise InputError("文件未注明区服，请新建空白档案导入")
                elif not preview:
                    con.execute("UPDATE accounts SET server_id=?,role_id=? WHERE id=?", (*binding, account_id))
            existing = defaultdict(list)
            saved_dates = defaultdict(set)
            for old in con.execute(
                "SELECT * FROM pulls WHERE account_id=? ORDER BY seen_order DESC,id", (account_id,)
            ):
                key = old["pool_id"], old["pulled_at"]
                if source == "import" and not preview:
                    saved_dates[old["pool_id"]].add(old["pulled_at"])
                if key in groups:
                    existing[key].append(dict(old))
                elif (official and records and old["source"] == "official" and old["pool_id"] == pool_id
                      and old["pulled_at"] >= records[0]["pulled_at"]):
                    raise InputError("本次同步缺少部分已有记录，已保留原数据")
            # Adjacent seconds need a common snapshot, regardless of file order.
            for pid, saved in saved_dates.items():
                incoming = {date for pool, date in groups if pool == pid}
                if not incoming:
                    continue
                dates = sorted(saved | incoming)
                for left, right in zip(dates, dates[1:]):
                    if (left in saved and right in saved) or (left in incoming and right in incoming):
                        continue
                    if right in incoming:
                        for row in groups[pid, right]:
                            row["gap_before"] = 1
                    else:
                        con.execute("UPDATE pulls SET gap_before=1 WHERE account_id=? AND pool_id=? AND pulled_at=?",
                                    (account_id, pid, right))
            for key, batch in groups.items():
                old_rows = existing[key]
                available = defaultdict(deque)
                for old in sorted(old_rows, key=lambda x: x["source"] != "official"):
                    available[_identity(old), old['up_unknown']].append(old)
                explicit = all(r["seen_order"] is not None for r in batch)
                if explicit:
                    batch.sort(key=lambda r: -r["seen_order"])
                    # Legacy imports can have tied positions. Use their file order as a tie-breaker.
                    if len({r["seen_order"] for r in batch}) != len(batch):
                        explicit = False
                # Reserve exact UP matches before reconciling missing flags.
                matches = [None] * len(batch)
                for i, row in enumerate(batch):
                    copies = available[_identity(row), row["up_unknown"]]
                    if copies:
                        matches[i] = copies.popleft()
                for i, row in enumerate(batch):
                    if matches[i] or row["rarity"] == 3 or source == "manual":
                        continue
                    for up in (False, True):
                        key_id = (row["item_name"], row["item_type"], normalize_level(row["rarity"], up))
                        copies = available[key_id, 1 - row["up_unknown"]]
                        if copies:
                            old = matches[i] = copies.popleft()
                            if row["up_unknown"]:
                                row.update(level=old["level"], is_up=old["is_up"], up_unknown=0)
                            else:
                                updated.add(old["id"])
                                old.update(level=row["level"], is_up=row["is_up"], up_unknown=0)
                                if not preview:
                                    con.execute("UPDATE pulls SET level=?,is_up=?,up_unknown=0 WHERE id=?",
                                                (row["level"], row["is_up"], old["id"]))
                            break
                if source == "import":
                    for row, old in zip(batch, matches):
                        if old and row["exchange"]:
                            saved = json.loads(old["exchange"] or "{}")
                            merged = json.loads(row["exchange"]) | saved
                            if merged != saved:
                                updated.add(old["id"])
                                if not preview:
                                    con.execute("UPDATE pulls SET exchange=? WHERE id=?",
                                                (json.dumps(merged, ensure_ascii=False), old["id"]))
                        if old and (row["order_unknown"] > old["order_unknown"] or row["gap_before"] > old["gap_before"]):
                            updated.add(old["id"])
                            if preview:
                                continue
                            con.execute("UPDATE pulls SET order_unknown=max(order_unknown, ?), "
                                        "gap_before=max(gap_before, ?) WHERE id=?",
                                        (row["order_unknown"], row["gap_before"], old["id"]))
                extras = [r for copies in available.values() for r in copies]
                if official and any(r["source"] == "official" for r in extras):
                    raise InputError("官方同秒记录不完整或有变动，已保留原数据")
                if old_rows and (official or (explicit and not extras and len(batch) == len(old_rows))):
                    # Compare occurrences in sequence, including repeated identical items.
                    ordered = iter(_identity(row) for row in batch)
                    if any(_identity(old) not in ordered for old in old_rows if old["source"] == "official" or (not extras and len(batch) == len(old_rows))):
                        if extras or len(batch) != len(old_rows):
                            raise InputError("同秒顺序有变，无法合并新增记录，已保留原数据")
                        if source == "import":
                            updated.update(old["id"] for old in old_rows if not old["order_unknown"])
                        if not preview:
                            # A complete official match confirms membership, not the disputed order.
                            con.execute("UPDATE pulls SET order_unknown=1, "
                                        "source=CASE WHEN ? THEN 'official' ELSE source END "
                                        "WHERE account_id=? AND pool_id=? AND pulled_at=?",
                                        (official, account_id, *key))
                        conflicts += 1
                        skipped += len(batch)
                        continue
                if (official and not extras and len(batch) == len(old_rows)
                        and all(old["source"] == "official" and _identity(old) == _identity(row)
                                for old, row in zip(old_rows, batch))):
                    # Keep existing v1 sort keys stable for partial restores from pre-sync backups.
                    skipped += len(batch)
                    continue
                if source == "manual" and matches[0] is not None:
                    raise InputError("同秒已有相同记录，未重复添加。若确有多份，请整组导入")
                # Complete snapshots restore v1 array order. A fragment with explicit
                # order retains the original sort keys, including holes from deletions.
                complete = not extras and len(batch) > len(old_rows)
                if complete and not official:
                    # A larger import may fill holes but must respect the saved sequence.
                    ordered = iter(_identity(row) for row in batch)
                    if any(_identity(old) not in ordered for old in old_rows):
                        raise InputError("备份顺序与已有记录冲突，请核对同秒记录")
                floor = min((o["seen_order"] for o in old_rows), default=1) - 1
                if preview:
                    new = sum(old is None for old in matches)
                    inserted += new
                    skipped += len(batch) - new
                    conflicts += new if extras else 0
                    continue
                if official:
                    # Unmatched local additions have no reliable slot in an official ten-pull.
                    extra_ids = {r["id"] for r in extras}
                    for pos, old in enumerate((o for o in old_rows if o["id"] in extra_ids), 1):
                        con.execute("UPDATE pulls SET seen_order=? WHERE id=?", (-pos, old["id"]))
                    conflicts += len(extras)
                elif extras and source == "import":
                    conflicts += sum(m is None for m in matches)
                for idx, (row, old) in enumerate(zip(batch, matches)):
                    order = row["seen_order"] if explicit else (len(batch)-1-idx if complete else floor-idx)
                    if old is not None:
                        skipped += 1
                        if official:
                            con.execute("UPDATE pulls SET source='official',seen_order=? WHERE id=?",
                                        (order, old["id"]))
                        elif complete:
                            con.execute("UPDATE pulls SET seen_order=? WHERE id=?", (order, old["id"]))
                        continue
                    cur = con.execute(
                        """INSERT INTO pulls(account_id,pool_id,pool_name,item_type,item_name,level,rarity,is_up,
                                             pulled_at,seen_order,source,imported_at,order_unknown,gap_before,up_unknown,exchange)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (account_id, row["pool_id"], row["pool_name"], row["item_type"], row["item_name"],
                         row["level"], row["rarity"], row["is_up"], row["pulled_at"], order, source, ts, row["order_unknown"], row["gap_before"],
                         row["up_unknown"], row["exchange"]))
                    inserted += 1
                    if source == "manual":
                        manual_id = int(cur.lastrowid)
            if official and records:
                # A window covers its internal boundaries, never the one before its first second.
                start = records[0]["pulled_at"]
                args = (account_id, pool_id, start)
                con.execute("UPDATE pulls SET gap_before=0 WHERE account_id=? AND pool_id=? "
                            "AND pulled_at>? AND pulled_at<=? AND gap_before=1", (*args, records[-1]["pulled_at"]))
                if not existing[pool_id, start] and con.execute(
                    "SELECT 1 FROM pulls WHERE account_id=? AND pool_id=? AND pulled_at<? LIMIT 1", args
                ).fetchone():
                    con.execute("UPDATE pulls SET gap_before=1 WHERE account_id=? AND pool_id=? AND pulled_at=?", args)
            if official:
                con.execute("INSERT OR REPLACE INTO pool_sync VALUES (?,?,?)", (account_id, pool_id, ts))
            con.commit()
        if source == "manual":
            return manual_id
        return dict(inserted=inserted, updated=len(updated), skipped=skipped - len(updated), conflicts=conflicts, invalid=0)

    def merge_official(self, account_id: int, pool_id: str, rows: list[dict], *, summary=False):
        # Newest first, including within a single second. Reject suspect snapshots atomically.
        parsed = official_rows(pool_id, rows)
        result = self._merge(account_id, parsed, "official", pool_id=pool_id)
        return result if summary else len(parsed)

    def add_manual(self, account_id: int, record: dict) -> int:
        rec = parse_record(record)
        if rec is None:
            raise InputError("抽卡记录缺少必要字段")
        rec["seen_order"] = None
        return self._merge(account_id, [rec], "manual")

    def delete_pull(self, account_id: int, pull_id: int) -> bool:
        with self._lock, self._connect() as con:
            # The boundary belongs to the second, or the next surviving second in this pool.
            con.execute("""UPDATE pulls SET gap_before=1 WHERE id=(
                SELECT next.id FROM pulls AS victim JOIN pulls AS next
                  ON next.account_id=victim.account_id AND next.pool_id=victim.pool_id
                 AND next.pulled_at>=victim.pulled_at AND next.id!=victim.id
                WHERE victim.id=? AND victim.account_id=? AND victim.gap_before=1
                ORDER BY next.pulled_at LIMIT 1)""", (pull_id, account_id))
            cur = con.execute("DELETE FROM pulls WHERE id=? AND account_id=?", (pull_id, account_id))
            con.commit()
            return cur.rowcount > 0

    def import_records(self, account_id: int, records: list[dict], *, preview=False, binding=None) -> dict:
        parsed = []
        for index, raw in enumerate(records, 1):
            try:
                rec = parse_record(raw)
                if not rec:
                    raise InputError("缺少必要字段")
                parsed.append(rec)
            except InputError as exc:
                raise InputError(f"第 {index} 条记录错误：{exc}") from None
        with self._lock:
            if parsed and not preview:
                self.backup("import")
            return self._merge(account_id, parsed, "import", preview, binding=binding)

    # --------------------------------------------------------------- export
    def export_payload(self, account_id: int) -> dict:
        acct = self.get_account(account_id)
        if acct is None:
            raise KeyError("account not found")
        rows = self.get_pulls(account_id)
        return {
            "app": "SilverPalaceGachaStats",
            "version": 2,
            "exported_at": now_str(),
            "account": {
                "server_id": acct["server_id"], "role_id": acct["role_id"],
                "display_name": acct["display_name"],
            },
            "records": [
                {
                    "pool_id": r["pool_id"], "pool_name": r["pool_name"], "item_type": r["item_type"],
                    "item_name": r["item_name"], "rarity": r["rarity"], "is_up": bool(r["is_up"]),
                    "level": r["level"], "pulled_at": r["pulled_at"], "source": r["source"], "seen_order": r["seen_order"],
                    "exchange": r["exchange"], "up_unknown": bool(r["up_unknown"]),
                    "order_unknown": bool(r["order_unknown"]), "gap_before": bool(r["gap_before"]),
                }
                for r in rows
            ],
        }

    def export_csv(self, account_id: int) -> str:
        payload = self.export_payload(account_id)
        out = io.StringIO()

        def cell(text):
            if text.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")):
                return "\t" + text
            return text

        w = csv.writer(out, lineterminator="\n", quoting=csv.QUOTE_ALL)
        w.writerow(["pulled_at", "pool_id", "pool_name", "item_type", "item_name", "rarity", "is_up", "level", "source", "seen_order", "order_unknown", "gap_before", "up_unknown", "exchange"])
        for r in payload["records"]:
            w.writerow([r["pulled_at"], r["pool_id"], cell(r["pool_name"]), cell(r["item_type"]), cell(r["item_name"]),
                        r["rarity"], "1" if r["is_up"] else "0", r["level"], r["source"], r["seen_order"], int(r["order_unknown"]), int(r["gap_before"]), int(r["up_unknown"]), r["exchange"]])
        return out.getvalue()


def official_rows(pool_id, rows):
    if not isinstance(rows, list) or pool_id not in POOL_DEFS:
        raise InputError("卡池快照格式无效")
    out = []
    for raw in rows:
        if (not isinstance(raw, dict) or str(raw.get("pool_id", pool_id)) != pool_id
                or raw.get("level") in (None, "") or not raw.get("date")):
            raise InputError("官方记录字段缺失或卡池不符")
        row = parse_record(dict(raw, pool_id=pool_id, seen_order=None))
        if not row or (out and row["pulled_at"] > out[-1]["pulled_at"]):
            raise InputError("官方记录内容或时间顺序异常")
        row["seen_order"] = (out[-1]["seen_order"] + 1
                             if out and row["pulled_at"] == out[-1]["pulled_at"] else 0)
        out.append(row)
    return out[::-1]


def import_payload(payload: dict) -> list[dict]:
    """Accept our JSON export shape (records list) or a plain list; return record dicts."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        if isinstance(payload.get("records"), list):
            return payload["records"]
        # raw official snapshot from research (pools -> {rows:[...]})
        if isinstance(payload.get("pools"), dict):
            out = []
            for pid, data in payload["pools"].items():
                if not isinstance(data, dict):
                    raise InputError("卡池快照格式无效")
                out.extend(official_rows(str(pid), data.get("rows")))
            return out
    return []


def parse_csv(text: str) -> list[dict]:
    try:
        return list(csv.DictReader(io.StringIO(text.lstrip("\ufeff")), strict=True))
    except csv.Error:
        raise InputError("无法解析 CSV，请检查引号及字段长度") from None
