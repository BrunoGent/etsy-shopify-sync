"""Short-term report: what was ordered in the last days and weeks, compared fairly with before.

    python short_term_report.py                     # up to yesterday; writes reports\\Short-term-DATE.xlsx and opens it
    python short_term_report.py --as-of 2026-11-30  # as if the last full day were that one
    python short_term_report.py --no-open

Fair comparison: "last year" always means the same weekdays 52 weeks (364 days) earlier, so a Saturday is
compared with a Saturday and every period has the same mix of weekdays. Calendar dates are not compared.
"Typical" is the average of that same window 1, 2 and 3 years back. Comparisons use Etsy orders only (the
only channel with history). Reads orders.db read-only; no names or addresses go into the file.
"""
import argparse
import os
import re
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Font

import sync
from activity_report import MONEY, MONEY2, parse_dt, put_table, save_workbook, widths
from sku_types import CANDLE_TYPES, TYPES, classify, parse_line

YEAR = timedelta(days=364)          # 52 whole weeks: same weekday
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
PRIORITY = re.compile(r"24|first|1st|priority|express", re.I)


def channel_name(channel):
    low = (channel or "").lower()
    if low.startswith("ebay"):
        return "eBay"
    return {"web": "Website", "shopify_draft_order": "Manual / draft"}.get(low, "Other")


def make_order(day, channel, number, total, priority, lines):
    """lines = [(qty, title, sku, options)]. Works out types and pieces once."""
    items = []
    for qty, title, sku, options in lines:
        kind, pack, how = classify(sku, title, options)
        items.append({"sku": sku or title[:40], "qty": qty, "kind": kind, "pieces": qty * pack, "how": how,
                      "raw_sku": sku, "title": title, "options": options})
    return {"dt": day, "day": day.date(), "channel": channel, "number": number, "total": total or 0.0,
            "priority": priority, "items": items,
            "candles": sum(i["pieces"] for i in items if i["kind"] in CANDLE_TYPES)}


def load_orders():
    with closing(sqlite3.connect(f"file:{sync.DB_PATH}?mode=ro", uri=True)) as conn:
        etsy = conn.execute("""SELECT etsy_receipt_id, order_date, grand_total, shipping_upgrade, items FROM synced_orders
                               WHERE status NOT IN ('CANCELLED', 'CANCELLED_AFTER_IMPORT') AND order_date IS NOT NULL""").fetchall()
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        other, lines = [], defaultdict(list)
        if {"channel_orders", "order_items"} <= tables:
            other = conn.execute("""SELECT shopify_order_id, order_name, channel, order_date, grand_total, shipping_title
                                    FROM channel_orders WHERE COALESCE(cancelled, 0) IN (0, '', '0')""").fetchall()
            for ref, sku, title, options, qty in conn.execute(
                    "SELECT order_ref, sku, title, options, quantity FROM order_items WHERE channel <> 'etsy'"):
                lines[str(ref)].append((qty or 0, title or "", sku or "", options or ""))
    orders = []
    for number, when, total, upgrade, items in etsy:
        dt = parse_dt(when)
        if dt:
            parsed = [p for p in (parse_line(x) for x in (items or "").splitlines()) if p]
            orders.append(make_order(dt, "Etsy", str(number), total, bool(upgrade and PRIORITY.search(upgrade)), parsed))
    for ref, name, channel, when, total, shipping in other:
        dt = parse_dt(when)
        if dt:
            orders.append(make_order(dt, channel_name(channel), name, total, bool(shipping and PRIORITY.search(shipping)),
                                     lines.get(str(ref), [])))
    return orders


def window(orders, start, end):
    return [o for o in orders if start <= o["day"] <= end]


def totals(orders):
    n = len(orders)
    takings = sum(o["total"] for o in orders)
    return {"orders": n, "takings": takings, "average": takings / n if n else 0, "candles": sum(o["candles"] for o in orders)}


def change(now, before):
    return (now - before) / before if before else None


