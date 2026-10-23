"""End-to-end run on the real sample PDFs: read, check, enrich, write Excel. Prints one summary line per file."""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from bankconv.statement import read_statement, merge, RED, AMBER, fmt_bal, fmt_amt
from bankconv.enrich import enrich
from bankconv.excel_out import write_workbook, period_view
for name in sys.argv[1:]:
    t0 = time.time()
    st = merge([read_statement(os.path.join(ROOT, "samples", name + ".pdf"))])
    enrich(st)
    out = os.path.join(ROOT, "test_output", "TEST %s.xlsx" % name.upper())
    write_workbook(out, [period_view(st)], {"client": "TEST - " + name, "user": "Parallel test"})
    c = st.counts()
    rec = dict(file=name, bank=st.bank.name, seconds=round(time.time() - t0), rows=len(st.txns),
               opening=fmt_bal(st.opening), opening_derived=st.opening_derived, closing=fmt_bal(st.closing),
               debits=fmt_amt(st.total_dr), credits=fmt_amt(st.total_cr), n_dr=sum(1 for t in st.txns if t.debit),
               n_cr=sum(1 for t in st.txns if t.credit), ok=c["ok"], amber_rows=sum(1 for t in st.txns if t.level == AMBER),
               red_rows=sum(1 for t in st.txns if t.level == RED), notes=[(l, m) for l, m in st.issues],
               removed=len(st.removed))
    print(json.dumps(rec), flush=True)
