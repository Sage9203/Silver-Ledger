# -*- coding: utf-8 -*-
"""Unit tests for the Silver Palace gacha stats core (no network needed)."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from spe_gacha import he_sdk  # noqa: E402
from spe_gacha.stats import compute_all, compute_pool  # noqa: E402
from spe_gacha.store import Store, import_payload, parse_record  # noqa: E402


def pull(rarity, up=False, name="x", date="2026-12-15 10:00:00", pid="2001", idx=0):
    return {
        "id": idx, "pool_id": pid, "pool_name": he_sdk.POOL_DEFS[pid]["name"], "item_type": "角色" if rarity == 5 else "动机",
        "item_name": name, "rarity": rarity, "is_up": up, "pulled_at": date, "level": 0, "source": "import",
    }


class StatsTest(unittest.TestCase):
    def test_limited_character_pity(self):
        rows = [pull(3) for _ in range(11)] + [pull(5, False, "库拉蒂")] + [pull(3) for _ in range(4)] + \
               [pull(5, True, "灰姑娘")] + [pull(3) for _ in range(3)]
        st = compute_pool("2001", rows)
        self.assertEqual(st["total"], 20)
        self.assertEqual(st["counts"]["5"], 2)
        self.assertEqual(st["fiveStars"][0]["pity"], 12)
        self.assertEqual(st["fiveStars"][0]["pullNo"], 12)   # cumulative pull number in this pool
        self.assertFalse(st["fiveStars"][0]["isUp"])
        self.assertEqual(st["fiveStars"][1]["pity"], 5)      # interval since previous 5★
        self.assertEqual(st["fiveStars"][1]["pullNo"], 17)   # cumulative pull number (11+1+4+1)
        self.assertEqual(st["fiveStars"][1]["upPity"], 17)   # pulls since previous UP 5★
        self.assertTrue(st["fiveStars"][1]["isUp"])
        self.assertEqual(st["currentPity"], 3)               # after 灰姑娘
        self.assertEqual(st["remaining"], 97)
        self.assertEqual(st["upCount"], 1)
        self.assertEqual(st["offCount"], 1)
        self.assertEqual(st["upRate"], 50.0)
        self.assertEqual(st["avg5"], 10.0)
        self.assertEqual(st["expectedAvg"], 71.4)
        self.assertEqual(st["rating"], "欧")
        self.assertEqual(st["spentCrystals"], 20 * 160)

    def test_off_banner_does_not_reset_up_pity(self):
        rows = [pull(5, False) for _ in range(3)] + [pull(3) for _ in range(7)]
        # three off-banner 5★ at chronological start, then 7 ordinary pulls => up pity 10, any 5★ pity 7
        st = compute_pool("2001", rows)
        self.assertEqual(st["currentPity"], 10)
        self.assertEqual(st["remaining"], 90)

    def test_standard_banner_resets_on_any_five(self):
        rows = [pull(3, pid="1001") for _ in range(79)] + [pull(5, pid="1001", name="某常驻")] + [pull(3, pid="1001")]
        st = compute_pool("1001", rows)
        self.assertEqual(st["currentPity"], 1)
        self.assertEqual(st["remaining"], 79)
        self.assertEqual(st["hardPity"], 80)
        self.assertIsNone(st["expectedAvg"])
        self.assertIsNone(st["rating"])

    def test_debut_banner(self):
        rows = [pull(3, pid="4001") for _ in range(49)] + [pull(5, False, "库拉蒂", pid="4001")]
        st = compute_pool("4001", rows)
        self.assertEqual(st["total"], 50)
        self.assertEqual(st["currentPity"], 0)
        self.assertEqual(st["fiveStars"][0]["pity"], 50)
        self.assertEqual(st["hardPity"], 50)

    def test_compute_all(self):
        rows = []
        for i in range(10):
            rows.append(pull(3, pid="2001", idx=i))
        rows.append(pull(5, True, "灰姑娘", pid="2001", idx=10))
        rows.append(pull(3, pid="1001", idx=11))
        st = compute_all(rows)
        self.assertEqual(st["overall"]["total"], 12)
        self.assertEqual(st["overall"]["counts"]["5"], 1)
        self.assertEqual(len(st["pools"]), 5)
        self.assertEqual(len(st["fiveStars"]), 1)
        self.assertEqual(st["fiveStars"][0]["poolId"], "2001")

    def test_level_mapping(self):
        self.assertEqual(he_sdk.LEVEL_RARITY[0], 3)
        self.assertEqual(he_sdk.LEVEL_RARITY[1], 4)
        self.assertEqual(he_sdk.LEVEL_RARITY[2], 4)
        self.assertTrue(he_sdk.LEVEL_IS_UP[2])
        self.assertEqual(he_sdk.LEVEL_RARITY[3], 5)
        self.assertEqual(he_sdk.LEVEL_RARITY[4], 5)
        self.assertTrue(he_sdk.LEVEL_IS_UP[4])
        self.assertFalse(he_sdk.LEVEL_IS_UP[3])
        rec = parse_record({"pool_id": "2001", "item_name": "灰姑娘", "level": 4, "pulled_at": "2026-12-17 10:01:59"})
        self.assertEqual((rec["rarity"], rec["is_up"]), (5, 1))


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "gacha.db"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_accounts_and_manual(self):
        aid = self.store.create_manual_account("小号")
        self.assertEqual(self.store.list_accounts()[0]["pulls"], 0)
        nid = self.store.add_manual(aid, {"pool_id": "2001", "item_name": "灰姑娘", "item_type": "角色",
                                          "rarity": 5, "is_up": True, "pulled_at": "2026-12-17 10:01:59"})
        self.assertTrue(nid > 0)
        rows = self.store.get_pulls(aid)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["rarity"], 5)
        self.assertEqual(rows[0]["is_up"], 1)
        self.assertEqual(rows[0]["source"], "manual")

    def test_merge_official_is_idempotent_and_keeps_older_rows(self):
        aid = self.store.ensure_official_account("975", "123")
        rows = [
            {"pool_id": "2001", "pool_type_name": "限时剧目", "item_name": "灰姑娘", "item_type_name": "角色",
             "date": "2026-12-17 10:01:59", "level": 4},
            {"pool_id": "2001", "pool_type_name": "限时剧目", "item_name": "刃风之谜", "item_type_name": "动机",
             "date": "2026-12-17 10:01:59", "level": 0},
        ]
        # an old official record (outside the 6-month window fetched later) is written first
        old = [dict(rows[1], date="2026-06-01 10:00:00")]
        self.store.merge_official(aid, "2001", old)
        self.assertEqual(len(self.store.get_pulls(aid)), 1)

        # the fetched window [2026-12-17, ∞) is replaced, the June record survives
        self.assertEqual(self.store.merge_official(aid, "2001", rows), 2)
        self.assertEqual(len(self.store.get_pulls(aid)), 3)
        # repeated sync -> same 3 records, not 5
        self.store.merge_official(aid, "2001", rows)
        self.assertEqual(len(self.store.get_pulls(aid)), 3)

        # new sync with a newer record replaces the newer window but keeps the old June record
        newer = [dict(rows[0], date="2026-12-18 09:00:00")] + rows
        self.store.merge_official(aid, "2001", newer)
        pulls = self.store.get_pulls(aid)
        self.assertEqual(len(pulls), 4)
        self.assertEqual(pulls[0]["pulled_at"], "2026-06-01 10:00:00")

    def test_import_dedupe_counts_duplicates_as_multiset(self):
        aid = self.store.create_manual_account("a")
        recs = [{"pool_id": "2001", "item_name": "刃风之谜", "item_type": "动机", "level": 0,
                 "pulled_at": "2026-12-17 10:01:59"}] * 3
        r = self.store.import_records(aid, recs)
        self.assertEqual(r["inserted"], 3)
        r2 = self.store.import_records(aid, recs[:2])
        self.assertEqual((r2["inserted"], r2["skipped"]), (0, 2))
        r3 = self.store.import_records(aid, recs + recs[:1])
        self.assertEqual((r3["inserted"], r3["skipped"]), (1, 3))
        self.assertEqual(len(self.store.get_pulls(aid)), 4)

    def test_export_import_payload_and_csv(self):
        aid = self.store.create_manual_account("export")
        self.store.add_manual(aid, {"pool_id": "3001", "item_name": "石中流火之谜", "item_type": "动机",
                                    "rarity": 5, "is_up": True, "pulled_at": "2026-12-17 10:07:05"})
        payload = self.store.export_payload(aid)
        self.assertEqual(len(payload["records"]), 1)
        self.assertEqual(len(import_payload(payload)), 1)
        csv_text = self.store.export_csv(aid)
        self.assertIn("石中流火之谜", csv_text)
        aid2 = self.store.create_manual_account("b")
        res = self.store.import_records(aid2, import_payload(payload))
        self.assertEqual(res["inserted"], 1)

    def test_raw_official_snapshot_import(self):
        raw = {"pools": {"2001": {"rows": [{"pool_type_name": "限时剧目", "item_name": "灰姑娘", "item_type_name": "角色",
                                           "date": "2026-12-17 10:01:59", "level": 4}]}}}
        recs = import_payload(raw)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["level"], 4)

    def test_parse_record_time_formats(self):
        rec = parse_record({"pool_id": "2001", "item_name": "x", "rarity": 4, "is_up": False,
                            "pulled_at": "2026/12/17 10:01"})
        self.assertEqual(rec["pulled_at"], "2026-12-17 10:01:00")
        self.assertEqual(rec["level"], 1)
        self.assertIsNone(parse_record({"pool_id": "2001", "item_name": ""}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