def periods(as_of):
    """(label, start, end, days to the previous comparable period)."""
    monday = as_of - timedelta(days=as_of.weekday())
    return [
        (f"Last full day ({DAYS[as_of.weekday()]} {as_of:%d %b})", as_of, as_of, 7),
        (f"This week so far (Mon {monday:%d %b} to {DAYS[as_of.weekday()]})", monday, as_of, 7),
        ("Last 7 days", as_of - timedelta(days=6), as_of, 7),
        ("Last 28 days (4 of each weekday)", as_of - timedelta(days=27), as_of, 28),
    ]


METRICS = [("Orders", "orders", '#,##0'), ("Takings", "takings", MONEY), ("Average order", "average", MONEY2), ("Candles ordered", "candles", '#,##0')]
PCT = '+0%;-0%;0%'


def title(ws, text, sub=None):
    ws["A1"] = text
    ws["A1"].font = Font(bold=True, size=14)
    if sub:
        ws["A2"] = sub
        ws["A2"].font = Font(italic=True, color="555555")


def sheet_summary(wb, etsy, as_of, newest, today):
    ws = wb.active
    ws.title = "Summary"
    title(ws, f"Etsy orders up to {DAYS[as_of.weekday()]} {as_of:%d %B %Y}",
          f"Newest order in the record: {newest:%a %d %b %H:%M}. Run Sync orders first if that looks old.")
    row = 4
    if today > as_of:
        t = totals(window(etsy, today, today))
        ws.cell(row=3, column=1, value=f"Today so far ({today:%a %d %b}, not compared): {t['orders']} orders, £{t['takings']:,.0f}, {t['candles']:,} candles")
    for label, start, end, back in periods(as_of):
        ws.cell(row=row, column=1, value=label).font = Font(bold=True, size=12)
        now = totals(window(etsy, start, end))
        prev = totals(window(etsy, start - timedelta(days=back), end - timedelta(days=back)))
        last = totals(window(etsy, start - YEAR, end - YEAR))
        three = [totals(window(etsy, start - YEAR * k, end - YEAR * k)) for k in (1, 2, 3)]
        three = [t for t in three if t["orders"]]
        rows = []
        for name, key, _ in METRICS:
            typical = sum(t[key] for t in three) / len(three) if three else 0
            rows.append([name, now[key], prev[key], change(now[key], prev[key]), last[key], change(now[key], last[key]),
                         typical, change(now[key], typical)])
        before = "Week before" if back == 7 else "4 weeks before"
        if start == end:
            before = "Same day last week"
        put_table(ws, row + 1, ["", "Now", before, "Change", "Same days last year", "Change", "Typical (3 years)", "Change"], rows)
        for i, (_, _, fmt) in enumerate(METRICS):
            r = row + 2 + i
            for col in (2, 3, 5, 7):
                ws.cell(row=r, column=col).number_format = fmt
            for col in (4, 6, 8):
                cell = ws.cell(row=r, column=col)
                cell.number_format = PCT
                if cell.value is not None:
                    cell.font = Font(color="1B7F3A" if cell.value >= 0.05 else "B3261E" if cell.value <= -0.05 else "333333", bold=True)
        row += 8
    ws.cell(row=row, column=1, value="One day is very noisy (a handful of orders either way is chance). Judge the trend on the 7 and 28 day blocks.")
    widths(ws, {"A": 20, "B": 11, "C": 19, "D": 9, "E": 20, "F": 9, "G": 18, "H": 9})


