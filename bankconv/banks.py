"""Bank layouts. Each bank only adds small rules on top of the general reader;
the balance checks are the same for every bank."""
import re

from .tokens import parse_partial_balance, money_in_text, find_dates


GENERIC_PAGE_END = (
    "page total", "closing balance includes", "registered office", "this is a computer generated",
    "this is a system-generated", "contents of this statement", "state account branch gstn",
    "hdfc bank gstin", "generated on:", "**this is a computer", "please do not share your atm",
)
GENERIC_DOC_END = (
    "limits(s.l.", "limits (s.l.", "legends used", "statement summary", "total(curr",
    "end of report", "pages printed",
)
GENERIC_SKIP = (
    re.compile(r"^-{10,}$"), re.compile(r"^https?://", re.I), re.compile(r"^transaction details page \d+ of \d+", re.I),
    re.compile(r"^order by gl\. date", re.I),
)


class Profile(object):
    key = "general"
    name = "Other bank (general reader)"
    detect_words = ()
    page_end_words = ()
    doc_end_words = ()

    def detect(self, head_text):
        t = head_text.lower()
        return any(w in t for w in self.detect_words)

    # ---- line handling
    def skip_line(self, text):
        t = text.strip()
        return any(p.search(t) for p in GENERIC_SKIP)

    def page_end(self, low):
        return any(k in low for k in GENERIC_PAGE_END + self.page_end_words)

    def doc_end(self, low):
        return any(k in low for k in GENERIC_DOC_END + self.doc_end_words)

    def special_line(self, line):
        low = line.text.lower()
        if ("brought forward" in low or "b/f balance" in low or "balance b/f" in low) and money_in_text(line.text):
            return "bf"
        if ("opening balance" in low or "balance as on" in low) and money_in_text(line.text):
            return "open"
        if "carried forward" in low or "c/f balance" in low:
            return "cf"
        if "closing balance" in low and money_in_text(line.text):
            return "close"
        return None

    def continuation_ok(self, line, labels):
        low = line.text.lower()
        if re.search(r"\bpage\s*(no\.?)?\s*:?\s*\d+", low):
            return False
        if re.match(r"^[a-z /.()]{2,30}\s?:\s", low) and not re.match(r"^(upi|neft|imps|rtgs|nach|ach|ecs)", low):
            return False        # 'Account No : ...' style heading lines
        return True

    # ---- per-row clean-up
    def fix_row(self, row):
        pass

    # ---- statement facts printed by the bank
    def facts(self, pages_text, specials):
        """Returns dict with optional: opening, closing, total_dr, total_cr, count_dr, count_cr,
        period, account_no, name, notes(list)"""
        f = generic_facts(pages_text)
        for kind, pg, ln, _n in specials:
            if kind == "open" and "opening" not in f:
                ms = money_in_text(ln.text)
                if ms:
                    f["opening"] = ms[-1]
        return f


def generic_facts(pages_text):
    f = {}
    head = pages_text[0] if pages_text else ""
    allt = "\n".join(pages_text)
    m = re.search(r"(?i)(?:from|period)\s*:?\s*([0-9]{1,2}[-/ ][0-9A-Za-z]{2,3}[-/ ][0-9]{2,4})\s*(?:to|-)\s*:?\s*([0-9]{1,2}[-/ ][0-9A-Za-z]{2,3}[-/ ][0-9]{2,4})", allt)
    if not m:
        m = re.search(r"(?i)period\s*:?\s*([0-9]{2}-[0-9]{2}-[0-9]{4})\s*TO\s*([0-9]{2}-[0-9]{2}-[0-9]{4})", allt)
    if m:
        a = find_dates(m.group(1))
        b = find_dates(m.group(2))
        if a and b:
            f["period"] = (a[0], b[0])
    m = re.search(r"(?i)(?:a/c\s*no|account\s*(?:no|number)|acct\s*no)\.?\s*:?\s*([0-9X]{6,20})", head)
    if m:
        f["account_no"] = m.group(1)
    m = re.search(r"(?i)\b(?:IFSC?|IFS Code|RTGS/NEFT IFSC)\s*(?:code)?\s*[:‘']?\s*([A-Z]{4}0[A-Z0-9]{6})", head)
    if m:
        f["ifsc"] = m.group(1)
    accs = []
    for txt in pages_text:
        top = []
        for ln in txt.split("\n"):              # page top only: never account numbers inside narrations
            if re.match(r"\s*(\d{1,5}\s+)?\d{1,2}[-/. ]?(\d{1,2}|[A-Za-z]{3})[-/. ]", ln):
                break
            top.append(ln)
        txt = "\n".join(top[:30])
        for a in re.findall(r"(?i)(?:a/c\s*no|account\s*(?:no|number)|acct\s*no)\.?\s*:?\s*([0-9X*]{6,20})", txt):
            tail = re.sub(r"\D", "", a)[-4:]
            if len(tail) == 4 and tail not in accs:
                accs.append(tail)
    if len(accs) > 1:
        f["multi_accounts"] = accs
    labels, totals = [], []
    for phys, txt in enumerate(pages_text, 1):
        for a, b in re.findall(r"(?i)\bpage\s*(?:no\.?\s*:?)?\s*(\d{1,3})\s*(?:of|/)\s*(\d{1,3})\b", txt):
            labels.append((phys, int(a)))
            totals.append(int(b))
        if not any(p == phys for p, _n in labels):
            for a in re.findall(r"(?i)\bpage\s*(?:no\.?\s*:?)?\s*(\d{1,3})\b(?!\s*(?:of|/))", txt):
                labels.append((phys, int(a)))
                break
    if labels:
        f["page_labels"] = labels
    if totals:
        f["pages_total"] = max(set(totals), key=totals.count)
    m = re.search(r"(?i)(\d+)\s*pages printed", allt)
    if m:
        f["pages_printed"] = int(m.group(1))
    return f


