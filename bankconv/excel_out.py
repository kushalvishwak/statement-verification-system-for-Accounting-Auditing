"""Excel output: Info, Transactions, Monthly summary, Cash summary, Party summary, Group summary."""
import os
import re
from collections import OrderedDict
from datetime import date, datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .enrich import GROUPS, is_cash
from .statement import AMBER, RED, fmt_bal, r2

HEAD_FILL = PatternFill("solid", fgColor="1F4E78")
HEAD_FONT = Font(bold=True, color="FFFFFF")
AMBER_FILL = PatternFill("solid", fgColor="FFF2CC")
RED_FILL = PatternFill("solid", fgColor="F8CBAD")
GREEN_FILL = PatternFill("solid", fgColor="E2EFDA")
BOLD = Font(bold=True)
THIN = Side(style="thin", color="BFBFBF")
BOX = Border(top=THIN, bottom=THIN, left=THIN, right=THIN)
NUM = "#,##,##0.00;[Red]-#,##,##0.00;\"\""
NUM0 = "#,##,##0.00"
DATE_FMT = "DD-MM-YYYY"

TX_HEAD = ["Date", "Value date", "Narration", "Cheque / Ref no.", "Party name", "Debit", "Credit",
           "Balance", "Dr/Cr", "Group", "Remark", "Check note", "Source"]
TX_WIDTH = [11, 11, 55, 20, 26, 14, 14, 15, 6, 30, 30, 40, 12]


def _txt(v):
    """Text that Excel must not read as a formula (a narration starting with '=', '+' or '@')."""
    if isinstance(v, str) and v[:1] in ("=", "+", "@"):
        return "'" + v
    return v


_BAD_SHEET = re.compile(r"[\[\]:*?/\\]")


def _sheet_name(wb, base):
    name = _BAD_SHEET.sub("-", base).replace("'", "")[:31] or "Sheet"
    k = 2
    out = name
    while out in wb.sheetnames:
        suffix = " (%d)" % k
        out = name[:31 - len(suffix)] + suffix
        k += 1
    return out


def _head(ws, row, values, widths=None):
    for i, v in enumerate(values, 1):
        c = ws.cell(row=row, column=i, value=v)
        c.fill, c.font, c.border = HEAD_FILL, HEAD_FONT, BOX
        c.alignment = Alignment(vertical="center", wrap_text=True)
        if widths:
            ws.column_dimensions[get_column_letter(i)].width = widths[i - 1]


class View(object):
    """A statement (or several merged files of one account) limited to the chosen period."""

    def __init__(self, st, txns, opening, label):
        self.st, self.txns, self.opening, self.label = st, txns, opening, label

    @property
    def closing(self):
        return self.txns[-1].balance if self.txns else self.opening

    @property
    def dr(self):
        return r2(sum(t.debit for t in self.txns))

    @property
    def cr(self):
        return r2(sum(t.credit for t in self.txns))


def period_view(st, start=None, end=None, label=None):
    before = [t for t in st.txns if start and t.date and t.date < start]
    inside = [t for t in st.txns if (not start or not t.date or t.date >= start) and (not end or not t.date or t.date <= end)]
    opening = before[-1].balance if before else st.opening
    acct = st.facts.get("account_no") or os.path.basename(st.file)
    return View(st, inside, opening, label or acct)