def sheet_daily(wb, etsy, as_of):
    ws = wb.create_sheet("Day by day")
    title(ws, "The last 28 days, each against the same weekday a year earlier")
    by = defaultdict(list)
    for o in etsy:
        by[o["day"]].append(o)
    rows = []
    for k in range(27, -1, -1):
        d = as_of - timedelta(days=k)
        now, ly = totals(by.get(d, [])), totals(by.get(d - YEAR, []))
        rows.append([f"{DAYS[d.weekday()]} {d:%d %b}", now["orders"], ly["orders"], now["orders"] - ly["orders"],
                     now["takings"], ly["takings"], now["candles"], ly["candles"], f"{d - YEAR:%d %b %Y}"])
    last = put_table(ws, 3, ["Day", "Orders", "Orders last year", "Difference", "Takings", "Takings last year", "Candles",
                             "Candles last year", "Compared with"], rows,
                     [None, '#,##0', '#,##0', '+#,##0;-#,##0;0', MONEY, MONEY, '#,##0', '#,##0', None])
    ws.row_dimensions[3].height = 32
    widths(ws, {"A": 13, "C": 11, "F": 12, "H": 12, "I": 15})
    chart = BarChart()
    chart.title, chart.width, chart.height = "Orders per day: this year and last year", 28, 11
    chart.add_data(Reference(ws, min_col=2, max_col=3, min_row=3, max_row=last), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=4, max_row=last))
    chart.y_axis.delete = chart.x_axis.delete = False
    ws.add_chart(chart, "K3")


def sheet_weekly(wb, etsy, as_of):
    ws = wb.create_sheet("Week by week")
    title(ws, "The last 13 full weeks (Monday to Sunday), against the same weeks 1 and 2 years earlier")
    last_sunday = as_of if as_of.weekday() == 6 else as_of - timedelta(days=as_of.weekday() + 1)
    rows = []
    for k in range(12, -1, -1):
        end = last_sunday - timedelta(weeks=k)
        start = end - timedelta(days=6)
        now, y1, y2 = (totals(window(etsy, start - YEAR * n, end - YEAR * n)) for n in (0, 1, 2))
        rows.append([f"{start:%d %b}", now["orders"], y1["orders"], y2["orders"], change(now["orders"], y1["orders"]),
                     now["takings"], y1["takings"], change(now["takings"], y1["takings"]), now["candles"], y1["candles"]])
    last = put_table(ws, 3, ["Week starting", "Orders", "1 year earlier", "2 years earlier", "Change on 1 year", "Takings",
                             "Takings 1 year earlier", "Change", "Candles", "Candles 1 year earlier"], rows,
                     [None, '#,##0', '#,##0', '#,##0', PCT, MONEY, MONEY, PCT, '#,##0', '#,##0'])
    ws.row_dimensions[3].height = 32
    widths(ws, {"A": 13, "C": 11, "D": 11, "E": 11, "G": 13, "J": 13})
    chart = LineChart()
    chart.title, chart.width, chart.height = "Orders per week", 26, 11
    chart.add_data(Reference(ws, min_col=2, max_col=4, min_row=3, max_row=last), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=4, max_row=last))
    chart.y_axis.delete = chart.x_axis.delete = False
    for series in chart.series:
        series.smooth = False
    ws.add_chart(chart, "A19")


def by_type(orders):
    pieces = Counter()
    for o in orders:
        for i in o["items"]:
            pieces[i["kind"]] += i["pieces"]
    return pieces


