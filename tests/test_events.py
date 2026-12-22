import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from spe_gacha import events
from spe_gacha.backups import fingerprint
from spe_gacha.event_ocr import parse
from spe_gacha.server import App
from spe_gacha.store import InputError, Store
from unittest.mock import patch


class EventTests(unittest.TestCase):
    def test_upgrade_isolation_recovery(self):
        with TemporaryDirectory() as tmp, patch.dict("os.environ", SPE_GACHA_DB=str(Path(tmp)/"ledger.sqlite")):
            app = App(tmp)
            a = app.store.create_manual_account("A")
            b = app.store.create_manual_account("B")
            app.store.import_records(a, [dict(pool_id="2001", item_name="测试", level=0,
                                             date="2025-01-01 12:00:00", gap_before=True)])
            with closing(sqlite3.connect(app.db_path)) as db:
                db.execute("DROP TABLE event_draws")
                db.execute("PRAGMA user_version=1")
                before = fingerprint(db)
            s = app.store = Store(app.db_path)
            old = s.backups.files("upgrade")[0].name
            baseline = app.state(a)
            rows = [dict(name=n, time="") for n in events.NAMES[2:5]]
            events.check_rows(rows)
            s.save_event(a, *events.EVENT, rows, [])
            s.save_event(a, *events.EVENT, rows, [])
            with self.assertRaises(InputError):
                s.save_event(a, *events.EVENT, [], [])
            self.assertEqual(len(s.backups.files("event")), 1)
            with s._connect() as db:
                self.assertNotEqual(before, fingerprint(db))
            self.assertEqual(app.state(a)["stats"], baseline["stats"])
            self.assertEqual(app.state(a)["records"], baseline["records"])
            self.assertFalse(events.state(s, b)["rows"])
            self.assertFalse(s.event_rows(a, events.EVENT[0], "other"))
            self.assertEqual(events.state(Store(app.db_path), a)["rows"], rows)
            saved = s.backup()
            s.delete_account(a)
            self.assertFalse(events.state(s, a)["rows"])
            s.restore(saved, preview=False)
            self.assertEqual(events.state(s, a)["rows"], rows)
            s.restore(old, preview=False)
            self.assertFalse(events.state(s, a)["rows"])
            s.restore(s.backups.files("restore")[0].name, preview=False)
            self.assertEqual(events.state(s, a)["rows"], rows)

    def test_odds_and_rules(self):
        result = events.analyze(list(events.NAMES[2:]), "夜驰")
        self.assertEqual(result["cumulative"], [.25, 1])
        self.assertEqual(result["expectedDraws"], 1.75)
        self.assertEqual(result["expectedKeys"], 28.5)
        self.assertEqual(events.analyze(list(events.NAMES), "夜驰")["clear"], 0)
        for names in [["夜驰"], ["少女的心愿"] * 2]:
            with self.assertRaises(InputError):
                events.check_rows([dict(name=n, time="") for n in names])

    def test_ocr_preserves_uncertainty(self):
        lines = [dict(value=v, x=x, y=y, h=20) for v,x,y in
                 [("演绎弹*5", .2, 1), ("2025.01.0111:22:33", .6, 2),
                  ("看不清", .2, 50), ("2025-01-0111:22:34", .6, 50), ("夜驰", .2, 90)]]
        self.assertEqual(parse(lines), [dict(name="演绎弹×5", time="2025-01-01 11:22:33"),
                                        dict(name="", time="2025-01-01 11:22:34"), dict(name="夜驰", time="")])
