"""Scenario tests for the bank statement tool. Run:  python tests/run_tests.py"""
import copy
import os
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
SAMPLES = os.path.join(os.path.dirname(HERE), "samples")

from bankconv.statement import read_statement, merge, verify, edit_row, RED, AMBER
from bankconv.extract import PdfLocked
from bankconv.excel_out import period_view
from bankconv.store import password_guesses
from bankconv.tokens import Money

results = []

if not os.path.exists(os.path.join(SAMPLES, "icici.pdf")):
    print("Sample statements not found in the 'samples' folder - tests skipped.")
    sys.exit(0)

# test files are made fresh from the samples (client data is not shipped inside the tool)
import tempfile
import pikepdf
TMP = tempfile.mkdtemp()
_src = pikepdf.open(os.path.join(SAMPLES, "psb.pdf"))
_src.save(os.path.join(TMP, "locked_psb.pdf"), encryption=pikepdf.Encryption(owner="own", user="NISH0604", R=6))
_ic = pikepdf.open(os.path.join(SAMPLES, "icici.pdf"))
for _n, _r in (("icici_a", range(0, 4)), ("icici_b", range(2, 6)), ("icici_c", range(0, 2)), ("icici_d", range(3, 6))):
    _o = pikepdf.new()
    for _i in _r:
        _o.pages.append(_ic.pages[_i])
    _o.save(os.path.join(TMP, _n + ".pdf"))
_b = pikepdf.open(os.path.join(SAMPLES, "bob.pdf"))
_o = pikepdf.new()
for _i in (0, 2, 3):
    _o.pages.append(_b.pages[_i])
_o.save(os.path.join(TMP, "bob_missing_page.pdf"))
HERE = TMP


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS  " if cond else "FAIL  ") + name + ("   " + detail if detail else ""))


def reds(st):
    return [m for t in st.txns for l, m in t.issues if l == RED] + [m for l, m in st.issues if l == RED]


# 1. locked PDF opens with a guessed password, without asking
client = {"name": "Nishtha Construction", "dob": "06-04-1990", "mobile": "9826000000"}
try:
    read_statement(os.path.join(HERE, "locked_psb.pdf"), [])
    check("Locked PDF is detected", False)
except PdfLocked:
    check("Locked PDF is detected", True)
st = read_statement(os.path.join(HERE, "locked_psb.pdf"), password_guesses(client))
check("Locked PDF opened from client details (no typing)", st.password == "NISH0604" and len(st.txns) == 3,
      "password found: %s" % ("yes" if st.password else "no"))

# 2. derived opening + all rows tie (ICICI, overdrawn and moving to credit)
ic = read_statement(os.path.join(SAMPLES, "icici.pdf"))
check("ICICI: 85 rows, all tie", len(ic.txns) == 85 and not reds(ic))
check("ICICI: opening worked back = 3,59,562.37 Dr", ic.opening == -359562.37 and ic.opening_derived)
check("ICICI: balance moves between Dr and Cr correctly", ic.txns[12].balance > 0 and ic.txns[11].balance < 0)

# 3. a wrong digit is caught
bad = copy.deepcopy(ic)
t = bad.txns[40]
m, x = t.raw.amounts[0]
t.raw.amounts = [(Money(m.value + 9.0, "", False, False, "x"), x)]
verify(bad)
check("A deliberately wrong digit turns the row RED", any("does not tie" in r for r in reds(bad)))
edit_row(bad, bad.txns[40], debit=m.value if bad.txns[40].debit else None,
         credit=m.value if bad.txns[40].credit else None)
check("Correcting the digit on screen clears the RED", not reds(bad))

# 4. overlapping files: duplicates removed, still ties
a = read_statement(os.path.join(HERE, "icici_a.pdf"))
b = read_statement(os.path.join(HERE, "icici_b.pdf"))
mm = merge([b, a])
check("Overlapping files merged: 85 rows, overlap removed", len(mm.txns) == 85 and len(mm.removed) > 0 and not reds(mm),
      "%d rows, %d repeated rows removed" % (len(mm.txns), len(mm.removed)))

# 5. gap between files is flagged
c = read_statement(os.path.join(HERE, "icici_c.pdf"))
d = read_statement(os.path.join(HERE, "icici_d.pdf"))
gm = merge([c, d])
check("Gap between two files is RED", any("Gap between files" in r or "does not tie" in r for r in reds(gm)))

# 6. same file twice -> every row of the second copy removed
tw = merge([read_statement(os.path.join(SAMPLES, "psb.pdf")), read_statement(os.path.join(SAMPLES, "psb.pdf"))])
check("Same statement added twice: counted once", len(tw.txns) == 3 and not reds(tw))