def sheet_products(wb, orders, etsy, as_of):
    ws = wb.create_sheet("What was ordered")
    title(ws, "Pieces ordered by type (a '20 TL' pack counts as 20 tealights)",
          "Left: Etsy against before. Right: all channels (Etsy, eBay, website, manual) for the same days.")
    w7, w28 = as_of - timedelta(days=6), as_of - timedelta(days=27)
    sets = [by_type(window(etsy, w7, as_of)), by_type(window(etsy, w7 - timedelta(7), as_of - timedelta(7))),
            by_type(window(etsy, w7 - YEAR, as_of - YEAR)), by_type(window(etsy, w28, as_of)),
            by_type(window(etsy, w28 - YEAR, as_of - YEAR)),
            by_type(window(orders, w7, as_of)), by_type(window(orders, w28, as_of))]
    heads = ["Type", "Last 7 days", "7 days before", "Same 7 days last year", "Last 28 days", "Same 28 days last year",
             "All channels, 7 days", "All channels, 28 days"]
    rows = [[name] + [s.get(name, 0) for s in sets] for name, _ in TYPES if any(s.get(name) for s in sets)]
    rows.append(["All candles"] + [sum(v for k, v in s.items() if k in CANDLE_TYPES) for s in sets])
    last = put_table(ws, 4, heads, rows, [None] + ['#,##0'] * 7)
    for c in range(1, 9):
        ws.cell(row=last, column=c).font = Font(bold=True)
    ws.row_dimensions[4].height = 32

    # by SKU, all channels
    top = last + 3
    ws.cell(row=top - 1, column=1, value="Every item ordered in the last 28 days, all channels").font = Font(bold=True)
    sku = {}
    for start, packs_i, pieces_i in ((w7, 0, 1), (w28, 2, 3)):
        for o in window(orders, start, as_of):
            for i in o["items"]:
                row = sku.setdefault((i["kind"], i["sku"]), [0, 0, 0, 0])
                row[packs_i] += i["qty"]
                row[pieces_i] += i["pieces"]
    order_of = {name: n for n, (name, _) in enumerate(TYPES)}
    detail = [[kind, code] + v for (kind, code), v in sorted(sku.items(), key=lambda kv: (order_of[kv[0][0]], -kv[1][3], kv[0][1]))]
    put_table(ws, top, ["Type", "SKU", "Packs, 7 days", "Pieces, 7 days", "Packs, 28 days", "Pieces, 28 days"], detail,
              [None, None, '#,##0', '#,##0', '#,##0', '#,##0'])
    widths(ws, {"A": 32, "B": 24, "C": 14, "D": 20, "E": 15, "F": 22, "G": 20, "H": 21})


def sheet_channels(wb, orders, as_of):
    ws = wb.create_sheet("Channels")
    title(ws, "All channels (eBay and website history only starts late September 2026, so no last-year figures)")
    rows = []
    for label, days in (("Last 7 days", 6), ("Last 28 days", 27)):
        here = window(orders, as_of - timedelta(days=days), as_of)
        for channel in ("Etsy", "eBay", "Website", "Manual / draft", "Other"):
            t = totals([o for o in here if o["channel"] == channel])
            if t["orders"]:
                rows.append([label, channel, t["orders"], t["takings"], t["average"], t["candles"]])
        t = totals(here)
        rows.append([label, "All", t["orders"], t["takings"], t["average"], t["candles"]])
    put_table(ws, 3, ["Period", "Channel", "Orders", "Takings", "Average order", "Candles"], rows,
              [None, None, '#,##0', MONEY, MONEY2, '#,##0'])
    for r in range(4, 4 + len(rows)):
        if ws.cell(row=r, column=2).value == "All":
            for c in range(1, 7):
                ws.cell(row=r, column=c).font = Font(bold=True)
    widths(ws, {"A": 14, "B": 16, "D": 12, "E": 14})


def sheet_orders(wb, orders, as_of, today):
    ws = wb.create_sheet("Orders")
    title(ws, "Every order in the last 14 days (and today so far), newest first")
    recent = sorted(window(orders, as_of - timedelta(days=13), today), key=lambda o: o["dt"], reverse=True)
    rows = [[o["dt"].strftime("%Y-%m-%d %H:%M"), DAYS[o["dt"].weekday()], o["channel"], o["number"],
             ", ".join(f"{i['qty']} x {i['sku']}" for i in o["items"]), o["candles"], o["total"],
             "Priority" if o["priority"] else ""] for o in recent]
    put_table(ws, 3, ["Ordered", "Day", "Channel", "Order", "Items", "Candles", "Value", "Postage"], rows,
              [None, None, None, None, None, '#,##0', MONEY2, None])
    for r in range(4, 4 + len(rows)):
        ws.cell(row=r, column=5).alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A4"
    ws.auto_filter.ref = f"A3:H{3 + len(rows)}"
    widths(ws, {"A": 17, "B": 6, "C": 14, "D": 14, "E": 60, "F": 9, "G": 10, "H": 10})


