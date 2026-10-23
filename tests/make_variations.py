"""Test statements covering every common way Indian banks print a statement (names and numbers made up).

Each variation changes one or more things: how amounts / balances / dates are written, column order,
single amount column, Hindi headings, page breaks with B/F - C/F, totals, no balance column, etc.
make_all(folder) -> {name: (pdf_path, expected)}
"""
import os
import sys
from datetime import date, timedelta

from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

_FREESANS = "/usr/share/fonts/truetype/freefont/FreeSans.ttf"
HAS_HINDI = os.path.exists(_FREESANS)
if HAS_HINDI:
    pdfmetrics.registerFont(TTFont("FreeSans", _FREESANS))

# ------------------------------------------------------------------ the canonical account
TXNS = [  # (day offset, narration lines, ref, debit, credit)
    (1, ["UPI/412345678901/RAMESH KUMAR/PAYMENT"], "", 1250.00, 0),
    (1, ["NEFT CR-SBIN0001234-SHREE TRADERS", "INV 1,250.00 DT 01-04"], "", 0, 100000.00),
    (2, ["CHQ PAID-MICR CTS-SURESH PATEL"], "000145", 25000.00, 0),
    (4, ["CASH DEPOSIT BY SELF"], "", 0, 5000.00),
    (4, ["ATM WDL SBI BERASIA"], "", 2000.00, 0),
    (6, ["RTGS-HDFCR52026040612345-ALPHA", "CAPITAL ADVISORS PVT LTD", "MUMBAI"], "", 0, 754136.50),
    (9, ["IMPS/P2A/612345/MOHAN LAL"], "", 64601.00, 0),
    (11, ["SMS CHARGES"], "", 17.70, 0),
    (13, ["GST PAYMENT CPIN 26041234567"], "", 18450.00, 0),
    (15, ["INTEREST CREDIT"], "", 0, 312.00),
    (18, ["TO TRANSFER-KAMLA DEVI"], "", 800000.00, 0),
    (20, ["BY CLG-CHQ 2234 VIJAY SINGH"], "002234", 0, 45000.00),
    (22, ["LOAN EMI 4521"], "", 11500.00, 0),
    (25, ["NEFT DR-UNION BANK-RAJU"], "", 7540.00, 0),
]
START = date(2026, 4, 1)
OPENING = 150000.00


