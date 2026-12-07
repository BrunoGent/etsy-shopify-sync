import unittest

import sku_types as s


class Parse(unittest.TestCase):
    def test_title_with_brackets_before_the_sku(self):
        line = "2x Beeswax votive candles (Natural or Citronella) [4 VN] (Units: 4; Scent: Unscented)"
        self.assertEqual(s.parse_line(line)[0], 2)
        self.assertEqual(s.parse_line(line)[2], "4 VN")

    def test_no_sku(self):
        self.assertEqual(s.parse_line("1x Something (Units: 4)")[2:], ("", "Units: 4"))


class Classify(unittest.TestCase):
    def check(self, sku, kind, pack, **kw):
        self.assertEqual(s.classify(sku, **kw)[:2], (kind, pack), sku)

    def test_real_skus(self):
        self.check("20 TL", "Tealights (tins)", 20)
        self.check("30 Refill", "Tealight refills", 30)
        self.check("20  Red TL", "Scented tealights", 20)
        self.check("12 Jas TL", "Scented tealights", 12)
        self.check("6 TL van", "Scented tealights", 6)
        self.check("6 dip 2cm", "Dipped 2 cm", 6)
        self.check("6 2cm", "Dipped 2 cm", 6)
        self.check("10 1.5cm", "Dipped 1.5 cm", 10)
        self.check("4 dip 1.5", "Dipped 1.5 cm", 4)
        self.check("4 dip green", "Coloured dipped", 4)
        self.check("4 VN", "Votives", 4)
        self.check("Twisty", "Candle sets (counted as candles)", 2)
        self.check("60mm", "Pillar candles", 1)
        self.check("1.8kg BW", "Beeswax (blocks)", 1)
        self.check("HoneyJar", "Honey (jars)", 1)
        self.check("PillarSet", "Advent / pillar sets (sets)", 1)

    def test_without_sku(self):
        self.check("", "Dipped (size not recorded)", 12, title="Hand dipped candles... 100% Dorset beeswax!", options="Amount: 12")
        self.check("", "Coloured dipped", 4, title="Coloured Beeswax Taper Candles", options="Bright Pink / 4")
        self.check("", "Tealights (tins)", 50, title="50 tealights sent")
        self.check("", "Votives", 4, title="Pure beeswax votive", options="Product: 4 Votive candles")
        self.check("", "Tealights (tins)", 6, title="Handmade scented tealights[Unscented,6]")
        self.check("", "Other", 1, title="Gift voucher")
        self.check("", "Other", 1, title="Wall mount holder[White,8]")


if __name__ == "__main__":
    unittest.main()
