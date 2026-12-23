"""Local SQLite snapshots. Callers hold the store lock across protection and writes."""
from contextlib import closing
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import re
import sqlite3


VERSION = 3
KINDS = {"event": "活动保存后", "daily": "日常自动备份", "manual": "手动备份", "upgrade": "升级前",
         "restore": "恢复前", "delete": "删除档案前", "import": "导入前"}
NAME = re.compile(r"(\d{8}-\d{12})-(event|daily|manual|upgrade|restore|delete|import)\.sqlite")
COLUMNS = {
    "accounts": "id key server_id role_id display_name created_at last_sync_at",
    "pulls": "id account_id pool_id pool_name item_type item_name level rarity is_up pulled_at seen_order source imported_at",
    "pool_sync": "account_id pool_id synced_at",
    "event_draws": "account_id event_id edition position prize drawn_at",
    "pool_attempt": "account_id pool_id fetched error",
}


class BackupError(ValueError):
    pass


def validate(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version > VERSION:
        raise BackupError("此数据库来自更新版本，请先升级白银账簿。")
    if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise BackupError("数据库完整性检查失败，不能用于恢复。")
    objects = db.execute("SELECT type,name FROM sqlite_master WHERE type!='index' AND name NOT LIKE 'sqlite_%'")
    for kind, name in objects:
        if kind != "table" or name not in COLUMNS:
            raise BackupError("数据库结构不兼容，无法恢复。")
    for name, fields in COLUMNS.items():
        columns = {row[1] for row in db.execute(f"PRAGMA table_info({name})")}
        if version < 2 and name == "event_draws" and not columns:
            continue
        if not version and name == "pool_attempt" and not columns:
            continue
        required = set(fields.split())
        if name == "pulls" and version:
            required.update(("order_unknown", "gap_before"))
        if name == 'pulls' and version >= 3:
            required.update(('up_unknown', 'exchange'))
        if not required <= columns:
            raise BackupError("不是兼容的白银账簿数据库，或缺少必要字段。")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise BackupError("备份中的档案和记录不匹配。")
    return version


def fingerprint(db):
    # Exclude last-sync times, diagnostics and other changes caused by a no-op sync.
    digest = sha256()
    for sql in ("SELECT id,key,server_id,role_id,display_name,created_at FROM accounts ORDER BY id",
                "SELECT * FROM pulls ORDER BY id"):
        for row in db.execute(sql):
            digest.update(repr(tuple(row)).encode())
    if db.execute("PRAGMA user_version").fetchone()[0] >= 2:
        for row in db.execute("SELECT * FROM event_draws ORDER BY account_id,event_id,edition,position"):
            digest.update(repr(tuple(row)).encode())
    return digest.digest()


class Backups:
    def __init__(self, path):
        path = Path(path)
        self.folder = path.parent / ("backups" if path.name == "ledger.sqlite" else path.name + ".backups")

    def files(self, kind=None):
        return sorted((p for p in self.folder.glob("*.sqlite") if NAME.fullmatch(p.name)
                       and (not kind or p.stem.endswith("-" + kind)) and not p.is_symlink()), reverse=True)

    def history(self):
        result = []
        try:
            paths = self.files()
        except OSError:
            return []
        for path in paths:
            stamp, kind = NAME.fullmatch(path.name).groups()
            try:
                when = datetime.strptime(stamp, "%Y%m%d-%H%M%S%f")
            except ValueError:
                continue
            result.append(dict(id=path.name, time=when.strftime("%Y-%m-%d %H:%M:%S"), kind=KINDS[kind]))
        return result

    def save(self, db, kind):
        self.folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S%f")
        previous = self.files(kind)
        if kind == "daily":
            if not db.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
                return
            if previous and previous[0].name[:8] == stamp[:8]:
                return
        candidates = self.files() if kind == "daily" else previous
        if kind in ("daily", "import") and candidates:
            try:
                with closing(sqlite3.connect(candidates[0].as_uri() + "?mode=ro", uri=True)) as last:
                    validate(last)
                    if fingerprint(last) == fingerprint(db):
                        return
            except (sqlite3.Error, BackupError):
                pass  # An unreadable old copy must not prevent making a new one.
        path = self.folder / f"{stamp}-{kind}.sqlite"
        temp = path.with_suffix(".tmp")
        try:
            with closing(sqlite3.connect(temp)) as copy:
                db.backup(copy)
                copy.execute("PRAGMA journal_mode=DELETE")
                validate(copy)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
        if kind in ("daily", "import", "delete", "event"):
            for old in previous[9:]:
                old.unlink(missing_ok=True)
        return path.name

    def read(self, name, stage):
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise BackupError("请选择有效的备份。")
        path = self.folder / name
        if not path.is_file() or path.is_symlink():
            raise BackupError("备份已移走或不存在，请刷新列表。")
        try:
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src:
                src.backup(stage)
            stage.execute("PRAGMA trusted_schema=OFF")
            return validate(stage)
        except sqlite3.Error:
            raise BackupError("备份损坏或无法读取，当前账簿未更改。") from None