def indian(v, paise=True):
    s = "%.2f" % abs(v)
    i, d = s.split(".")
    if len(i) > 3:
        head, tail = i[:-3], i[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        i = ",".join(parts + [tail])
    return i + ("." + d if paise else "")


def western(v):
    return "{:,.2f}".format(abs(v))


def rows_for(opening):
    bal = opening
    out = []
    for off, narr, ref, dr, cr in TXNS:
        bal = round(bal - dr + cr, 2)
        out.append((START + timedelta(days=off), narr, ref, dr, cr, bal))
    return out


def expected(opening, n_rows=None):
    rs = rows_for(opening)
    return {"rows": len(rs), "opening": opening, "closing": rs[-1][5],
            "dr": round(sum(r[3] for r in rs), 2), "cr": round(sum(r[4] for r in rs), 2)}


# ------------------------------------------------------------------ formatters
def f_date(fmt):
    return lambda d: d.strftime(fmt)


def bal_suffix(sep=" ", cr="Cr", dr="Dr", fmtv=indian):
    return lambda b: fmtv(b) + sep + (cr if b >= 0 else dr)


def bal_minus(fmtv=indian):
    return lambda b: ("-" if b < 0 else "") + fmtv(b)


def bal_plain(fmtv=indian):
    return lambda b: fmtv(b)


# ------------------------------------------------------------------ renderer
def render(path, spec):
    """spec keys:
      cols      : list of (key, heading, x, align)   keys: sno date vdate narr ref dr cr amt drcr bal baldrcr
      date_fmt  : function(date) -> text (may contain a space-separated time)
      amt       : function(value) -> text for debit / credit
      empty     : text printed in the empty debit/credit column ('' = nothing)
      bal       : function(balance) -> text
      signed    : function(dr, cr) -> text for a single 'amt' column
      drcr_word : function(dr, cr) -> 'Dr' / 'Cr' for a 'drcr' column
      newest    : print newest first
      per_page  : rows per page (page breaks)
      repeat_header, bf_cf, totals, opening_line, landscape, font, title, opening
    """
    opening = spec.get("opening", OPENING)
    rows = rows_for(opening)
    if spec.get("newest"):
        rows = list(reversed(rows))
    size = landscape(A4) if spec.get("landscape") else A4
    W, H = size
    c = canvas.Canvas(path, pagesize=size)
    font = spec.get("font", "Helvetica")
    bold = "Helvetica-Bold" if font == "Helvetica" else font
    fs = 7.5
    per_page = spec.get("per_page", 40)
    cols = spec["cols"]
    colx = {k: (x, a) for k, _h, x, a in cols}
    pitch = 11

    def put(key, y, text):
        if not text or key not in colx:
            return
        x, a = colx[key]
        (c.drawRightString if a == "r" else c.drawString)(x, y, text)

    def head(y):
        c.setFont(bold, fs)
        for k, h, x, a in cols:
            for n, part in enumerate(h.split("\n")):
                (c.drawRightString if a == "r" else c.drawString)(x, y - n * 9, part)
        c.setFont(font, fs)
        return y - 9 * max(len(h.split("\n")) for _k, h, _x, _a in cols) - 8

    def page_top(first):
        c.setFont(bold, 11)
        c.drawString(40, H - 45, spec.get("title", "Sample Bank Ltd - Statement of Account"))
        c.setFont(font, 8)
        y = H - 62
        if first:
            for t in ("Account Name : SAMPLE ENTERPRISES", "Account No : " + spec.get("account", "0012345678901"),
                      "Statement Period : %s to %s" % (START.strftime("%d/%m/%Y"),
                                                        (START + timedelta(days=29)).strftime("%d/%m/%Y"))):
                c.drawString(40, y, t)
                y -= 11
        y -= 6
        if first or spec.get("repeat_header", True):
            y = head(y)
        return y

    y = page_top(True)
    if spec.get("opening_line") and not spec.get("newest"):
        put("date", y, spec["date_fmt"](START))
        put("narr", y, "OPENING BALANCE")
        put("bal", y, spec["bal"](opening))
        if spec.get("no_bal"):
            put("cr", y, indian(opening) + " Cr")
        if "baldrcr" in colx:
            put("bal", y, spec["bal"](opening))
            put("baldrcr", y, "Cr" if opening >= 0 else "Dr")
        y -= pitch
    page_dr = page_cr = 0.0
    sno = 0
    for i, (d, narr, ref, dr, cr, bal) in enumerate(rows):
        if i and i % per_page == 0:
            if spec.get("bf_cf"):
                put("narr", y, "CARRIED FORWARD")
                put("bal", y, spec["bal"](rows[i - 1][5]))
            if spec.get("page_totals"):
                y -= pitch
                put("narr", y, "PAGE TOTAL")
                put("dr", y, spec["amt"](page_dr))
                put("cr", y, spec["amt"](page_cr))
            c.showPage()
            page_dr = page_cr = 0.0
            y = page_top(False)
            if spec.get("bf_cf"):
                put("narr", y, "BROUGHT FORWARD")
                put("bal", y, spec["bal"](rows[i - 1][5]))
                y -= pitch
        sno += 1
        c.setFont(font, fs)
        put("sno", y, str(sno))
        dt = spec["date_fmt"](d)
        if spec.get("date_two_lines") and " " in dt:
            a, b = dt.split(" ", 1)
            put("date", y, a)
            put("date", y - 9, b)
        else:
            put("date", y, dt)
        if "vdate" in colx:
            put("vdate", y, spec.get("vdate_fmt", spec["date_fmt"])(d))
        for n, part in enumerate(narr):
            put("narr", y - n * 9, part)
        put("ref", y, ref)
        fy = y - spec.get("fig_drop", 0)
        if "dr" in colx:
            put("dr", fy, spec["amt"](dr) if dr else spec.get("empty", ""))
            put("cr", fy, spec["amt"](cr) if cr else spec.get("empty", ""))
        if "amt" in colx:
            put("amt", fy, spec["signed"](dr, cr))
        if "drcr" in colx:
            put("drcr", fy, spec["drcr_word"](dr, cr))
        if "bal" in colx:
            put("bal", fy, spec["bal"](bal))
        if "baldrcr" in colx:
            put("baldrcr", fy, "Cr" if bal >= 0 else "Dr")
        page_dr += dr
        page_cr += cr
        y -= max(len(narr), 2 if spec.get("date_two_lines") else 1) * 9 + (pitch - 9) + 2
    if spec.get("totals"):
        y -= 4
        put("narr", y, "TOTAL")
        tdr = sum(r[3] for r in rows)
        tcr = sum(r[4] for r in rows)
        if "dr" in colx:
            put("dr", y, spec["amt"](tdr))
            put("cr", y, spec["amt"](tcr))
        y -= pitch
        put("narr", y, "CLOSING BALANCE")
        if spec.get("no_bal"):
            put("cr", y, indian(rows[-1][5]) + " Cr")
        if "bal" in colx:
            put("bal", y, spec["bal"](rows[0][5] if spec.get("newest") else rows[-1][5]))
    c.setFont(font, 7)
    c.drawString(40, 30, "This is a computer generated statement.")
    c.save()


# ------------------------------------------------------------------ standard column sets
STD = [("date", "Txn Date", 40, "l"), ("vdate", "Value Date", 92, "l"), ("narr", "Narration", 144, "l"),
       ("ref", "Chq/Ref No.", 330, "l"), ("dr", "Debit", 430, "r"), ("cr", "Credit", 490, "r"),
       ("bal", "Balance", 560, "r")]
NO_VD = [("date", "Date", 40, "l"), ("narr", "Particulars", 100, "l"), ("ref", "Chq No", 330, "l"),
         ("dr", "Withdrawals", 430, "r"), ("cr", "Deposits", 490, "r"), ("bal", "Balance", 560, "r")]

D1 = f_date("%d/%m/%Y")


def V(**kw):
    base = {"cols": STD, "date_fmt": D1, "amt": indian, "empty": "", "bal": bal_suffix()}
    base.update(kw)
    return base


SPECS = {
    # ---- amounts
    "amt_inr_prefix_credit_first": V(
        cols=[("sno", "S.No", 30, "l"), ("date", "Date", 55, "l"), ("vdate", "Value Date", 105, "l"),
              ("ref", "Transaction\nReference No.", 155, "l"), ("narr", "Remarks", 230, "l"),
              ("cr", "Credit", 440, "r"), ("dr", "Debit", 500, "r"), ("bal", "Available\nBalance (INR)", 565, "r")],
        amt=lambda v: "INR %s" % ("%.2f" % v).rstrip("0").rstrip("."), empty="INR 0", bal=bal_plain(western)),
    "amt_rs_prefix": V(amt=lambda v: "Rs. " + indian(v), bal=lambda b: "Rs. " + indian(b) + (" Cr" if b >= 0 else " Dr")),
    "amt_rupee_symbol": V(amt=lambda v: "₹" + indian(v), bal=lambda b: "₹ " + indian(b),
                          font="FreeSans" if HAS_HINDI else "Helvetica"),
    "amt_western": V(amt=western, bal=bal_plain(western)),
    "amt_no_commas": V(amt=lambda v: "%.2f" % v, bal=lambda b: "%.2f" % b),
    "amt_no_paise": V(amt=lambda v: indian(v, paise=False) if v == int(v) else indian(v),
                      bal=bal_plain()),
    "amt_empty_zero": V(empty="0.00"),
    "amt_empty_dash": V(empty="-"),
    "amt_empty_zero_int": V(empty="0"),
    # ---- single amount column
    "single_signed_minus": V(cols=[("date", "Date", 40, "l"), ("narr", "Description", 100, "l"),
                                   ("ref", "Ref No", 330, "l"), ("amt", "Amount", 470, "r"),
                                   ("bal", "Balance", 560, "r")],
                             signed=lambda dr, cr: ("-" + indian(dr)) if dr else indian(cr), bal=bal_plain()),
    "single_amount_suffix": V(cols=[("date", "Date", 40, "l"), ("narr", "Description", 100, "l"),
                                    ("amt", "Amount", 470, "r"), ("bal", "Balance", 560, "r")],
                              signed=lambda dr, cr: indian(dr) + " Dr" if dr else indian(cr) + " Cr",
                              bal=bal_suffix()),
    "single_amount_bracket_suffix": V(cols=[("date", "Date", 40, "l"), ("narr", "Description", 100, "l"),
                                            ("amt", "Amount", 470, "r"), ("bal", "Balance", 560, "r")],
                                      signed=lambda dr, cr: indian(dr) + "(Dr)" if dr else indian(cr) + "(Cr)",
                                      bal=bal_suffix(sep="")),
    "single_amount_drcr_col": V(cols=[("date", "Date", 40, "l"), ("narr", "Description", 100, "l"),
                                      ("amt", "Amount", 440, "r"), ("drcr", "Dr/Cr", 470, "l"),
                                      ("bal", "Balance", 560, "r")],
                                signed=lambda dr, cr: indian(dr or cr), drcr_word=lambda dr, cr: "Dr" if dr else "Cr",
                                bal=bal_suffix()),
    "single_amount_typecol_DC": V(cols=[("date", "Date", 40, "l"), ("narr", "Description", 100, "l"),
                                        ("drcr", "Type", 380, "l"), ("amt", "Amount", 470, "r"),
                                        ("bal", "Balance", 560, "r")],
                                  signed=lambda dr, cr: indian(dr or cr), drcr_word=lambda dr, cr: "DR" if dr else "CR",
                                  bal=bal_plain()),
    # ---- balances
    "bal_minus_overdrawn": V(opening=-2000000.00, bal=bal_minus()),
    "bal_plain_overdrawn_cc": V(opening=-2000000.00, bal=bal_plain()),
    "bal_suffix_nospace_overdrawn": V(opening=-2000000.00, bal=bal_suffix(sep="", cr="CR", dr="DR")),
    "bal_drcr_separate_col": V(opening=-2000000.00,
                               cols=STD[:-1] + [("bal", "Balance", 540, "r"), ("baldrcr", "Dr/Cr", 560, "l")],
                               bal=bal_plain()),
    "bal_bracket_overdrawn": V(opening=-2000000.00, bal=lambda b: ("(%s)" % indian(b)) if b < 0 else indian(b)),
    "bal_lowercase_suffix": V(bal=bal_suffix(cr="cr", dr="dr")),
    # ---- dates
    "date_dd_mm_yy": V(date_fmt=f_date("%d-%m-%y")),
    "date_dd_mon_yyyy": V(date_fmt=f_date("%d-%b-%Y")),
    "date_dd_mon_yy_space": V(date_fmt=f_date("%d %b %y")),
    "date_dd_mon_yyyy_space": V(date_fmt=f_date("%d %b %Y")),
    "date_iso": V(date_fmt=f_date("%Y-%m-%d")),
    "date_dots": V(date_fmt=f_date("%d.%m.%Y")),
    "date_with_time": V(date_fmt=f_date("%d/%m/%Y %H:%M:%S"), vdate_fmt=D1,
                        cols=[("date", "Txn Date", 40, "l"), ("vdate", "Value Date", 120, "l"),
                              ("narr", "Narration", 170, "l"), ("dr", "Debit", 430, "r"),
                              ("cr", "Credit", 490, "r"), ("bal", "Balance", 560, "r")]),
    "date_time_two_lines": V(date_fmt=f_date("%d/%m/%Y %I:%M %p"), date_two_lines=True, cols=NO_VD),
    "date_mon_upper_dashes": V(date_fmt=lambda d: d.strftime("%d-%b-%y").upper(), cols=NO_VD),
    # ---- layout
    "newest_first_multi_page": V(newest=True, per_page=5),
    "multi_page_header_once": V(per_page=5, repeat_header=False),
    "multi_page_bf_cf_page_totals": V(per_page=5, bf_cf=True, page_totals=True, opening_line=True),
    "opening_and_totals_rows": V(opening_line=True, totals=True),
    "serial_no_first": V(cols=[("sno", "Sl No", 30, "l")] + [(k, h, x + 20 if x < 400 else x, a)
                                                             for k, h, x, a in STD]),
    "figures_lower_than_date": V(fig_drop=5),
    "landscape_wide": V(landscape=True,
                        cols=[("date", "Post Date", 40, "l"), ("vdate", "Value Date", 110, "l"),
                              ("narr", "Description", 180, "l"), ("ref", "Cheque Number", 470, "l"),
                              ("dr", "Withdrawal Amt", 640, "r"), ("cr", "Deposit Amt", 720, "r"),
                              ("bal", "Closing Balance", 800, "r")]),
    "headings_two_line": V(cols=[("date", "Tran\nDate", 40, "l"), ("narr", "Particulars", 100, "l"),
                                 ("ref", "Cheque\nNo.", 330, "l"), ("dr", "Withdrawal\n(Dr)", 430, "r"),
                                 ("cr", "Deposit\n(Cr)", 490, "r"), ("bal", "Balance\n(INR)", 560, "r")]),
    "bal_prefix_drcr": V(opening=-2000000.00, bal=lambda b: ("Cr " if b >= 0 else "Dr ") + indian(b)),
    "single_signed_plus_minus": V(cols=[("date", "Date", 40, "l"), ("narr", "Description", 100, "l"),
                                        ("amt", "Amount (INR)", 470, "r"), ("bal", "Balance (INR)", 560, "r")],
                                  signed=lambda dr, cr: ("- " + indian(dr)) if dr else ("+ " + indian(cr)),
                                  bal=bal_plain()),
    "date_no_year_dd_mon": V(date_fmt=f_date("%d %b"), cols=NO_VD),
    "date_no_year_dd_mm": V(date_fmt=f_date("%d/%m"), cols=NO_VD),
    "amount_column_named_withdrawal_amt": V(cols=[("date", "Date", 40, "l"), ("narr", "Narration", 100, "l"),
                                                  ("ref", "Chq./Ref.No.", 300, "l"),
                                                  ("dr", "Withdrawal Amt.", 430, "r"), ("cr", "Deposit Amt.", 495, "r"),
                                                  ("bal", "Closing Balance", 565, "r")]),
    "no_balance_column_with_totals": V(cols=[("date", "Date", 40, "l"), ("narr", "Particulars", 100, "l"),
                                             ("ref", "Chq No", 360, "l"), ("dr", "Debit", 470, "r"),
                                             ("cr", "Credit", 550, "r")],
                                       opening_line=True, totals=True, no_bal=True),
}

if HAS_HINDI:
    SPECS["hindi_bilingual_headings"] = V(font="FreeSans", cols=[
        ("date", "दिनांक\nDate", 40, "l"),
        ("narr", "विवरण\nParticulars", 100, "l"),
        ("ref", "चेक सं.\nChq No", 330, "l"),
        ("dr", "नामे\nDebit", 430, "r"), ("cr", "जमा\nCredit", 490, "r"),
        ("bal", "शेष\nBalance", 560, "r")])
    SPECS["hindi_only_headings"] = V(font="FreeSans", cols=[
        ("date", "दिनांक", 40, "l"),
        ("narr", "विवरण", 100, "l"),
        ("dr", "नामे", 430, "r"), ("cr", "जमा", 490, "r"),
        ("bal", "शेष", 560, "r")])
    SPECS["hindi_only_nikasi"] = V(font="FreeSans", cols=[
        ("date", "तारीख", 40, "l"),
        ("narr", "विवरण", 100, "l"),
        ("dr", "निकासी", 430, "r"),
        ("cr", "जमा", 490, "r"),
        ("bal", "शेष राशि", 560, "r")])


def make_all(folder):
    os.makedirs(folder, exist_ok=True)
    out = {}
    for name, spec in SPECS.items():
        p = os.path.join(folder, name + ".pdf")
        render(p, spec)
        out[name] = (p, expected(spec.get("opening", OPENING)))
    return out


if __name__ == "__main__":
    print(len(make_all(sys.argv[1] if len(sys.argv) > 1 else "variations")))
