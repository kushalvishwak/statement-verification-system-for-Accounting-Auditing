"""Builds test statements that copy real bank layouts (names and numbers are made up).

1. newest_first   : net-banking layout printed newest-first, two-line narration, amount printed lower
                    than the date line (the Bank of Baroda net-banking problem).
2. date_once      : co-operative bank / passbook style - date printed only on the first entry of the day.
3. eod_balance    : balance printed only on the last entry of each day.
4. amount_drcr    : one Amount column plus a Dr/Cr column.
5. cc_no_mark     : overdrawn CC account, balances printed without Dr/Cr.
"""
import os
import sys

from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas


def money(v):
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
    return i + "." + d


def header(c, y, cols, font=7.5):
    c.setFont("Helvetica-Bold", font)
    for name, x, align in cols:
        lines = name.split("\n")
        for k, ln in enumerate(lines):
            if align == "r":
                c.drawRightString(x, y - k * 9, ln)
            else:
                c.drawString(x, y - k * 9, ln)
    c.setFont("Helvetica", font)


def newest_first(path):
    rows = [  # newest first, exactly as printed by the bank
        ("28/09/2026", "HDFC BANK-MICR INWARD CLG (CTS)", "", "000014", 25000.00, None, 2529502.96),
        ("21/09/2026", "RTGS-HDFCR52026092161527524-ARYA", "FIN TRADE SERVICE", "", None, 1884000.00, 2554502.96),
        ("18/09/2026", "EBANK:1526552825/26092700416410/GS", "T", "", 401272.00, None, 670502.96),
        ("16/09/2026", "NEFT-BARBY26259054100-RAMESH", "KUMAR-STATE BANK", "", 7540.00, None, 1071774.96),
        ("12/09/2026", "NEFT-BARBP26255342875-SUNRISE", "TRAVEL PLANNERS-HDFC", "", 292255.00, None, 1079314.96),
        ("12/09/2026", "NEFT-BARBP26255342119-ANIL", "VERMA-AXIS BANK LTD", "", 50000.00, None, 1371569.96),
        ("10/09/2026", "RTGS-HDFCR52026091057196242-", "ALPHA CAPITAL ADVISORS", "", None, 754136.50, 1421569.96),
        ("08/09/2026", "NEFT-BARBY26251925851-SURESH", "PATEL-KOTAK MAH", "", 1850.00, None, 667433.46),
        ("08/09/2026", "NEFT-BARBQ26251917029-VIJAY", "SINGH-UNION", "", 8000.00, None, 669283.46),
        ("08/09/2026", "NEFT-BARBQ26251879153-MOHAN", "LAL-KOTAK MAHINDR", "", 37800.00, None, 677283.46),
        ("07/09/2026", "EBANK:1524923117//26090701378451/CB", "DT TIN20", "", 64601.00, None, 715083.46),
        ("07/09/2026", "NEFT-BARBY26250202576-KAMLA", "DEVI-HDFC", "", 120533.00, None, 779684.46),
    ]
    c = canvas.Canvas(path, pagesize=A4)
    W, H = A4
    c.setFont("Helvetica-Bold", 14)
    c.drawString(40, H - 50, "bob World Internet")
    c.drawRightString(W - 40, H - 50, "Bank of Baroda")
    c.setFont("Helvetica", 8)
    c.drawString(40, H - 80, "Main Account Holder Name :SAMPLE TRADERS PRIVATE LIMITED")
    c.drawString(40, H - 100, "Customer Id: 2NA000001")
    c.drawString(330, H - 100, "Account No: 276XXXXXXXX435")
    c.drawString(40, H - 112, "Branch Name: CBD BELAPUR, NAVI MUMBAI")
    c.drawString(40, H - 124, "IFSC Code: BARB0BELAPU")
    c.drawString(40, H - 145, "Your Account Statement as on 08/10/2026")
    c.drawString(330, H - 145, "Statement Period from 01/09/2026 to 30/09/2026")
    c.drawString(40, H - 162, "Statement of transactions in Account 276XXXXXXXX435 in INR for the period 01/09/2026 - 30/09/2026")
    cols = [("TRAN DATE", 40, "l"), ("VALUE DATE", 90, "l"), ("NARRATION", 142, "l"), ("CHQ.NO.", 300, "l"),
            ("WITHDRAWAL(DR)", 410, "r"), ("DEPOSIT(CR)", 480, "r"), ("BALANCE(INR)", 555, "r")]
    y = H - 190
    header(c, y, cols)
    y -= 18
    for d, n1, n2, chq, dr, cr, bal in rows:
        c.drawString(40, y, d)
        c.drawString(90, y, d)
        c.drawString(142, y, n1)
        if n2:
            c.drawString(142, y - 10, n2)
        if chq:
            c.drawString(300, y, chq)
        # figures are centred in the two-line cell: lower than the date line
        fy = y - 6 if n2 else y
        if dr:
            c.drawRightString(410, fy, money(dr))
        if cr:
            c.drawRightString(480, fy, money(cr))
        c.drawRightString(555, y - 3 if n2 else y, money(bal) + "Cr")
        y -= 26
    c.save()
    return {"rows": 12, "opening": 900217.46, "closing": 2529502.96, "dr": 1008851.0, "cr": 2638136.50}


def simple_table(path, title, cols, lines, info):
    c = canvas.Canvas(path, pagesize=A4)
    W, H = A4
    c.setFont("Helvetica-Bold", 12)
    c.drawString(40, H - 50, title)
    c.setFont("Helvetica", 8)
    c.drawString(40, H - 70, "Account No : 0012345678901")
    c.drawString(40, H - 82, "Statement From : 01/04/2026 To : 30/04/2026")
    y = H - 110
    header(c, y, cols)
    y -= 20
    for ln in lines:
        for text, x, align in ln:
            if align == "r":
                c.drawRightString(x, y, text)
            else:
                c.drawString(x, y, text)
        y -= 13
    c.save()
    return info


