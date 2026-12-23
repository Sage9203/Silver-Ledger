import tempfile
import unittest
from pathlib import Path

from spe_gacha.exchange import decode, export_spgf
from spe_gacha.stats import compute_pool
from spe_gacha.store import InputError, Store, parse_csv


def draw(seq=0, **fields):
    return {**dict(pool_type="limited_drama", item_name="未来动机", item_type="motive",
                   rarity=3, pulled_at="2026-12-19T19:00:00Z", seq_in_batch=seq), **fields}


def document(*items):
    return {"info": {"spgf_version": "1.0"},
            "accounts": [{"uid": "12345", "region": "cn", "list": list(items)}]}


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(str(Path(temp.name, "test.db")))
        self.a = self.store.create_manual_account("演示")

    def load(self, doc, **opts):
        rows, binding, _ = decode(doc)
        return self.store.import_records(self.a, rows, binding=binding, **opts)

    def test_ten_and_reorder(self):
        batch = [draw(i) for i in range(10)]
        batch[2] = draw(2, item_type="character", item_name="红蔷薇", rarity=5, is_rate_up=True)
        doc = document(*reversed(batch))
        self.assertEqual(self.load(doc, preview=True)["inserted"], 10)
        self.assertFalse(self.store.get_account(self.a)["role_id"])
        self.assertEqual(self.load(doc)["inserted"], 10)
        self.assertTrue(self.store.backups.files("import"))
        out = export_spgf(self.store.export_payload(self.a))
        self.assertEqual(out["accounts"][0]["list"][2]["item_name"], "红蔷薇")
        self.assertEqual(self.load(out)["inserted"], 0)
        batch[2]["seq_in_batch"], batch[4]["seq_in_batch"] = 4, 2
        self.assertEqual(self.load(doc)["conflicts"], 1)
        pulls = self.store.get_pulls(self.a)
        self.assertEqual(pulls[2]["item_name"], "红蔷薇")
        self.assertTrue(all(r["order_unknown"] for r in pulls))
        self.assertIsNone(compute_pool("2001", pulls)["currentPity"])

    def test_ids_time_order_and_missing_fields(self):
        a = draw(7, source_order=0, item_id="future", raw_item_id="77", remote_id="record")
        b = draw(2, source_order=1, item_id="char_alf")
        for key in ("item_name", "item_type", "rarity"):
            del b[key]
        self.load(document(b, a))
        rows = self.store.get_pulls(self.a)
        self.assertEqual(rows[0]["pulled_at"], "2026-12-20 03:00:00")
        self.assertEqual((rows[1]["item_name"], rows[1]["item_type"], rows[1]["rarity"]), ("阿芙", "角色", 4))
        out = export_spgf(self.store.export_payload(self.a))["accounts"][0]["list"]
        for key in a:
            self.assertEqual(a[key], out[0][key])
        del a["pulled_at"]
        with self.assertRaises(InputError):
            self.load(document(a))

    def test_ambiguous_order_gap_and_unknown_up(self):
        gold = draw(rarity=5, item_name="未知五星")
        self.load(document(gold, draw()))
        rows = self.store.get_pulls(self.a)
        self.assertTrue(rows[0]["order_unknown"])
        stats = compute_pool("2001", rows)
        self.assertIsNone(stats["currentPity"])
        self.assertEqual(stats["offCount"], 0)
        self.load(document(draw(pulled_at="2026-12-21T00:00:00Z")))
        backup = self.store.export_payload(self.a)
        self.load(export_spgf(backup))
        self.assertTrue(self.store.get_pulls(self.a)[-1]["gap_before"])
        for data in (backup["records"], parse_csv(self.store.export_csv(self.a))):
            other = self.store.create_manual_account("恢复")
            self.store.import_records(other, data)
            restored = self.store.get_pulls(other)
            self.assertTrue(restored[0]["up_unknown"])
            self.assertTrue(restored[-1]["gap_before"])
        gold["is_rate_up"] = True
        self.assertEqual(self.load(document(gold))["inserted"], 0)
        self.assertEqual(self.store.get_pulls(self.a)[0]["is_up"], 1)

    def test_isolation(self):
        doc = document(draw(), draw(pool_type="standard_monologue"))
        self.assertEqual(self.load(doc)["inserted"], 2)
        doc["accounts"].append(dict(doc["accounts"][0], uid="other"))
        with self.assertRaises(InputError):
            decode(doc)
        rows, binding, _ = decode(doc, 1)
        with self.assertRaises(InputError):
            self.store.import_records(self.a, rows, binding=binding)
        with self.assertRaises(InputError):
            self.store.import_records(self.a, rows, binding=("other", "12345"), preview=True)
        doc["accounts"][0]["region"] = "global"
        with self.assertRaises(InputError):
            decode(doc, 0)
        self.assertEqual(len(self.store.get_pulls(self.a)), 2)

    def test_aix_versions_and_neko(self):
        row = dict(date="2026-12-20 13:14:15", item_type_name="角色", item_name="法索", level=2, occ=1)
        pool = dict(pool_id=2001, records=[row, dict(row, occ=2)])
        common = dict(game="silver-palace", date_timezone="server", uid="12345")
        self.assertEqual(self.load(dict(common, schema_version="1.0", **pool))["inserted"], 2)
        self.assertEqual(self.load(dict(common, schema_version="1.1", pools=[pool]))["skipped"], 2)
        neko = dict(info=dict(export_app="NekoGame", version="v4.0"), silverpalace=[
            dict(uid="12345", timezone=8, list=[dict(gacha_type="2001", time=row["date"], name="法索",
                level="2", rank_type="4", is_up=True, item_type="角色", seen_order="0")])])
        with self.assertRaises(InputError):
            self.load(neko)
        self.a = self.store.create_manual_account("国服")
        self.assertEqual(self.load(neko)["inserted"], 1)

    def check_migration(self, field, count):
        payload = self.store.export_payload(self.a)
        self.assertIsNone(compute_pool("2001", payload["records"])["currentPity"])
        other = Store(str(Path(self.store.db_path).with_name("new.db")))
        aid = other.create_manual_account("新档案")
        rows, binding, _ = decode(export_spgf(payload))
        for expected in (count, 0):
            self.assertEqual(other.import_records(aid, rows, binding=binding)["inserted"], expected)
        saved = other.get_pulls(aid)
        self.assertEqual(len(saved), count)
        self.assertIsNone(compute_pool("2001", saved)["currentPity"])
        self.assertEqual([r[field] for r in saved], [r[field] for r in payload["records"]])

    def test_migrate_disputed_ten(self):
        batch = [draw(i) for i in range(10)]
        batch[2] = draw(2, rarity=5, is_rate_up=True, item_name="红蔷薇", item_type="character")
        self.load(document(*batch))
        batch[2]["seq_in_batch"], batch[4]["seq_in_batch"] = 4, 2
        self.load(document(*batch))
        self.check_migration("order_unknown", 10)

    def test_migrate_gap(self):
        self.load(document(draw(rarity=5, is_rate_up=True)))
        self.load(document(draw(pulled_at="2026-12-21T00:00:00Z")))
        self.check_migration("gap_before", 2)

    def test_plain_and_resaved_spgf(self):
        self.load(document(draw(rarity=5, is_rate_up=True), draw(1)))
        plain = export_spgf(self.store.export_payload(self.a))
        self.assertNotIn("silver_ledger", plain["accounts"][0]["list"][0])
        self.assertEqual(compute_pool("2001", self.store.get_pulls(self.a))["currentPity"], 1)
        self.load(document(draw(pulled_at="2026-12-21T00:00:00Z")))
        saved = export_spgf(self.store.export_payload(self.a))
        saved["accounts"][0]["list"][-1].pop("silver_ledger")
        self.assertIn("转存", decode(saved)[2])
        self.assertEqual(self.load(saved)["inserted"], 0)
        self.assertTrue(self.store.get_pulls(self.a)[-1]["gap_before"])