# --------------------------------------------------------------------- banks
class SBI(Profile):
    key, name = "sbi", "State Bank of India"
    detect_words = ("sbin0", "state bank of india")
    page_end_words = ("please do not share",)

    def fix_row(self, row):
        # Ref column holds 'CT0AGJGMX7 TRANSFER TO 30865553356 Mr. KALYAN ...'
        if row.ref:
            first = row.ref[0]
            rest = row.ref[1:]
            if rest and re.fullmatch(r"[A-Z0-9]{1,3}", rest[0]) and not rest[0].isalpha():
                first += rest[0]
                rest = rest[1:]
            row.ref = [first]
            row.narr += rest

    def facts(self, pages_text, specials):
        f = Profile.facts(self, pages_text, specials)
        m = re.search(r"(?i)balance as on[^:\n]*:\s*([-\d,]+\.\d{2}\s*(?:CR|DR)?)", pages_text[0])
        if m:
            ms = money_in_text(m.group(1))
            if ms:
                f["opening"] = ms[0]
        m = re.search(r"(?i)account name\s*:\s*(.+)", pages_text[0])
        if m:
            f["name"] = m.group(1).strip()
        return f


class Central(Profile):
    key, name = "central", "Central Bank of India"
    glue_full = False
    detect_words = ("central bank of india", "cbin0")

    def facts(self, pages_text, specials):
        f = Profile.facts(self, pages_text, specials)
        f.pop("opening", None)            # 'Cleared Balance' is NOT the opening balance
        return f


class MPGB(Profile):
    key, name = "mpgb", "Madhya Pradesh Gramin Bank"
    detect_words = ("madhya pradesh gramin", "mprb0", "mpgb")
    doc_end_words = ("manager/chief manager",)

    def fix_row(self, row):
        keep = []
        for t in row.narr:
            if re.fullmatch(r"SNM\d{5,}|MP\d{3,6}", t) and not row.ref:
                row.ref.append(t)
            else:
                keep.append(t)
        row.narr = keep

    def facts(self, pages_text, specials):
        f = Profile.facts(self, pages_text, specials)
        allt = "\n".join(pages_text)
        m = re.search(r"(?i)opening\s*balance\s*:?\s*([\d,@]+\.\d{2}\s*(?:CR|DR)?)", allt)
        if m:
            ms = money_in_text(m.group(1).replace("@", "0"))
            if ms:
                f["opening"] = ms[0]
        for kind, pg, ln, _n in specials:
            if kind == "end" and "total" in ln.text.lower():
                ms = money_in_text(ln.text)
                if len(ms) >= 2:
                    f["total_dr"], f["total_cr"] = ms[0].value, ms[1].value
                    f["totals_include_opening"] = True
                    if len(ms) >= 3:
                        f["closing"] = ms[2]
        return f


