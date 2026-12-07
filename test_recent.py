import unittest
from datetime import date, datetime

import recent
from short_term_report import make_order


class Names(unittest.TestCase):
    def count(self, *lines):
        order = make_order(datetime(2026, 12, 1), "Etsy", "1", 10.0, False, list(lines))
        return {name: row[0] for name, row in recent.count_items([order]).items()}

    def test_batch_summary_wording_and_pieces(self):
        got = self.count((2, "t", "20 TL", ""), (1, "t", "30 Refill", ""), (1, "t", "6 dip 2cm", ""),
                         (1, "t", "4 2cm", ""), (1, "t", "4 dip green", ""), (1, "t", "12 Jas TL", ""),
                         (1, "t", "4 VC", ""))
        self.assertEqual(got, {("Tealights", "TL (in tins)"): 40, ("Tealights", "Refills"): 30,
                               ("Dipped candles", "Dip 2cm"): 10, ("Coloured tapers", "Dark forest green"): 4,
                               ("Scented tealights", "TL Jasmine"): 12, ("Votives", "Votive Citronella"): 4})

    def test_pack_breakdown(self):
        order = make_order(datetime(2026, 12, 1), "Etsy", "1", 10.0, False,
                           [(4, "t", "20 TL", ""), (2, "t", "6 TL", "")])
        packs = recent.count_items([order])[("Tealights", "TL (in tins)")][1]
        self.assertEqual(recent.packs_text(packs), "4 x 20 | 2 x 6")


class Days(unittest.TestCase):
    today = date(2026, 12, 7)

    def test_choices(self):
        self.assertEqual(recent.parse_days([], self.today), [date(2026, 12, 5), date(2026, 12, 6), self.today])
        self.assertEqual(recent.parse_days(["1"], self.today), [self.today])
        self.assertEqual(recent.parse_days(["yesterday"], self.today), [date(2026, 12, 6)])
        self.assertEqual(len(recent.parse_days(["2026-11-30", "2026-11-27"], self.today)), 4)

    def test_uk_dates(self):
        self.assertEqual(recent.parse_days(["05/12/2026"], self.today), [date(2026, 12, 5)])

    def test_bad(self):
        for words in (["0"], ["2027-01-01"], ["soon"]):
            with self.assertRaises(ValueError, msg=words):
                recent.parse_days(words, self.today)


if __name__ == "__main__":
    unittest.main()
