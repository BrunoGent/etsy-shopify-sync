"""Turns ordered lines into product types and piece counts ("20 TL" = 20 tealights). Used by the reports.

The patterns follow the Candle Batch Summary app (shared/summary.js) plus older SKU spellings found in the
order history ("6 2cm", "10 1.5cm"). A new product family needs a line in RULES.
"""
import re

LINE_WITH_SKU = re.compile(r"^(\d+)x (.*) \[([^\[\]]*)\](?: \((.*)\))?$")
LINE_NO_SKU = re.compile(r"^(\d+)x (.*?)(?: \((.*)\))?$")
PACK_OPTION = re.compile(r"(?:Units in pack|Units|Quantity|Amount|Items on pack|Product):\s*(\d+)", re.I)

# Report order. The flag says whether pieces of this type are candles (and so go into "candles" totals).
TYPES = [
    ("Tealights (tins)", True), ("Tealight refills", True), ("Scented tealights", True),
    ("Dipped 2 cm", True), ("Dipped 1.5 cm", True), ("Dipped (size not recorded)", True), ("Coloured dipped", True),
    ("Votives", True), ("Beehive candles", True), ("Pillar candles", True), ("Candle sets (counted as candles)", True),
    ("Advent / pillar sets (sets)", False), ("Honey (jars)", False), ("Beeswax (blocks)", False), ("Wax melts", False), ("Other", False),
]
CANDLE_TYPES = {name for name, candle in TYPES if candle}

# (regex on the cleaned SKU, type, fixed pack). A named group "n" is the pack size. First match wins.
RULES = [(re.compile(p, re.I), t, pack) for p, t, pack in [
    (r"^wholesale dip 2cm$", "Dipped 2 cm", 1),
    (r"^wholesale dip 1\.5(cm)?$", "Dipped 1.5 cm", 1),
    (r"^(?P<n>\d+) (dip )?2 ?cm$", "Dipped 2 cm", None),
    (r"^(?P<n>\d+) (dip )?1\.5( ?cm)?$", "Dipped 1.5 cm", None),
    (r"^(?P<n>\d+) dip .+$", "Coloured dipped", None),
    (r"^(?P<n>\d+) TL$", "Tealights (tins)", None),
    (r"^(?P<n>\d+) Refill$", "Tealight refills", None),
    (r"^(?P<n>\d+) .+ TL$", "Scented tealights", None),
    (r"^(?P<n>\d+) TL .+$", "Scented tealights", None),          # website spelling: "6 TL van"
    (r"^VN \(wholesale\)$", "Votives", 1),
    (r"^(?P<n>\d+) V[A-Z]$", "Votives", None),
    (r"^(?P<n>\d+) Beehive$", "Beehive candles", None),
    (r"^twisty$", "Candle sets (counted as candles)", 2),
    (r"^(Red|Black)Set$", "Candle sets (counted as candles)", 3),
    (r"^(40|60) ?mm$", "Pillar candles", 1),
    (r"^(Advent( set)?|PillarSet)$", "Advent / pillar sets (sets)", 1),
    (r"^(HoneyJar|kg h)$", "Honey (jars)", 1),
    (r"^[\d.]+ ?k?g( BW)?$", "Beeswax (blocks)", 1),
    (r"^WaxMelt$", "Wax melts", 1),
]]


def parse_line(line):
    """'2x Title [SKU] (Option: value)' -> (qty, title, sku, options), or None."""
    line = line.strip()
    m = LINE_WITH_SKU.match(line)
    if m:
        return int(m.group(1)), m.group(2), m.group(3).strip(), m.group(4) or ""
    m = LINE_NO_SKU.match(line)
    if m:
        return int(m.group(1)), m.group(2), "", m.group(3) or ""
    return None


def classify(sku, title="", options=""):
    """-> (type name, pieces in one pack, how: 'sku' | 'title' | 'unknown')."""
    clean = " ".join((sku or "").split())
    for regex, kind, pack in RULES:
        m = regex.match(clean)
        if m:
            return kind, pack if pack is not None else int(m.group("n")), "sku"
    # No SKU, or one we do not know: go by the title, with the pack size from the options.
    found = PACK_OPTION.search(options or "")
    pack = int(found.group(1)) if found else 1
    low = (title or "").lower()
    ebay = re.search(r"\[([^\]]*),(\d+)\]\s*$", low)             # eBay puts the choice in the title: "[unscented,6]"
    if ebay and not found:
        found, pack = ebay, int(ebay.group(2))
    if "coloured" in low and "taper" in low:
        size = re.search(r"/\s*(\d+)\s*$", options or "")      # Shopify variant "Bright Pink / 4"
        return "Coloured dipped", int(size.group(1)) if size else pack, "title"
    if low.startswith("hand dipped candles"):                    # the old listing (2021-22): no SKU, no size
        return "Dipped (size not recorded)", pack, "title"
    if "tealight" in low or "tea light" in low:
        plain = "scented" not in low or (ebay and "unscented" in ebay.group(1))
        kind = "Tealights (tins)" if plain else "Scented tealights"
        if not found:
            n = re.search(r"\b(\d+)\s*(?:x\s*)?(?:tea ?lights?)|\bx\s*(\d+)\b", low)
            pack = int(n.group(1) or n.group(2)) if n else 1
    elif "votive" in low:
        kind = "Votives"
    elif "pillar" in low:
        kind = "Pillar candles"
    else:
        # In "[White,8]" the number is a pack size for candles only (a toothbrush holder's 8 is not).
        return "Other", 1 if found is ebay and ebay else pack, "unknown"
    return kind, pack, "title"