# ---------------------------------------------------------------- sheets
def _info(ws, views, meta):
    ws.title = "Info"
    ws.column_dimensions["A"].width = 30
    ws.column_dimensions["B"].width = 70
    r = 1
    ws.cell(row=r, column=1, value="Bank statement converted and checked").font = Font(bold=True, size=14)
    r += 2
    for k, v in [("Client", meta.get("client", "")), ("Converted by", meta.get("user", "")),
                 ("Converted on", datetime.now().strftime("%d-%m-%Y %H:%M")),
                 ("Period selected", meta.get("period_text", "As in statement"))]:
        ws.cell(row=r, column=1, value=k).font = BOLD
        ws.cell(row=r, column=2, value=v)
        r += 1
    for v in views:
        st = v.st
        r += 1
        ws.cell(row=r, column=1, value="Account: %s" % v.label).font = Font(bold=True, size=12)
        r += 1
        period = st.facts.get("period")
        rows = [
            ("Bank", st.bank.name),
            ("Account no.", st.facts.get("account_no", "")),
            ("Name in statement", st.facts.get("name", "")),
            ("IFSC", st.facts.get("ifsc", "")),
            ("Statement period", "%s to %s" % (period[0].strftime("%d-%m-%Y"), period[1].strftime("%d-%m-%Y")) if period else ""),
            ("File(s)", ", ".join(os.path.basename(f) for f in getattr(st, "files", [st.file]))),
            ("Opening balance", fmt_bal(v.opening) + ("  (not printed by the bank - worked back from the first row)"
                                                      if st.opening_derived else "")),
            ("Total credits", v.cr),
            ("Total debits", v.dr),
            ("Closing balance", fmt_bal(v.closing)),
            ("Entries", "%d (%d debit, %d credit)" % (len(v.txns), sum(1 for t in v.txns if t.debit), sum(1 for t in v.txns if t.credit))),
            ("Check result", "ALL ROWS TIE to the bank's running balance" if not st.has_red() else "NOT CLEAR - see notes"),
        ]
        for k, val in rows:
            ws.cell(row=r, column=1, value=k).font = BOLD
            c = ws.cell(row=r, column=2, value=val)
            if isinstance(val, float):
                c.number_format = NUM0
                c.alignment = Alignment(horizontal="left")
            if k == "Check result":
                c.fill = GREEN_FILL if not st.has_red() else RED_FILL
                c.font = BOLD
            r += 1
        lim = st.facts.get("limits")
        if lim:
            r += 1
            ws.cell(row=r, column=1, value="CC limit / drawing power / interest rate (as printed)").font = BOLD
            r += 1
            for i, h in enumerate(["Date", "Limit", "Drawing power", "Interest rate %"], 1):
                ws.cell(row=r, column=i, value=h).font = BOLD
            r += 1
            for d, l, dp, ir in lim:
                ws.cell(row=r, column=1, value=d)
                ws.cell(row=r, column=2, value=float(l.replace(",", ""))).number_format = NUM0
                ws.cell(row=r, column=3, value=float(dp.replace(",", ""))).number_format = NUM0
                ws.cell(row=r, column=4, value=float(ir))
                r += 1
        notes = list(st.info) + [m + ("   [checked by staff: %s]" % st.confirmed_notes[m] if m in st.confirmed_notes else "")
                                 for _, m in st.issues]
        if notes:
            r += 1
            ws.cell(row=r, column=1, value="Notes from the checks").font = BOLD
            r += 1
            for m in notes:
                ws.cell(row=r, column=2, value=m).alignment = Alignment(wrap_text=True)
                r += 1
        if st.removed:
            ws.cell(row=r, column=1, value="Repeated rows left out").font = BOLD
            r += 1
            for t in st.removed:
                amt = t.amount or next((m.value for m, _x in t.raw.amounts if m.value > 0), 0.0)
                ws.cell(row=r, column=2, value=_txt("%s  %s  %.2f  bal %s  (%s)" % (
                    t.date.strftime("%d-%m-%Y") if t.date else "", t.narration[:50], amt,
                    t.raw.balance.text if t.raw.balance else "", t.source)))
                r += 1
        if st.deleted:
            ws.cell(row=r, column=1, value="Rows deleted by staff").font = BOLD
            r += 1
            for t, why in st.deleted:
                ws.cell(row=r, column=2, value=_txt("%s  %s  %.2f  - reason: %s" % (
                    t.date.strftime("%d-%m-%Y") if t.date else "", t.narration[:50], t.amount, why)))
                r += 1


def _lists(wb):
    ws = wb.create_sheet("Lists")
    ws.cell(row=1, column=1, value="Groups (edit in the app Settings)").font = BOLD
    for i, g in enumerate(GROUPS, 2):
        ws.cell(row=i, column=1, value=g)
    ws.sheet_state = "hidden"
    return "Lists!$A$2:$A$%d" % (len(GROUPS) + 1)