def date_once(path):
    cols = [("Date", 40, "l"), ("Particulars", 100, "l"), ("Debit", 380, "r"), ("Credit", 450, "r"), ("Balance", 540, "r")]
    L = []
    L.append([("01/04/2026", 40, "l"), ("Opening Balance", 100, "l"), ("10,000.00", 540, "r")])
    L.append([("02/04/2026", 40, "l"), ("By Cash", 100, "l"), ("5,000.00", 450, "r"), ("15,000.00", 540, "r")])
    L.append([("To Chq 101 Ramesh", 100, "l"), ("2,000.00", 380, "r"), ("13,000.00", 540, "r")])
    L.append([("To Chq 102 Suresh", 100, "l"), ("1,000.00", 380, "r"), ("12,000.00", 540, "r")])
    L.append([("05/04/2026", 40, "l"), ("By Transfer Mohan", 100, "l"), ("3,500.00", 450, "r"), ("15,500.00", 540, "r")])
    L.append([("Interest", 100, "l"), ("125.00", 450, "r"), ("15,625.00", 540, "r")])
    return simple_table(path, "Sahakari Bank Maryadit - Account Ledger", cols, L,
                        {"rows": 5, "opening": 10000.0, "closing": 15625.0, "dr": 3000.0, "cr": 8625.0})


def eod_balance(path):
    cols = [("Date", 40, "l"), ("Narration", 100, "l"), ("Withdrawal", 380, "r"), ("Deposit", 450, "r"),
            ("Balance", 540, "r")]
    L = []
    L.append([("01/04/2026", 40, "l"), ("Opening Balance", 100, "l"), ("50,000.00", 540, "r")])
    L.append([("03/04/2026", 40, "l"), ("UPI/ABC TRADERS", 100, "l"), ("4,000.00", 380, "r")])
    L.append([("03/04/2026", 40, "l"), ("NEFT/XYZ LTD", 100, "l"), ("10,000.00", 450, "r")])
    L.append([("03/04/2026", 40, "l"), ("ATM WDL", 100, "l"), ("2,000.00", 380, "r"), ("54,000.00", 540, "r")])
    L.append([("06/04/2026", 40, "l"), ("SALARY APRIL", 100, "l"), ("25,000.00", 380, "r"), ("29,000.00", 540, "r")])
    return simple_table(path, "Sample Bank - Statement of Account", cols, L,
                        {"rows": 4, "opening": 50000.0, "closing": 29000.0, "dr": 31000.0, "cr": 10000.0})


def amount_drcr(path):
    cols = [("Date", 40, "l"), ("Description", 100, "l"), ("Amount", 400, "r"), ("Dr/Cr", 420, "l"), ("Balance", 540, "r")]
    L = []
    L.append([("01-04-2026", 40, "l"), ("OPENING BALANCE", 100, "l"), ("20,000.00 Cr", 540, "r")])
    L.append([("02-04-2026", 40, "l"), ("IMPS RAJU", 100, "l"), ("1,500.00", 400, "r"), ("Dr", 420, "l"), ("18,500.00 Cr", 540, "r")])
    L.append([("04-04-2026", 40, "l"), ("CASH DEPOSIT", 100, "l"), ("7,000.00", 400, "r"), ("Cr", 420, "l"), ("25,500.00 Cr", 540, "r")])
    L.append([("09-04-2026", 40, "l"), ("CHQ PAID 445", 100, "l"), ("30,000.00", 400, "r"), ("Dr", 420, "l"), ("4,500.00 Dr", 540, "r")])
    return simple_table(path, "Sample Co-operative Bank", cols, L,
                        {"rows": 3, "opening": 20000.0, "closing": -4500.0, "dr": 31500.0, "cr": 7000.0})


def cc_no_mark(path):
    cols = [("Txn Date", 40, "l"), ("Particulars", 100, "l"), ("Debit", 380, "r"), ("Credit", 450, "r"), ("Balance", 540, "r")]
    L = []
    bal = 500000.0
    L.append([("01/04/2026", 40, "l"), ("OPENING BALANCE", 100, "l"), (money(bal), 540, "r")])
    for d, n, dr, cr in (("02/04/2026", "TO SUPPLIER A", 40000, 0), ("03/04/2026", "BY CASH", 0, 100000),
                         ("05/04/2026", "TO SUPPLIER B", 25000, 0), ("07/04/2026", "BY NEFT CUSTOMER", 0, 60000),
                         ("09/04/2026", "INT COLL", 4100, 0)):
        bal = bal + dr - cr              # overdrawn balance grows with debits
        ln = [(d, 40, "l"), (n, 100, "l"), (money(bal), 540, "r")]
        if dr:
            ln.append((money(dr), 380, "r"))
        else:
            ln.append((money(cr), 450, "r"))
        L.append(ln)
    return simple_table(path, "Sample Bank CC Account", cols, L,
                        {"rows": 5, "opening": -500000.0, "closing": -bal, "dr": 69100.0, "cr": 160000.0})


ALL = [("newest_first", newest_first), ("date_once", date_once), ("eod_balance", eod_balance),
       ("amount_drcr", amount_drcr), ("cc_no_mark", cc_no_mark)]


def make_all(folder):
    os.makedirs(folder, exist_ok=True)
    out = {}
    for name, fn in ALL:
        p = os.path.join(folder, name + ".pdf")
        out[name] = (p, fn(p))
    return out


if __name__ == "__main__":
    print(make_all(sys.argv[1] if len(sys.argv) > 1 else "synthetic"))
