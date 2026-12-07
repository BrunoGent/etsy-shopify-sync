"""Quick look at the last few days of orders, printed in the command line.

    python recent.py                          # today and the 2 days before
    python recent.py 1                        # today only
    python recent.py 5                        # the last 5 days
    python recent.py yesterday
    python recent.py 2026-12-01               # that day
    python recent.py 2026-11-27 2026-11-30    # those days (27/11/2026 works too)

Each day, then the total of the days. Items are counted in pieces and named as in the Candle Batch Summary
(a "20 TL" pack is 20 tealights). "Last year" is the same weekdays 52 weeks earlier, Etsy only (the only
channel with history); while today is not over, last year's same weekday is counted up to the same time.
Reads orders.db read-only.
"""
import argparse
import re
import textwrap
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from short_term_report import YEAR, load_orders, totals

MAX_DAYS = 62
PACKS_WIDTH = 17          # the whole table then fits about 70 characters, as in the Beemine output panel
LABELS = {"green": "Dark forest green", "pink": "Bright pink", "wine": "Wine purple", "mix": "Mix of colours",
          "jas": "Jasmine", "van": "Vanilla", "lav": "Lavender"}
VOTIVES = {"VN": "Votive Natural", "VC": "Votive Citronella", "VV": "Votive Vanilla", "VJ": "Votive Jasmine"}
GROUPS = ["Dipped candles", "Coloured tapers", "Tealights", "Scented tealights", "Votives", "Beehive candles",
          "Candle sets", "Pillar candles", "Other items"]
# Groups whose items add up to one meaningful figure.
GROUP_TOTALS = {"Dipped candles", "Coloured tapers", "Tealights", "Scented tealights", "Votives"}


def label(word):
    word = " ".join(word.split())
    return LABELS.get(word.lower(), word[:1].upper() + word[1:])


def batch_name(item):
    """(group, name) of an ordered item, worded like the Candle Batch Summary."""
    kind, sku, title = item["kind"], " ".join((item["raw_sku"] or "").split()), item["title"]
    low = sku.lower()
    if kind == "Dipped 2 cm":
        return "Dipped candles", "Dip 2cm"
    if kind == "Dipped 1.5 cm":
        return "Dipped candles", "Dip 1.5"
    if kind == "Dipped (size not recorded)":
        return "Dipped candles", "Dip, size not recorded"
    if kind == "Coloured dipped":
        found = re.match(r"\d+ dip (.+)$", sku, re.I)
        colour = found.group(1) if found else (item["options"] or "").split("/")[0].strip()
        return "Coloured tapers", label(colour) if colour and ":" not in colour else "Colour not recorded"
    if kind == "Tealights (tins)":
        return "Tealights", "TL (in tins)"
    if kind == "Tealight refills":
        return "Tealights", "Refills"
    if kind == "Scented tealights":
        found = re.match(r"\d+ (.+) TL$", sku, re.I) or re.match(r"\d+ TL (.+)$", sku, re.I)
        if not found:                                           # no SKU: 'Scent: X', or "Lemon and Lime" in the title
            found = (re.search(r"Scent:\s*([^;]+)", item["options"] or "", re.I)
                     or re.search(r'["“]([^"”]+)["”]', title))
        return "Scented tealights", "TL " + (label(found.group(1)) if found else "(scent not recorded)")
    if kind == "Votives":
        code = next((c for c in VOTIVES if c.lower() in low.split()), None)
        return "Votives", VOTIVES.get(code, "Votive (kind not recorded)")
    if kind == "Beehive candles":
        return "Beehive candles", "Beehive candles"
    if kind == "Candle sets (counted as candles)":
        return "Candle sets", {"twisty": "Twisted candles", "redset": "Red set candles",
                               "blackset": "Black set candles"}.get(low, sku or title[:40])
    if kind == "Pillar candles":
        size = re.match(r"(40|60) ?mm$", low)
        return "Pillar candles", f"Pillar {size.group(1)} mm" if size else "Pillar (size not recorded)"
    if kind == "Honey (jars)":
        return "Other items", "Honey 1 kg" if low == "kg h" else "Honey jar"
    if kind == "Beeswax (blocks)":
        return "Other items", "Beeswax " + re.sub(r"(?i)\s*bw$", "", sku)
    if kind == "Wax melts":
        return "Other items", "Wax melts"
    if kind == "Advent / pillar sets (sets)":
        return "Other items", "Advent set" if low.startswith("advent") else "Pillar set"
    return "Other items", f"[{sku}] {title[:30]}" if sku else title[:40]