def sheet_notes(wb, orders, as_of):
    ws = wb.create_sheet("Read me")
    recent = [i for o in window(orders, as_of - timedelta(days=27), as_of) for i in o["items"]]
    guessed = sum(i["qty"] for i in recent if i["how"] != "sku")
    lines = [
        "How the comparisons work",
        "Last year = the same weekdays 52 weeks (364 days) earlier, never the same calendar date. So Saturdays meet Saturdays.",
        "Every compared period has the same number of each weekday. Months are not compared: they differ in length and weekends.",
        "Typical = the average of that same window 1, 2 and 3 years earlier. It smooths out one odd year.",
        "A single day is mostly chance; 7 days is a fair signal; 28 days is the one to trust.",
        "Moving dates still shift things: Easter, Mothering Sunday, Black Friday, and the last posting days before Christmas.",
        "",
        "Orders and takings: cancelled and fully refunded orders are left out. Takings include postage, before fees.",
        "Candles = pieces in the candle types. Honey, beeswax, wax melts, Advent and pillar sets are counted separately.",
        f"Items counted from the title or unknown (no recognised SKU) in the last 28 days: {guessed} pack(s). Add SKUs to fix.",
        "A new kind of product needs a line in sku_types.py.",
        "No names or addresses are in this file.",
    ]
    for n, text in enumerate(lines, start=1):
        ws.cell(row=n, column=1, value=text)
    ws["A1"].font = Font(bold=True, size=14)
    ws.column_dimensions["A"].width = 125


def build(orders, as_of, today):
    etsy = [o for o in orders if o["channel"] == "Etsy"]
    wb = Workbook()
    sheet_summary(wb, etsy, as_of, max(o["dt"] for o in etsy), today)
    sheet_daily(wb, etsy, as_of)
    sheet_weekly(wb, etsy, as_of)
    sheet_products(wb, orders, etsy, as_of)
    sheet_channels(wb, orders, as_of)
    sheet_orders(wb, orders, as_of, today)
    sheet_notes(wb, orders, as_of)
    return wb


def main(argv=None):
    ap = argparse.ArgumentParser(description="Daily / weekly Excel report, from orders.db.")
    ap.add_argument("--as-of", metavar="YYYY-MM-DD", help="Last full day to report (default: yesterday).")
    ap.add_argument("--out", metavar="FILE.xlsx", help="File to write (default: reports\\Short-term-DATE.xlsx).")
    ap.add_argument("--no-open", action="store_true", help="Do not open the file afterwards.")
    args = ap.parse_args(argv)
    today = date.today()
    as_of = datetime.strptime(args.as_of, "%Y-%m-%d").date() if args.as_of else today - timedelta(days=1)
    orders = load_orders()
    if not any(o["channel"] == "Etsy" for o in orders):
        print("No order details in the database yet. Run: python backfill_orders.py")
        return 1
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports", f"Short-term-{as_of:%Y-%m-%d}.xlsx")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    out = save_workbook(build(orders, as_of, today if not args.as_of else as_of), out)
    etsy = [o for o in orders if o["channel"] == "Etsy"]
    week = totals(window(etsy, as_of - timedelta(days=6), as_of))
    last = totals(window(etsy, as_of - timedelta(days=6) - YEAR, as_of - YEAR))
    print(f"Etsy, 7 days to {as_of:%a %d %b}: {week['orders']} orders, £{week['takings']:,.0f}, {week['candles']:,} candles"
          f"  (same days last year: {last['orders']} orders, £{last['takings']:,.0f}, {last['candles']:,} candles)")
    print(f"Saved {out}")
    if not args.no_open and hasattr(os, "startfile"):
        try:
            os.startfile(out)
        except OSError as e:
            print(f"Could not open it by itself: {e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