def _transactions(ws, views, glist, combined):
    _head(ws, 1, (["Account"] if combined else []) + TX_HEAD,
          ([18] if combined else []) + TX_WIDTH)
    off = 1 if combined else 0
    dv = DataValidation(type="list", formula1="=" + glist, allow_blank=True,
                        showErrorMessage=False)
    ws.add_data_validation(dv)
    r = 2
    for v in views:
        for t in v.txns:
            vals = ([v.label] if combined else []) + [
                t.date, t.vdate, t.narration, t.ref, t.party, t.debit or None, t.credit or None,
                abs(t.balance) if t.balance is not None else None,
                ("Dr" if t.balance < 0 else "Cr") if t.balance is not None else "",
                t.group, t.remark, "; ".join(m for _, m in t.issues) + (" [confirmed by staff]" if t.confirmed else "")
                + (" [balance not printed - worked out]" if t.bal_computed else ""),
                t.source]
            for i, val in enumerate(vals, 1):
                c = ws.cell(row=r, column=i, value=_txt(val))
                c.border = BOX
            for i in (1 + off, 2 + off):
                ws.cell(row=r, column=i).number_format = DATE_FMT
            ws.cell(row=r, column=4 + off).number_format = "@"
            ws.cell(row=r, column=3 + off).alignment = Alignment(wrap_text=True, vertical="top")
            for i in (6 + off, 7 + off, 8 + off):
                ws.cell(row=r, column=i).number_format = NUM
            if t.issues and t.shown_level != "ok":
                fill = RED_FILL if t.shown_level == RED else AMBER_FILL
                ws.cell(row=r, column=12 + off).fill = fill
            r += 1
    last = r - 1
    if last >= 2:
        dv.add("%s2:%s%d" % (get_column_letter(10 + off), get_column_letter(10 + off), last))
    # totals row
    ws.cell(row=r + 1, column=3 + off, value="Total").font = BOLD
    for i in (6 + off, 7 + off):
        col = get_column_letter(i)
        c = ws.cell(row=r + 1, column=i, value="=SUBTOTAL(9,%s2:%s%d)" % (col, col, max(last, 2)))
        c.number_format, c.font = NUM0, BOLD
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = "A1:%s%d" % (get_column_letter(len(TX_HEAD) + off), max(last, 1))
    return last


def _monthly(ws, views):
    _head(ws, 1, ["Account", "Month", "Opening", "Credits", "Debits", "Closing", "Dr/Cr", "No. of entries"],
          [18, 12, 16, 16, 16, 16, 7, 14])
    r = 2
    for v in views:
        months = OrderedDict()
        for t in v.txns:
            k = (t.date.year, t.date.month) if t.date else (0, 0)
            months.setdefault(k, []).append(t)
        bal = v.opening
        for (y, m), ts in months.items():
            cr, dr = r2(sum(t.credit for t in ts)), r2(sum(t.debit for t in ts))
            close = ts[-1].balance
            vals = [v.label, date(y, m, 1) if y else "", abs(bal) if bal is not None else None, cr, dr,
                    abs(close) if close is not None else None, ("Dr" if (close or 0) < 0 else "Cr"), len(ts)]
            for i, val in enumerate(vals, 1):
                c = ws.cell(row=r, column=i, value=val)
                c.border = BOX
            ws.cell(row=r, column=2).number_format = "MMM-YYYY"
            for i in (3, 4, 5, 6):
                ws.cell(row=r, column=i).number_format = NUM0
            bal = close
            r += 1
        ws.cell(row=r, column=1, value="Total " + v.label).font = BOLD
        for i, val in ((4, v.cr), (5, v.dr), (8, len(v.txns))):
            c = ws.cell(row=r, column=i, value=val)
            c.font = BOLD
            if i < 8:
                c.number_format = NUM0
        r += 2
    ws.freeze_panes = "A2"


