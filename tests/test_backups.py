import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from spe_gacha.backups import BackupError
from spe_gacha.stats import compute_all
from spe_gacha.store import Store


class BackupTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "ledger.sqlite"
        self.store = Store(self.path)
        self.a = self.store.create_manual_account("一")
        self.files = self.store.backups.files

    def test_wal_restore_and_undo(self):
        s = self.store
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            s.create_manual_account("二")
            rows = [dict(pool_id="2001", item_name=name, date="2026-10-01 12:00:00",
                         level=0, order_unknown=True, gap_before=True) for name in "甲甲乙"]
            s.import_records(self.a, rows, preview=True)
            self.assertFalse(self.files())
            s.import_records(self.a, rows)
            self.assertEqual(len(self.files("import")), 1)
            before = s.snapshot(self.a)
            name = s.backup()
            s.delete_account(self.a)
            self.assertEqual(s.restore(name), dict(accounts=2, pulls=3, events=0))
            self.assertFalse(self.files("restore"))
            s.restore(self.files("delete")[0].name, preview=False)
            self.assertEqual(before, s.snapshot(self.a))
            self.assertEqual(compute_all(before[2]), compute_all(s.get_pulls(self.a)))
            s.restore(self.files("restore")[0].name, preview=False)
            self.assertIsNone(s.get_account(self.a))

    def test_rotation_and_sync_only_changes(self):
        s = self.store
        with patch("spe_gacha.backups.datetime", wraps=datetime) as clock:
            for day in range(1, 13):
                clock.now.return_value = datetime(2026, 10, day)
                s.rename_account(self.a, str(day))
                s.auto_backup()
                self.assertFalse(s.backup_warning)
                s.auto_backup()
            clock.now.return_value = datetime(2026, 10, 13)
            s.touch_sync(self.a)
            s.auto_backup()
        self.assertEqual(len(self.files()), 10)
        self.assertTrue(self.files()[0].name.startswith("20261012"))
        self.assertTrue(self.files()[-1].name.startswith("20261003"))

    def test_bad_sources_and_failed_write_keep_current_data(self):
        s = self.store
        name = s.backup()
        s.rename_account(self.a, "保留")

        @contextmanager
        def readonly():
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
                yield db

        with patch.object(s, "_connect", readonly), self.assertRaises(sqlite3.Error):
            s.restore(name, preview=False)
        with patch.object(s.backups, "save", side_effect=OSError), self.assertRaises(OSError):
            s.restore(name, preview=False)
        file = s.backups.folder / name
        with closing(sqlite3.connect(file)) as db:
            db.execute("PRAGMA user_version=999")
        with self.assertRaisesRegex(BackupError, "更新版本"):
            s.restore(name, preview=False)
        file.unlink()
        with closing(sqlite3.connect(file)) as db:
            db.execute("CREATE TABLE other(id)")
        with self.assertRaises(BackupError):
            s.restore(name, preview=False)
        file.write_bytes(b"bad")
        with self.assertRaisesRegex(BackupError, "损坏"):
            s.restore(name, preview=False)
        self.assertEqual(s.get_account(self.a)["display_name"], "保留")

    def test_upgrade_and_restore_original_spgs(self):
        old = self.path.with_name("old.db")
        shutil.copyfile(Path(__file__).resolve().parents[1] / "data/gacha.db", old)
        s = Store(old)
        name = s.backups.files("upgrade")[0].name
        original = s.list_accounts()
        s.create_manual_account("新")
        s.restore(name, preview=False)
        self.assertEqual(s.list_accounts(), original)
        self.assertFalse(self.files())