# 7. missing page in BoB report
bm = read_statement(os.path.join(HERE, "bob_missing_page.pdf"))
check("Missing page is RED (BoB page 2 removed)", len(reds(bm)) > 0, "; ".join(reds(bm))[:150])

# 8. BoB: bank totals, page totals, B/F balance, limits table not read as rows
bob = read_statement(os.path.join(SAMPLES, "bob.pdf"))
check("BoB: 62 rows, totals 7,32,082.67 / 7,92,022.07, closing 14,39,421.18 Dr",
      len(bob.txns) == 62 and bob.total_dr == 732082.67 and bob.total_cr == 792022.07 and bob.closing == -1439421.18
      and not reds(bob))
check("BoB: limits table kept on Info, not read as rows", len(bob.facts.get("limits", [])) >= 20)
check("BoB: 'TO TRANSFER 11,000' is a CREDIT (balance fell)", bob.txns[2].credit == 11000.0)
check("BoB: cheque no. split from party ('13 DINESH SHARMA')", any(t.ref == "13" and "DINESH" in t.narration for t in bob.txns))

# 9. period filter (FY 2025-26 out of an 18-month report)
v = period_view(bob, date(2025, 4, 1), date(2026, 3, 31))
check("Period filter FY 2025-26: opening/closing follow the balance",
      v.opening == -1499360.58 and v.closing == -1326824.94 and len(v.txns) == 38)

# 10. PSB
ps = read_statement(os.path.join(SAMPLES, "psb.pdf"))
check("PSB: 3 rows tie, opening worked back 26,831.26", len(ps.txns) == 3 and ps.opening == 26831.26 and not reds(ps))

# ---------------------------------------------------------------- layouts copied from real banks
sys.path.insert(0, HERE if os.path.exists(os.path.join(HERE, "make_synthetic.py")) else os.path.dirname(os.path.abspath(__file__)))
import make_synthetic as SYN
syn = SYN.make_all(os.path.join(TMP, "syn"))
for name, (p, exp) in syn.items():
    st = read_statement(p)
    good = (len(st.txns) == exp["rows"] and abs((st.opening or 0) - exp["opening"]) < 0.005 and
            abs((st.closing or 0) - exp["closing"]) < 0.005 and abs(st.total_dr - exp["dr"]) < 0.005 and
            abs(st.total_cr - exp["cr"]) < 0.005 and not st.has_red())
    check("Layout '%s': all rows tie, totals right" % name, good,
          "%d rows, Dr %.2f Cr %.2f" % (len(st.txns), st.total_dr, st.total_cr))

# the screen-recording case: newest-first statement, staff edits one row -> nothing else may move
nf = read_statement(syn["newest_first"][0])
before = [(t.date, t.debit, t.credit) for t in nf.txns]
check("Newest-first statement put in date order", nf.reversed and nf.txns[0].date < nf.txns[-1].date)
row = [t for t in nf.txns if abs(t.debit - 64601.0) < 0.005]
check("Amount printed lower than the date line is read (64,601.00)", len(row) == 1)
if row:
    t = row[0]
    edit_row(nf, t, debit=64601.0, balance=715083.46, balance_dr=False)
    after = [(x.date, x.debit, x.credit) for x in nf.txns]
    check("Editing a row does not move any debit to credit", before == after and not nf.has_red())
    edit_row(nf, t, credit=64601.0)
    check("A wrong side typed by staff is kept and shown RED (not silently flipped)",
          t.credit == 64601.0 and t.level == RED)
    edit_row(nf, t, debit=64601.0)
    check("Typing the right side clears it", not nf.has_red())

# client rename keeps passwords; unreadable store file is never treated as empty
import tempfile as _tf
import json as _json
os.environ["APPDATA"] = _tf.mkdtemp()
import importlib
import bankconv.store as S
importlib.reload(S)
sf = _tf.mkdtemp()
store = S.Store()
store.setup(sf, "1234")
store.save_client({"name": "Old Name"})
store.remember_password("Old Name", "PASS1")
c = store.client("Old Name")
c["name"] = "New Name"
store.save_client(c, old_name="Old Name")
check("Client rename: no duplicate, password moves", [x["name"] for x in store.clients()] == ["New Name"]
      and store.passwords("New Name") == ["PASS1"])
with open(os.path.join(sf, "clients.json"), "w") as fh:
    fh.write("{broken")
try:
    store.save_client({"name": "Another"})
    check("Damaged client list is not overwritten", False)
except S.StoreError:
    check("Damaged client list is not overwritten", open(os.path.join(sf, "clients.json")).read() == "{broken")

# grouping words
from bankconv.enrich import auto_group


class _T(object):
    def __init__(self, n, dr):
        self.narration, self.ref, self.debit, self.credit = n, "", dr, 0.0