def _cash(ws, views):
    _head(ws, 1, ["Account", "Date", "Narration", "Cash deposit", "Cash withdrawal (incl. ATM)"], [18, 12, 60, 16, 18])
    r = 2
    monthly = OrderedDict()
    for v in views:
        for t in v.txns:
            if not is_cash(t):
                continue
            vals = [v.label, t.date, t.narration, t.credit or None, t.debit or None]
            for i, val in enumerate(vals, 1):
                ws.cell(row=r, column=i, value=_txt(val)).border = BOX
            ws.cell(row=r, column=2).number_format = DATE_FMT
            ws.cell(row=r, column=4).number_format = NUM
            ws.cell(row=r, column=5).number_format = NUM
            k = (v.label, t.date.year if t.date else 0, t.date.month if t.date else 0)
            a = monthly.setdefault(k, [0.0, 0.0, 0])
            a[0] += t.credit
            a[1] += t.debit
            a[2] += 1
            r += 1
    if r == 2:
        ws.cell(row=2, column=3, value="No cash deposits or withdrawals found in the narrations.")
    r += 1
    ws.cell(row=r, column=3, value="Month-wise").font = BOLD
    r += 1
    _head(ws, r, ["Account", "Month", "Entries", "Cash deposit", "Cash withdrawal (incl. ATM)"])
    r += 1
    for (lab, y, m), (dep, wd, n) in monthly.items():
        ws.cell(row=r, column=1, value=lab)
        c = ws.cell(row=r, column=2, value=date(y, m, 1) if y else "")
        c.number_format = "MMM-YYYY"
        ws.cell(row=r, column=3, value=n)
        ws.cell(row=r, column=4, value=r2(dep)).number_format = NUM0
        ws.cell(row=r, column=5, value=r2(wd)).number_format = NUM0
        r += 1
    ws.freeze_panes = "A2"


def _party(ws, views):
    _head(ws, 1, ["Party name (as read)", "Receipts", "Payments", "No. of entries"], [45, 16, 16, 14])
    agg = OrderedDict()
    for v in views:
        for t in v.txns:
            k = t.party or "(not identified)"
            a = agg.setdefault(k, [0.0, 0.0, 0])
            a[0] += t.credit
            a[1] += t.debit
            a[2] += 1
    r = 2
    for k, (cr, dr, n) in sorted(agg.items(), key=lambda kv: -(kv[1][0] + kv[1][1])):
        ws.cell(row=r, column=1, value=_txt(k))
        ws.cell(row=r, column=2, value=r2(cr)).number_format = NUM
        ws.cell(row=r, column=3, value=r2(dr)).number_format = NUM
        ws.cell(row=r, column=4, value=n)
        r += 1
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = "A1:D%d" % max(r - 1, 1)


def _group(ws, tx_sheet, last, off):
    _head(ws, 1, ["Group", "Credits", "Debits", "No. of entries"], [42, 16, 16, 14])
    ws.cell(row=1, column=6, value="Updates by itself when Group is changed on the Transactions sheet.").font = Font(italic=True)
    gcol = get_column_letter(10 + off)
    dcol, ccol = get_column_letter(6 + off), get_column_letter(7 + off)
    rng = lambda col: "'%s'!$%s$2:$%s$%d" % (tx_sheet, col, col, max(last, 2))
    for i, g in enumerate(GROUPS, 2):
        ws.cell(row=i, column=1, value=g)
        ws.cell(row=i, column=2, value='=SUMIFS(%s,%s,$A%d)' % (rng(ccol), rng(gcol), i)).number_format = NUM
        ws.cell(row=i, column=3, value='=SUMIFS(%s,%s,$A%d)' % (rng(dcol), rng(gcol), i)).number_format = NUM
        ws.cell(row=i, column=4, value='=COUNTIF(%s,$A%d)' % (rng(gcol), i))
    n = len(GROUPS) + 2
    ws.cell(row=n, column=1, value="Total").font = BOLD
    for c in (2, 3, 4):
        col = get_column_letter(c)
        cell = ws.cell(row=n, column=c, value="=SUM(%s2:%s%d)" % (col, col, n - 1))
        cell.font = BOLD
        if c < 4:
            cell.number_format = NUM0


def write_workbook(path, views, meta, combined=False):
    wb = Workbook()
    _info(wb.active, views, meta)
    glist = _lists(wb)
    if combined or len(views) == 1:
        ws = wb.create_sheet("Transactions")
        last = _transactions(ws, views, glist, combined and len(views) > 1)
        _group(wb.create_sheet("Group summary"), ws.title, last, 1 if (combined and len(views) > 1) else 0)
    else:
        for v in views:
            ws = wb.create_sheet(_sheet_name(wb, "Txn " + v.label))
            last = _transactions(ws, [v], glist, False)
            _group(wb.create_sheet(_sheet_name(wb, "Groups " + v.label)), ws.title, last, 0)
    _monthly(wb.create_sheet("Monthly summary"), views)
    _cash(wb.create_sheet("Cash summary"), views)
    _party(wb.create_sheet("Party summary"), views)
    wb.move_sheet("Lists", offset=len(wb.sheetnames))
    wb.save(path)
    return path
