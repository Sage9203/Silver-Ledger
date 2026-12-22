import unittest
from fractions import Fraction

from spe_gacha.event_pool import STARRY_NIGHT as event


class StarryNightTests(unittest.TestCase):
    def test_unconditional_distribution(self):
        # In-game combined percentages, in units of 0.0001 percentage point.
        # Last column combines all five weight-99 prizes.
        table = [
            (0, 0, 9615, 19231, 19231, 951923),
            (2333, 7000, 11573, 22958, 22958, 933178),
            (2986, 8925, 14706, 28902, 28902, 915579),
            (4143, 12332, 20246, 39373, 39373, 884533),
            (6790, 20128, 32937, 63382, 63382, 813381),
            (22316, 66243, 108861, 210688, 210688, 381204),
            (43073, 121855, 187450, 272371, 272371, 102880),
            (76513, 201106, 275632, 215373, 215373, 16003),
            (163984, 367273, 253306, 107078, 107078, 1281),
            (677862, 195139, 85673, 20645, 20645, 36),
        ]
        columns = [event.distribution(p.name) for p in event.prizes]
        for column in columns:
            self.assertEqual(sum(column), 1)
        for row, expected in zip(zip(*columns), table, strict=True):
            self.assertEqual(sum(row), 1)
            displayed = tuple(round(v * 1_000_000) for v in row[:5])
            self.assertEqual(displayed, expected[:5])
            # The displayed aggregate balances the rounded columns to 100%.
            self.assertEqual(1_000_000 - sum(displayed), expected[5])

    def test_conditional_forecast_and_costs(self):
        prizes = [p.name for p in event.prizes]
        order = prizes[2:] + prizes[:2]
        for n, cost in enumerate([0, 0, 1, 3, 6, 11, 18, 27, 39, 54, 72]):
            progress = event.progress(order[:n])
            self.assertEqual((progress["draws"], progress["spent"], progress["to_clear"]), (n, cost, 72 - cost))
        self.assertEqual(progress["next"], {})
        self.assertEqual(event.progress([prizes[8]])["next"]["夜驰"], Fraction(1, 425))
        self.assertEqual(event.forecast("夜驰", 1, order[:8]), (Fraction(1, 4), Fraction(57, 2)))
        self.assertEqual(event.forecast("夜驰", 2, order[:8])[0], 1)
        self.assertEqual(event.forecast("夜驰", 1, order[:9]), (0, 0))
        for invalid in (["夜驰"], ["夜驰", "魔法一夜"], [prizes[2]] * 2, ["附赠奖励"]):
            with self.assertRaises(ValueError):
                event.progress(invalid)