class BOB(Profile):
    key, name = "bob", "Bank of Baroda"
    detect_words = ("bank of baroda", "barb0", "customer account ledger report")

    def special_line(self, line):
        low = line.text.lower()
        if "b/f balance" in low and money_in_text(line.text):
            return "bf"
        if "opening balance" in low and money_in_text(line.text):
            return "open"
        if "page total" in low:
            return "pagetotal"
        return None

    def page_end(self, low):
        return any(k in low for k in GENERIC_PAGE_END if k != "page total")

    def fix_row(self, row):
        # '13 DINESH SHARMA' -> cheque 13 ; '17 TO DINESH SHRAMA' -> cheque 17
        if row.narr and re.fullmatch(r"\d{1,6}", row.narr[0]) and len(row.narr) > 1:
            row.ref.insert(0, row.narr.pop(0))

    def facts(self, pages_text, specials):
        f = Profile.facts(self, pages_text, specials)
        allt = "\n".join(pages_text)
        m = re.search(r"(?im)^\s*total credit\s*:\s*([\d,]+\.\d{2})\s*\n?.*?total debit\s*:\s*([\d,]+\.\d{2})", allt, re.S)
        if m:
            f["total_cr"] = money_in_text(m.group(1))[0].value
            f["total_dr"] = money_in_text(m.group(2))[0].value
        m = re.search(r"(?i)closing balance\s*:\s*([\d,]+\.\d{2}\s*(?:Dr|Cr)?)", allt)
        if m:
            f["closing_abs"] = money_in_text(m.group(1))[0].value
        m = re.search(r"(?i)account no\s*:\s*(\d+)\s+INR\s+(.+)", allt)
        if m:
            f["account_no"], f["name"] = m.group(1), m.group(2).strip()
        lim = re.findall(r"(?m)^\s*(\d{2}-\d{2}-\d{4})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+(\d+\.\d{4})\s*$", allt)
        if lim:
            f["limits"] = sorted(set(lim), key=lambda r: (r[0][6:], r[0][3:5], r[0][:2]))
        return f


class HDFC(Profile):
    key, name = "hdfc", "HDFC Bank"
    detect_words = ("hdfc bank", "hdfc0")
    page_end_words = ("hdfc bank limited",)

    def fix_row(self, row):
        # the Chq./Ref.No. sits just before the value date on the first line
        if not row.ref:
            first_line_words = [w.text for w in row.lines[0].words]
            for t in reversed(row.narr):
                if t in first_line_words and re.fullmatch(r"\d{12,18}|[A-Z]{4,}[0-9A-Za-z]{8,}", t):
                    row.ref.append(t)
                    row.narr.remove(t)
                    break

    def facts(self, pages_text, specials):
        f = Profile.facts(self, pages_text, specials)
        allt = "\n".join(pages_text)
        m = re.search(r"(?is)statement summary.*?opening balance.*?\n\s*([\d,]+\.\d{2})\s+(\d+)\s+(\d+)\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([-\d,]+\.\d{2})", allt)
        if m:
            f["opening"] = money_in_text(m.group(1))[0]
            f["count_dr"], f["count_cr"] = int(m.group(2)), int(m.group(3))
            f["total_dr"] = money_in_text(m.group(4))[0].value
            f["total_cr"] = money_in_text(m.group(5))[0].value
            f["closing"] = money_in_text(m.group(6))[0]
        elif "closing" not in f:
            # scanned copy: the summary figures may be split over lines and cut at the right edge
            lines = allt.split("\n")
            for i, ln in enumerate(lines):
                if re.search(r"(?i)closing\s*bal", ln) and re.search(r"(?i)summary|debits|credits", ln):
                    for nxt in lines[i:i + 3]:
                        toks = nxt.split()
                        for j in range(len(toks) - 1, -1, -1):
                            pm = money_in_text(toks[j]) or []
                            pp = None if pm else parse_partial_balance(toks[j])
                            if pm or pp:
                                f["closing_part"] = pm[0] if pm else pp
                                break
                        if "closing_part" in f:
                            break
                    break
        return f


class PSB(Profile):
    key, name = "psb", "Punjab & Sind Bank"
    detect_words = ("punjab & sind", "psib0")


class ICICI(Profile):
    key, name = "icici", "ICICI Bank"
    detect_words = ("icici bank", "icic0")
    MAX_ROWS = 2000

    def facts(self, pages_text, specials):
        f = Profile.facts(self, pages_text, specials)
        f["row_limit"] = self.MAX_ROWS
        m = re.search(r"(?i)name:\s*(.+?)\s+A/C Type", pages_text[0])
        if m:
            f["name"] = m.group(1).strip()
        return f


class Bandhan(Profile):
    key, name = "bandhan", "Bandhan Bank"
    detect_words = ("bandhan bank", "bdbl0")


ALL = [SBI(), Central(), MPGB(), BOB(), HDFC(), PSB(), ICICI(), Bandhan()]
GENERAL = Profile()


def detect(head_text):
    """Pick the bank from the top part of the first page (bank name, or the IFSC printed against an
    'IFSC' label) - never from IFSC codes inside narrations."""
    low = head_text.lower()
    for p in ALL:
        if any(w in low for w in p.detect_words if not w.endswith("0")):
            return p
    m = re.search(r"(?i)\bifs\w*\s*(?:code)?\s*[:‘']?\s*([a-z]{4}0)", head_text)
    if m:
        code = m.group(1).lower()
        for p in ALL:
            if code in p.detect_words:
                return p
    return GENERAL


def by_key(key):
    for p in ALL:
        if p.key == key:
            return p
    return GENERAL