def count_items(orders):
    """{(group, name): [pieces, Counter of packs by size]}."""
    out = {}
    for order in orders:
        for item in order["items"]:
            if item["qty"] <= 0:
                continue
            row = out.setdefault(batch_name(item), [0, Counter()])
            row[0] += item["pieces"]
            row[1][item["pieces"] // item["qty"]] += item["qty"]
    return out


def packs_text(packs):
    if set(packs) <= {1}:
        return ""
    return " | ".join(f"{count} x {size}" for size, count in sorted(packs.items(), reverse=True))


def packs_lines(packs, width=PACKS_WIDTH):
    """The breakdown cut into short lines, so a narrow window does not break it in the middle."""
    lines = []
    for part in filter(None, packs_text(packs).split(" | ")):
        if lines and len(lines[-1]) + 3 + len(part) <= width:
            lines[-1] += " | " + part
        else:
            lines.append(part)
    return lines or [""]


def change(now, before):
    return f"{(now - before) / before:+.0%}" if before else "-"


def report(title, now, last, last_label):
    """now = all channels' orders of the period; last = Etsy orders of the matching days a year earlier."""
    etsy = [o for o in now if o["channel"] == "Etsy"]
    a, e, ly = totals(now), totals(etsy), totals(last)
    print()
    print("=" * 68)
    print(title)
    print(textwrap.fill(f"Compared with: {last_label}", 68, initial_indent="  ", subsequent_indent="    "))
    print("=" * 68)
    print(f"  {'':<14}{'All':>10}{'Etsy':>10}{'Last year':>12}{'Etsy change':>14}")
    for name, key, fmt in (("Orders", "orders", "{:,.0f}"), ("Takings", "takings", "£{:,.0f}"),
                           ("Average order", "average", "£{:,.2f}"), ("Candles", "candles", "{:,.0f}")):
        print(f"  {name:<14}{fmt.format(a[key]):>10}{fmt.format(e[key]):>10}{fmt.format(ly[key]):>12}"
              f"{change(e[key], ly[key]):>14}")
    others = Counter(o["channel"] for o in now if o["channel"] != "Etsy")
    notes = [f"{n} {channel}" for channel, n in others.most_common()]
    priority = sum(1 for o in now if o["priority"])
    if priority:
        notes.append(f"{priority} priority postage")
    if notes:
        print(f"  Includes: {', '.join(notes)}")

    every, mine, before = count_items(now), count_items(etsy), count_items(last)
    if not every and not before:
        return
    print()
    print(f"  {'Pieces ordered':<28}{'All':>6}{'Etsy':>6}{'Last yr':>8}  Packs (all)")
    for group in GROUPS:
        names = [k for k in set(every) | set(before) if k[0] == group]
        if not names:
            continue
        names.sort(key=lambda k: (k[1] != "Dip 2cm", -every.get(k, [0])[0], -before.get(k, [0])[0], k[1]))
        sums = [sum(table.get(k, [0])[0] for k in names) for table in (every, mine, before)]
        if group in GROUP_TOTALS:
            print(f"  {group:<28}{sums[0]:>6,}{sums[1]:>6,}{sums[2]:>8,}")
        else:
            print(f"  {group}")
        for k in names:
            packs = packs_lines(every[k][1] if k in every else Counter())
            print(f"    {k[1][:26]:<26}{every.get(k, [0])[0]:>6,}{mine.get(k, [0])[0]:>6,}"
                  f"{before.get(k, [0])[0]:>8,}  {packs[0]}".rstrip())
            for more in packs[1:]:
                print(" " * 52 + more)


def parse_date(text):
    """2026-11-27 or, as typed in the UK, 27/11/2026."""
    return datetime.strptime(text, "%d/%m/%Y" if "/" in text else "%Y-%m-%d").date()


def parse_days(words, today):
    """The days to report, oldest first."""
    if not words:
        words = ["3"]
    if len(words) == 1 and words[0].isdigit():
        count = int(words[0])
        start, end = today - timedelta(days=count - 1), today
    else:
        named = {"today": today, "yesterday": today - timedelta(days=1)}
        dates = [named.get(w.lower()) or parse_date(w) for w in words]
        if len(dates) > 2:
            raise ValueError("give one date, or a first and a last date")
        start, end = min(dates), max(dates)
    end = min(end, today)
    count = (end - start).days + 1
    if not 1 <= count <= MAX_DAYS:
        raise ValueError(f"choose between 1 and {MAX_DAYS} days, not in the future")
    return [start + timedelta(days=n) for n in range(count)]


def main(argv=None, now=None):
    ap = argparse.ArgumentParser(description="Orders of the last few days, printed here.",
                                 epilog="Examples: recent.py | recent.py 5 | recent.py yesterday | "
                                        "recent.py 2026-11-27 2026-11-30")
    ap.add_argument("days", nargs="*", help="Number of days up to today (default 3), a date, or two dates (YYYY-MM-DD or DD/MM/YYYY).")
    args = ap.parse_args(argv)
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)      # order times are stored in UTC
    today = date.today()
    try:
        days = parse_days(args.days, today)
    except ValueError as e:
        ap.error(str(e))
    orders = load_orders()
    if not orders:
        print("No orders in the database yet. Run: python backfill_orders.py")
        return 1
    print(f"Newest order in the record: {max(o['dt'] for o in orders):%a %d %b %H:%M}. "
          "
Run Sync orders first if that looks old.")

    period, matching = [], []
    for day in days:
        here = [o for o in orders if o["day"] == day]
        then = [o for o in orders if o["channel"] == "Etsy" and o["day"] == day - YEAR]
        title, then_label = f"{day:%A %d %B %Y}", f"{day - YEAR:%A %d %B %Y}"
        if day == today:
            whole = totals(then)
            then = [o for o in then if o["dt"].time() <= now.time()]
            title += f"  (today, up to {now:%H:%M})"
            then_label += (f", up to {now:%H:%M} (whole day: {whole['orders']} orders, "
                           f"£{whole['takings']:,.0f})")
        period += here
        matching += then
        report(title, here, then, then_label)

    if len(days) > 1:
        title = f"TOTAL, {len(days)} days: {days[0]:%a %d %b} to {days[-1]:%a %d %b %Y}"
        if today in days:
            title += " (today not over)"
        report(title, period, matching,
               f"{days[0] - YEAR:%a %d %b} to {days[-1] - YEAR:%a %d %b %Y}, same weekdays")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
