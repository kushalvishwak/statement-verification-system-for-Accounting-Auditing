"""Runs every variation statement through the reader and checks rows, totals, opening, closing.
python tests/run_variations.py [name-filter]"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from bankconv.statement import read_statement, RED  # noqa: E402
import make_variations as MV  # noqa: E402


def run(filter_text=""):
    out = MV.make_all(os.path.join(tempfile.mkdtemp(), "var"))
    bad = 0
    for name, (p, e) in sorted(out.items()):
        if filter_text and filter_text not in name:
            continue
        try:
            st = read_statement(p)
        except Exception as ex:  # noqa: BLE001
            print("FAIL  %-34s crashed: %r" % (name, ex))
            bad += 1
            continue
        probs = []
        if len(st.txns) != e["rows"]:
            probs.append("rows %d/%d" % (len(st.txns), e["rows"]))
        if st.opening is None or abs(st.opening - e["opening"]) > 0.005:
            probs.append("opening %s/%s" % (st.opening, e["opening"]))
        if st.closing is None or abs(st.closing - e["closing"]) > 0.005:
            probs.append("closing %s/%s" % (st.closing, e["closing"]))
        if abs(st.total_dr - e["dr"]) > 0.005 or abs(st.total_cr - e["cr"]) > 0.005:
            probs.append("Dr %.2f/%.2f Cr %.2f/%.2f" % (st.total_dr, e["dr"], st.total_cr, e["cr"]))
        if st.has_red():
            r = [m for t in st.txns for l, m in t.issues if l == RED][:2] + [m for l, m in st.issues if l == RED][:2]
            probs.append("RED: " + " | ".join(r)[:160])
        narr = [t.narration for t in st.txns]
        if any("INR" in n.split() or n.strip() in ("", "-") for n in narr):
            probs.append("narration junk")
        print(("PASS  " if not probs else "FAIL  ") + "%-34s %s" % (name, "; ".join(probs)))
        bad += bool(probs)
    print("\n%d failing" % bad)
    return bad


if __name__ == "__main__":
    sys.exit(1 if run(sys.argv[1] if len(sys.argv) > 1 else "") else 0)
