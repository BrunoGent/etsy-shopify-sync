"""Activity report: how orders flow through the year, and over the years, as an Excel workbook with charts.

    python activity_report.py                  # writes reports\\Activity-report-YYYY-MM-DD.xlsx and opens it
    python activity_report.py --no-open        # just write it
    python activity_report.py --out FILE.xlsx  # choose the file name

Reads orders.db only (read-only; nothing is sent anywhere). The workbook holds totals only: no customer
names, emails or addresses. Cancelled and fully refunded orders are left out. Needs: pip install openpyxl
Run backfill_orders.py first if the full history is not in the database yet.
"""
import argparse
import os
import re
import sqlite3
import statistics
from collections import Counter, defaultdict
from contextlib import closing
from datetime import date, datetime

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import sync
from sku_types import CANDLE_TYPES, TYPES, classify, parse_line

SOLD = "status NOT IN ('CANCELLED', 'CANCELLED_AFTER_IMPORT') AND order_date IS NOT NULL"
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MONEY = '£#,##0'
MONEY2 = '£#,##0.00'
HEAD_FILL = PatternFill("solid", fgColor="F2B705")   # honey yellow
HEAD_FONT = Font(bold=True, color="3A2A00")


def parse_dt(text):
    try:
        return datetime.strptime((text or "")[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def load_orders():
    with closing(sqlite3.connect(f"file:{sync.DB_PATH}?mode=ro", uri=True)) as conn:
        rows = conn.execute(f"""SELECT order_date, shipped_date, grand_total, item_count, shipping_upgrade,
                                       is_gift, is_ni, country, items, buyer_user_id, buyer_name, postcode
                                FROM synced_orders WHERE {SOLD}""").fetchall()
    orders = []
    for (od, sd, total, item_count, upgrade, gift, ni, country, items, uid, name, postcode) in rows:
        dt = parse_dt(od)
        if not dt:
            continue
        key = uid or ((name or "").strip().lower(), (postcode or "").replace(" ", "").upper())
        orders.append({
            "dt": dt, "ship": parse_dt(sd), "total": total or 0.0, "items": item_count or 0,
            "priority": bool(upgrade and re.search(r"24|first|1st|priority|express", upgrade, re.I)),
            "gift": bool(gift), "ni": bool(ni), "intl": (country or "GB") != "GB",
            "lines": items or "", "buyer": key if (uid or name) else None,
        })
    return orders


def save_workbook(wb, path):
    """Saves the workbook; if that file is open in Excel (locked), saves a copy with the time in the name."""
    try:
        wb.save(path)
    except PermissionError:
        root, ext = os.path.splitext(path)
        path = f"{root} {datetime.now():%H%M%S}{ext}"
        print("The report file is open in Excel, so this one gets a new name.")
        wb.save(path)
    return path


def style_header(ws, row, ncols, start_col=1):
    for c in range(start_col, start_col + ncols):
        cell = ws.cell(row=row, column=c)
        cell.fill, cell.font = HEAD_FILL, HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def widths(ws, spec):
    for col, w in spec.items():
        ws.column_dimensions[col].width = w


def put_table(ws, top, headers, rows, formats=None, start_col=1):
    """Writes headers + rows; returns the last row number."""
    for i, h in enumerate(headers):
        ws.cell(row=top, column=start_col + i, value=h)
    style_header(ws, top, len(headers), start_col)
    for r, row in enumerate(rows, start=top + 1):
        for i, v in enumerate(row):
            cell = ws.cell(row=r, column=start_col + i, value=v)
            if formats and formats[i]:
                cell.number_format = formats[i]
    return top + len(rows)


def line_chart(ws, title, anchor, data_ref, cats_ref, y_title=None, width=26, height=11, fmt=None):
    ch = LineChart()
    ch.title, ch.width, ch.height = title, width, height
    ch.add_data(data_ref, titles_from_data=True)
    ch.set_categories(cats_ref)
    if y_title:
        ch.y_axis.title = y_title
    if fmt:
        ch.y_axis.number_format = fmt
    ch.y_axis.delete = False
    ch.x_axis.delete = False
    ws.add_chart(ch, anchor)
    return ch


def bar_chart(ws, title, anchor, data_ref, cats_ref, stacked=False, width=18, height=10, fmt=None):
    ch = BarChart()
    ch.type = "col"
    ch.title, ch.width, ch.height = title, width, height
    if stacked:
        ch.grouping, ch.overlap = "stacked", 100
    ch.add_data(data_ref, titles_from_data=True)
    ch.set_categories(cats_ref)
    if fmt:
        ch.y_axis.number_format = fmt
    ch.y_axis.delete = False
    ch.x_axis.delete = False
    ws.add_chart(ch, anchor)
    return ch


def sheet_overview(wb, orders, today):
    ws = wb.active
    ws.title = "By year"
    first_buyer_year = {}
    for o in sorted(orders, key=lambda o: o["dt"]):
        if o["buyer"] is not None and o["buyer"] not in first_buyer_year:
            first_buyer_year[o["buyer"]] = o["dt"].year
    years = sorted({o["dt"].year for o in orders})
    rows = []
    for y in years:
        os_ = [o for o in orders if o["dt"].year == y]
        n = len(os_)
        takings = sum(o["total"] for o in os_)
        returning = sum(1 for o in os_ if o["buyer"] is not None and first_buyer_year[o["buyer"]] < y)
        note = ""
        if y == years[0]:
            note = "part year (starts " + min(o["dt"] for o in os_).strftime("%d %b") + ")"
        if y == today.year:
            note = f"part year (to {today:%d %b})"
        rows.append([y, n, sum(o["items"] for o in os_), takings, takings / n if n else 0,
                     returning / n if n else 0, sum(o["priority"] for o in os_) / n if n else 0,
                     sum(o["gift"] for o in os_) / n if n else 0, note])
    ws["A1"] = "Orders and takings by year (Etsy orders, cancelled and fully refunded left out)"
    ws["A1"].font = Font(bold=True, size=14)
    last = put_table(ws, 3, ["Year", "Orders", "Items", "Takings", "Average order", "Orders from returning buyers",
                             "Priority postage", "Gift orders", "Note"], rows,
                     [None, '#,##0', '#,##0', MONEY, MONEY2, '0%', '0%', '0%', None])
    widths(ws, {"A": 8, "B": 10, "C": 10, "D": 12, "E": 14, "F": 18, "G": 12, "H": 12, "I": 26})
    ws.row_dimensions[3].height = 32
    cats = Reference(ws, min_col=1, min_row=4, max_row=last)
    bar_chart(ws, "Orders per year", "A" + str(last + 3), Reference(ws, min_col=2, min_row=3, max_row=last), cats)
    bar_chart(ws, "Takings per year (£)", "H" + str(last + 3), Reference(ws, min_col=4, min_row=3, max_row=last), cats, fmt=MONEY)

    # new vs returning buyers (orders from first-time buyers vs buyers who ordered in an earlier year)
    top = last + 26
    ws.cell(row=top - 1, column=1, value="Orders from new and returning buyers (returning = bought in an earlier year)").font = Font(bold=True)
    rows2 = [[r[0], round(r[1] * (1 - r[5])), round(r[1] * r[5])] for r in rows]
    last2 = put_table(ws, top, ["Year", "New buyers' orders", "Returning buyers' orders"], rows2, [None, '#,##0', '#,##0'])
    bar_chart(ws, "New vs returning buyers", "E" + str(top), Reference(ws, min_col=2, max_col=3, min_row=top, max_row=last2),
              Reference(ws, min_col=1, min_row=top + 1, max_row=last2), stacked=True)
    return years


def sheet_monthly(wb, orders):
    ws = wb.create_sheet("Month by month")
    by = defaultdict(lambda: [0, 0, 0.0])
    for o in orders:
        k = o["dt"].strftime("%Y-%m")
        by[k][0] += 1
        by[k][1] += o["items"]
        by[k][2] += o["total"]
    months = sorted(by)
    rows = []
    for i, m in enumerate(months):
        n, items, takings = by[m]
        window = [by[x][0] for x in months[max(0, i - 11):i + 1]]
        rows.append([m, n, items, takings, takings / n if n else 0, sum(window) / len(window)])
    ws["A1"] = "Every month, oldest first"
    ws["A1"].font = Font(bold=True, size=14)
    last = put_table(ws, 3, ["Month", "Orders", "Items", "Takings", "Average order", "Orders, 12-month average"], rows,
                     [None, '#,##0', '#,##0', MONEY, MONEY2, '#,##0'])
    ws.freeze_panes = "A4"
    widths(ws, {"A": 10, "B": 9, "C": 9, "D": 12, "E": 14, "F": 18})
    ws.row_dimensions[3].height = 32
    cats = Reference(ws, min_col=1, min_row=4, max_row=last)
    ch = line_chart(ws, "Orders per month (and the 12-month average)", "H3",
                    Reference(ws, min_col=2, min_row=3, max_row=last), cats, "Orders")
    ch.add_data(Reference(ws, min_col=6, min_row=3, max_row=last), titles_from_data=True)
    line_chart(ws, "Takings per month (£)", "H26", Reference(ws, min_col=4, min_row=3, max_row=last), cats, fmt=MONEY)


def sheet_seasonality(wb, orders, years):
    ws = wb.create_sheet("Through the year")
    ws["A1"] = "Orders per calendar month, one column per year (the shape of the year)"
    ws["A1"].font = Font(bold=True, size=14)
    grid = defaultdict(int)
    money = defaultdict(float)
    for o in orders:
        grid[(o["dt"].month, o["dt"].year)] += 1
        money[(o["dt"].month, o["dt"].year)] += o["total"]
    today = date.today()
    unfinished = lambda m, y: (y, m) >= (today.year, today.month)    # this month is still running
    rows = [[MONTHS[m - 1]] + [None if unfinished(m, y) else (grid.get((m, y), 0) or None) for y in years] for m in range(1, 13)]
    last = put_table(ws, 3, ["Month"] + [str(y) for y in years], rows, [None] + ['#,##0'] * len(years))
    ncol = len(years) + 1
    line_chart(ws, "Orders per month, year on year (whole years; the running month is left out)", "A" + str(last + 3),
               Reference(ws, min_col=3, max_col=ncol, min_row=3, max_row=last),
               Reference(ws, min_col=1, min_row=4, max_row=last), "Orders")
    top = last + 27
    ws.cell(row=top - 1, column=1, value="Takings per calendar month (£)").font = Font(bold=True)
    rows = [[MONTHS[m - 1]] + [None if unfinished(m, y) else (round(money.get((m, y), 0)) or None) for y in years] for m in range(1, 13)]
    last2 = put_table(ws, top, ["Month"] + [str(y) for y in years], rows, [None] + [MONEY] * len(years))
    line_chart(ws, "Takings per month, year on year (£)", "A" + str(last2 + 3),
               Reference(ws, min_col=3, max_col=ncol, min_row=top, max_row=last2),
               Reference(ws, min_col=1, min_row=top + 1, max_row=last2), fmt=MONEY)
    widths(ws, {"A": 9})
    ws.cell(row=last2 + 27, column=1, value="2020 (only Nov-Dec) is in the tables but not in the charts; the month still running is left blank.")


def sheet_weekly(wb, orders, years, today):
    ws = wb.create_sheet("Week by week")
    ws["A1"] = "Orders per week of the year, one column per year (ISO weeks: week 1 is the first week with a Thursday)"
    ws["A1"].font = Font(bold=True, size=14)
    grid = defaultdict(int)
    timeline = defaultdict(int)
    for o in orders:
        iso = o["dt"].isocalendar()
        grid[(iso[1], iso[0])] += 1
        timeline[(iso[0], iso[1])] += 1
    iso_years = sorted({k[1] for k in grid})
    now = today.isocalendar()
    rows = [[w] + [None if (y, w) >= (now[0], now[1]) else grid.get((w, y)) for y in iso_years] for w in range(1, 54)]
    last = put_table(ws, 3, ["Week"] + [str(y) for y in iso_years], rows, [None] + ['#,##0'] * len(iso_years))
    ws.freeze_panes = "B4"
    ncol = len(iso_years) + 1
    line_chart(ws, "Orders per week, year on year (2021 onwards)", "J3", Reference(ws, min_col=3, max_col=ncol, min_row=3, max_row=last),
               Reference(ws, min_col=1, min_row=4, max_row=last), "Orders", width=28, height=12)
    # last 104 weeks timeline
    now_key = (now[0], now[1])
    tl = [k for k in sorted(timeline) if k < now_key][-104:]
    top = last + 4
    ws.cell(row=top - 1, column=1, value="The last 104 weeks in order").font = Font(bold=True)
    rows2 = [[f"{y}-W{w:02d}", timeline[(y, w)]] for (y, w) in tl]
    last2 = put_table(ws, top, ["Week", "Orders"], rows2, [None, '#,##0'])
    line_chart(ws, "Orders per week, last two years (running week left out)", "J30", Reference(ws, min_col=2, min_row=top, max_row=last2),
               Reference(ws, min_col=1, min_row=top + 1, max_row=last2), "Orders", width=28, height=12)
    widths(ws, {"A": 11})


def sheet_rhythm(wb, orders):
    ws = wb.create_sheet("Day and hour")
    ws["A1"] = "When orders arrive (times as stored in the database)"
    ws["A1"].font = Font(bold=True, size=14)
    wd = Counter(o["dt"].weekday() for o in orders)
    hr = Counter(o["dt"].hour for o in orders)
    last = put_table(ws, 3, ["Day", "Orders"], [[DAYS[i], wd.get(i, 0)] for i in range(7)], [None, '#,##0'])
    bar_chart(ws, "Orders by day of the week", "D3", Reference(ws, min_col=2, min_row=3, max_row=last),
              Reference(ws, min_col=1, min_row=4, max_row=last))
    top = last + 20
    last2 = put_table(ws, top, ["Hour", "Orders"], [[f"{h:02d}:00", hr.get(h, 0)] for h in range(24)], [None, '#,##0'])
    bar_chart(ws, "Orders by hour of the day", "D" + str(top), Reference(ws, min_col=2, min_row=top, max_row=last2),
              Reference(ws, min_col=1, min_row=top + 1, max_row=last2), width=24)


def sheet_dispatch(wb, orders):
    ws = wb.create_sheet("Dispatch speed")
    ws["A1"] = "Days from order to dispatch, by month (orders with a dispatch date)"
    ws["A1"].font = Font(bold=True, size=14)
    by = defaultdict(list)
    for o in orders:
        if o["ship"] and o["ship"] >= o["dt"]:
            by[o["dt"].strftime("%Y-%m")].append((o["ship"] - o["dt"]).total_seconds() / 86400)
    months = sorted(by)
    rows = [[m, len(by[m]), round(statistics.mean(by[m]), 1), round(statistics.median(by[m]), 1),
             sum(1 for d in by[m] if d <= 3) / len(by[m])] for m in months]
    last = put_table(ws, 3, ["Month", "Orders", "Average days", "Median days", "Sent within 3 days"], rows,
                     [None, '#,##0', '0.0', '0.0', '0%'])
    ws.freeze_panes = "A4"
    widths(ws, {"A": 10, "E": 18})
    ws.row_dimensions[3].height = 32
    cats = Reference(ws, min_col=1, min_row=4, max_row=last)
    ch = line_chart(ws, "Days from order to dispatch", "G3", Reference(ws, min_col=3, max_col=4, min_row=3, max_row=last),
                    cats, "Days")
    ch.y_axis.scaling.min = 0


def sheet_products(wb, orders, years):
    ws = wb.create_sheet("Products by year")
    ws["A1"] = "Best sellers by year: packs sold and pieces (a pack of 20 counts as 20 pieces where the pack size is known)"
    ws["A1"].font = Font(bold=True, size=14)
    per = {y: (Counter(), Counter()) for y in years}
    by_type = Counter()
    for o in orders:
        packs, pieces = per[o["dt"].year]
        for line in o["lines"].splitlines():
            parsed = parse_line(line)
            if not parsed:
                continue
            qty, title, sku, options = parsed
            kind, pack, _ = classify(sku, title, options)
            key = sku or title[:40]
            packs[key] += qty
            pieces[key] += qty * pack
            by_type[(kind, o["dt"].year)] += qty * pack
    col = 1
    for y in years:
        packs, pieces = per[y]
        ws.cell(row=3, column=col, value=str(y)).font = Font(bold=True, size=12)
        put_table(ws, 4, ["SKU", "Packs", "Pieces"], [[k, c, pieces[k]] for k, c in packs.most_common(15)],
                  [None, '#,##0', '#,##0'], start_col=col)
        widths(ws, {get_column_letter(col): 22})
        col += 4

    ts = wb.create_sheet("Pieces by type", wb.index(ws))
    ts["A1"] = "Pieces ordered per year by type (a '20 TL' pack counts as 20 tealights)"
    ts["A1"].font = Font(bold=True, size=14)
    rows = [[name] + [by_type.get((name, y), 0) for y in years] for name, _ in TYPES]
    rows.append(["All candles"] + [sum(by_type.get((name, y), 0) for name in CANDLE_TYPES) for y in years])
    last = put_table(ts, 3, ["Type"] + [str(y) for y in years], rows, [None] + ['#,##0'] * len(years))
    for c in range(1, len(years) + 2):
        ts.cell(row=last, column=c).font = Font(bold=True)
    widths(ts, {"A": 34})
    chart = BarChart()
    chart.title, chart.width, chart.height = "Candles ordered per year", 20, 10
    chart.add_data(Reference(ts, min_col=1, max_col=len(years) + 1, min_row=last), from_rows=True, titles_from_data=True)
    chart.set_categories(Reference(ts, min_col=2, max_col=len(years) + 1, min_row=3))
    chart.y_axis.delete = chart.x_axis.delete = False
    ts.add_chart(chart, "A" + str(last + 3))


def sheet_mix(wb, orders, years):
    ws = wb.create_sheet("Order mix")
    ws["A1"] = "Share of each year's orders"
    ws["A1"].font = Font(bold=True, size=14)
    rows = []
    for y in years:
        os_ = [o for o in orders if o["dt"].year == y]
        n = len(os_)
        rows.append([y, n, sum(o["items"] > 1 for o in os_) / n, sum(o["priority"] for o in os_) / n,
                     sum(o["gift"] for o in os_) / n, sum(o["ni"] for o in os_) / n, sum(o["intl"] for o in os_) / n])
    last = put_table(ws, 3, ["Year", "Orders", "More than one item", "Priority postage", "Gift", "Northern Ireland", "Outside UK"], rows,
                     [None, '#,##0', '0.0%', '0.0%', '0.0%', '0.0%', '0.0%'])
    ws.row_dimensions[3].height = 32
    widths(ws, {"B": 9, "C": 16, "D": 14, "F": 16, "G": 12})
    line_chart(ws, "Share of orders", "A" + str(last + 3), Reference(ws, min_col=3, max_col=7, min_row=3, max_row=last),
               Reference(ws, min_col=1, min_row=4, max_row=last), fmt='0%', width=22)


def sheet_notes(wb, today, n):
    ws = wb.create_sheet("Read me")
    lines = [
        "Beemine activity report",
        f"Made {today:%d %B %Y} from orders.db ({n:,} Etsy orders sold, Nov 2020 onwards).",
        "",
        "What is counted: every Etsy order except cancelled or fully refunded ones. Partly refunded orders are counted.",
        "Takings = what the buyer paid, including postage, as Etsy recorded it (before Etsy fees, VAT not split out).",
        "eBay and web orders are NOT in this report: the database only holds them from late September 2026.",
        "2020 starts on 14 November and the current year is unfinished, so compare whole years only.",
        "Order times are as stored in the database; weeks are ISO weeks (week 1 = the week with the first Thursday).",
        "Returning buyer = bought in an earlier year (matched by Etsy buyer id, else name + postcode).",
        "Priority postage = Tracked 24 / First Class upgrades. Dispatch speed uses the shipped date Etsy recorded; the newest month looks fast because only orders already sent are in it.",
        "Pieces are worked out from the SKU ('20 TL' = 20 tealights), else from the title and pack option (sku_types.py).",
        "",
        "This file has totals only, no names, emails or addresses. It is saved in the reports folder, which Git ignores.",
        "Rebuild it any time: python activity_report.py.",
    ]
    for i, t in enumerate(lines, start=1):
        ws.cell(row=i, column=1, value=t)
    ws["A1"].font = Font(bold=True, size=14)
    ws.column_dimensions["A"].width = 120


def main(argv=None):
    ap = argparse.ArgumentParser(description="Excel activity report with charts, from orders.db.")
    ap.add_argument("--out", metavar="FILE.xlsx", help="File to write (default: reports\\Activity-report-DATE.xlsx).")
    ap.add_argument("--no-open", action="store_true", help="Do not open the file afterwards.")
    args = ap.parse_args(argv)
    today = date.today()
    orders = load_orders()
    if not orders:
        print("No order details in the database yet. Run: python backfill_orders.py")
        return 1
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports", f"Activity-report-{today:%Y-%m-%d}.xlsx")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    wb = Workbook()
    years = sheet_overview(wb, orders, today)
    sheet_monthly(wb, orders)
    sheet_seasonality(wb, orders, years)
    sheet_weekly(wb, orders, years, today)
    sheet_rhythm(wb, orders)
    sheet_dispatch(wb, orders)
    sheet_products(wb, orders, years)
    sheet_mix(wb, orders, years)
    sheet_notes(wb, today, len(orders))
    for ws in wb.worksheets:
        for ch in ws._charts:
            if isinstance(ch, LineChart):
                for ser in ch.series:
                    ser.smooth = False
    out = save_workbook(wb, out)
    print(f"Saved {len(orders):,} orders' worth of totals to {out}")
    if not args.no_open and hasattr(os, "startfile"):
        os.startfile(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