check("'PUBLIC' / 'UNIVERSAL' are not Insurance / Salary",
      auto_group(_T("PUBLIC SCHOOL", 10.0)) == "Purchase / Supplier payment" and
      auto_group(_T("UNIVERSAL TRADERS", 10.0)) == "Purchase / Supplier payment")

# Excel: a narration starting with '=' stays text
from bankconv.excel_out import _txt
check("Narration starting with '=' is kept as text in Excel", _txt("=HYPERLINK(x)").startswith("'"))

# every common way of printing a statement (amounts, balances, dates, columns, Hindi headings ...)
import make_variations as MV
var = MV.make_all(os.path.join(TMP, "var"))
for name, (p, exp) in sorted(var.items()):
    st = read_statement(p)
    good = (len(st.txns) == exp["rows"] and st.opening is not None and abs(st.opening - exp["opening"]) < 0.005
            and st.closing is not None and abs(st.closing - exp["closing"]) < 0.005
            and abs(st.total_dr - exp["dr"]) < 0.005 and abs(st.total_cr - exp["cr"]) < 0.005 and not st.has_red())
    check("Format '%s'" % name, good, "%d rows, Dr %.2f Cr %.2f" % (len(st.txns), st.total_dr, st.total_cr))

# two accounts in one PDF -> RED with a clear message
_a, _b = os.path.join(TMP, "acc_a.pdf"), os.path.join(TMP, "acc_b.pdf")
MV.render(_a, MV.SPECS["date_dots"])
MV.render(_b, dict(MV.SPECS["date_dots"], opening=50000.0, account="0098765432109"))
_o = pikepdf.new()
for _x in (_a, _b):
    _o.pages.extend(pikepdf.open(_x).pages)
_o.save(os.path.join(TMP, "two_acc.pdf"))
two = read_statement(os.path.join(TMP, "two_acc.pdf"))
check("Two accounts in one PDF are flagged RED", any("more than one account" in r for r in reds(two)))

# statement without a balance column: a wrong amount is caught by the bank's totals / closing
nb = read_statement(var["no_balance_column_with_totals"][0])
_m, _x = nb.txns[5].raw.amounts[0]
_m.value += 9.0
verify(nb)
check("No balance column: a wrong amount turns RED (bank totals)", any("totals" in r for r in reds(nb)))

# Bandhan-style statement ('INR 94815') if the sample is present
_bd = os.path.join(os.path.dirname(SAMPLES), "samples2", "hisvitals.pdf")
if os.path.exists(_bd):
    bd = read_statement(_bd)
    check("Bandhan: 70 rows tie, Dr 6,32,974.00 Cr 4,49,022.82", len(bd.txns) == 70 and not bd.has_red()
          and abs(bd.total_dr - 632974.0) < 0.005 and abs(bd.total_cr - 449022.82) < 0.005)

# scanned copy whose right edge cuts off the balance digits (Adobe Scan / phone scan of a printed statement)
try:
    import pypdfium2 as _pdfium
    _cols = [("date", "Date", 40, "l"), ("narr", "Narration", 100, "l"), ("ref", "Chq/Ref No.", 300, "l"),
             ("vdate", "Value Dt", 380, "l"), ("dr", "Withdrawal Amt.", 470, "r"), ("cr", "Deposit Amt.", 530, "r"),
             ("bal", "Closing Balance", 585, "r")]
    _sp = dict(MV.SPECS["date_dots"], cols=_cols, bal=MV.bal_plain(MV.western), amt=MV.western, empty="0.00",
               date_fmt=MV.f_date("%d/%m/%y"), vdate_fmt=MV.f_date("%d/%m/%y"))
    _src = os.path.join(TMP, "edge_src.pdf")
    MV.render(_src, _sp)
    _img = _pdfium.PdfDocument(_src)[0].render(scale=300 / 72).to_pil().convert("L")
    _exp = MV.expected(MV.OPENING)
    for _cut in (0.975, 0.979, 0.982):
        _p = os.path.join(TMP, "edge_%s.pdf" % _cut)
        _img.crop((0, 0, int(_img.size[0] * _cut), _img.size[1])).save(_p, "PDF", resolution=300)
        es = read_statement(_p)
        check("Scan with balances cut at the edge (%.3f): rows, totals and closing exact" % _cut,
              len(es.txns) == 14 and not es.has_red() and es.closing is not None
              and abs(es.closing - _exp["closing"]) < 0.005 and abs(es.total_dr - _exp["dr"]) < 0.005
              and abs(es.total_cr - _exp["cr"]) < 0.005,
              "%d rows, closing %s" % (len(es.txns), es.closing))
except ImportError:
    pass

ok = sum(1 for r in results if r[1])
print("\n%d of %d tests passed" % (ok, len(results)))
sys.exit(0 if ok == len(results) else 1)
