"""Turns page lines into raw transaction rows (no arithmetic yet).

A transaction starts at a line that begins with a date (in the date column). Every following line
up to the next transaction belongs to it: wrapped narration, and also figures that the PDF prints a
little lower than the date line. Each figure is given a role from the table heading:
balance, or a debit / credit amount.
"""
import re
from datetime import date

from .layout import group_lines, leading_date, money_words, is_header_line
from .tokens import parse_money, money_fragment, complete_date, parse_date, parse_partial_balance, Money

ROLE_KEYS = [
    ("vdate", ("value",)),
    ("ref", ("ref", "cheque", "chq", "instrmnt", "instrument", "cheq", "utr", "चेक", "चैक")),
    ("narr", ("narration", "particulars", "description", "remarks", "details", "वरण", "ब्यौरा")),
    ("bal", ("balance", "bal.", "bal ", "शेष", "बकाया", "बाकी")),
    ("debit", ("debit", "withdraw", "withdrawl", "withdrawal", "(dr)", "dr.", "नामे", "कासी", "आहरण", "डेबिट")),
    ("credit", ("credit", "deposit", "(cr)", "cr.", "जमा", "क्रेडिट")),
    ("drcr", ("dr/cr", "cr/dr", "dr / cr", "cr / dr", "d/c", "c/d", "dr.cr", "type")),
    ("amt", ("amount", "amt")),
    ("ignore", ("branch", "entry", "verified", "user", "contra", "code", "sr no", "sr\nno", "sl no", "s.no")),
    ("tranid", ("tran id", "id")),
    ("date", ("date", "txn", "post", "gl.", "tran", "नांक", "तारीख", "तिथि")),
    ("ignore", ("sr", "no")),
]
HEADER_VOCAB = set("""date value no no. id amount amt amt. ref ref. cheque chq chq. number code debit credit balance
branch txn tran transaction particulars remarks narration description (dr) (cr) dr cr instrmnt instrument user
entry verified sr sl post deposit withdraw withdrawl withdrawal withdrawals deposits details closing gl. contra
no./cheque chq./ref.no. no/ refno bal bal. reference (inr) inr available amount type dr/cr cr/dr s.no s.no.
sl.no. posting tran. txn. opening (₹) ₹ rs. (rs.) number""".split()) | {"दिनांक", "तारीख", "विवरण", "नामे", "जमा", "शेष",
                                                                     "निकासी", "चेक", "सं.", "राशि", "बकाया"}
DATE_ROLES = ("date", "vdate", "tranid", "ignore", None)
MONEY_ROLES = ("bal", "debit", "credit", "amt")
TOTAL_WORDS = re.compile(r"(?i)\b(total|grand total|closing balance|opening balance|brought forward|carried forward|"
                         r"b/f|c/f|balance b/f|balance c/f)\b")


def _vocab_share(line):
    ws = [w.text.lower().strip(":") for w in line.words]
    return sum(1 for w in ws if w in HEADER_VOCAB) / float(len(ws) or 1)


class RawRow(object):
    def __init__(self, page, line):
        self.page = page            # Page object
        self.lines = [line] if line is not None else []
        self.date = None
        self.vdate = None
        self.narr = []
        self.ref = []
        self.tranid = []
        self.amounts = []           # list of (Money, x1); Money.col = 'dr' / 'cr' / None
        self.balance = None         # Money
        self.bal_x = None
        self.ocr_low = []           # words with low OCR confidence in amount / balance
        self.fixed = False
        self.extra = []             # notes from bank rules
        self.carried_date = None    # date taken from the row above (statements that print the date once a day)
        self.date_note = None
        self.manual_side = None     # 'dr' / 'cr' typed by staff
        self.manual = False         # whole row typed by staff
        self.seq = 0
        self.part_date = None       # ('PART', day, month) when the bank prints no year
        self.has_amt = False        # assembly helpers
        self.has_bal = False

    @property
    def top(self):
        return self.lines[0].top if self.lines else 0.0

    @property
    def bottom(self):
        return self.lines[-1].bottom if self.lines else 0.0

    @property
    def raw_text(self):
        return "\n".join(l.text for l in self.lines)

    def __repr__(self):
        return "Row(%s %s %s bal=%s %s)" % (self.date, [(a[0].value, a[0].col) for a in self.amounts],
                                         self.balance and self.balance.signed(), self.narr_text[:40],
                                         self.ref_text)

    @property
    def narr_text(self):
        return re.sub(r"\s+", " ", " ".join(self.narr)).strip()

    @property
    def ref_text(self):
        return " ".join(self.ref).strip()


# ------------------------------------------------------------ table heading
def _header_block(lines, i):
    """Lines that make up a table heading starting around line i."""
    blk = [i]
    h = max(1.0, sum(w.h for w in lines[i].words) / len(lines[i].words))
    for j in (i - 1, i - 2):
        if j >= 0 and lines[blk[0]].top - lines[j].bottom < 1.6 * h and not money_words(lines[j]) \
                and leading_date(lines[j], 2) is None and _vocab_share(lines[j]) >= 0.6:
            blk.insert(0, j)
        else:
            break
    for j in (i + 1, i + 2):
        if j < len(lines) and lines[j].top - lines[blk[-1]].bottom < 1.6 * h and not money_words(lines[j]) \
                and leading_date(lines[j], 2) is None and _vocab_share(lines[j]) >= 0.6:
            blk.append(j)
        else:
            break
    return blk


def _labels(words):
    """Group heading words into column labels (stacked words that overlap sideways join)."""
    groups = []
    for w in sorted(words, key=lambda w: w.x0):
        hit = None
        for g in groups:
            ox = min(g["x1"], w.x1) - max(g["x0"], w.x0)
            same_line_near = any(abs(o.yc - w.yc) < w.h * 0.6 and 0 <= w.x0 - o.x1 < w.h * 0.45 for o in g["w"])
            if ox > 0 or same_line_near:
                hit = g
                break
        if hit:
            hit["w"].append(w)
            hit["x0"], hit["x1"] = min(hit["x0"], w.x0), max(hit["x1"], w.x1)
        else:
            groups.append({"w": [w], "x0": w.x0, "x1": w.x1})
    out = []
    for g in groups:
        ws = sorted(g["w"], key=lambda w: (round(w.yc / max(w.h, 1)), w.x0))
        text = " ".join(w.text for w in ws).lower() + " "
        role = "ignore"
        for r, keys in ROLE_KEYS:
            if any(k in text for k in keys):
                role = r
                break
        out.append({"x0": g["x0"], "x1": g["x1"], "xc": (g["x0"] + g["x1"]) / 2, "role": role, "text": text.strip(),
                    "h": max(w.h for w in g["w"])})
    # 'Debit Amt.' / 'Balance Amt.' read as two labels: the 'Amt.' belongs to the money heading before it
    merged = []
    for l in out:
        prev = merged[-1] if merged else None
        if l["role"] == "amt" and prev is not None and prev["role"] in ("debit", "credit", "bal") and \
                l["x0"] - prev["x1"] < 4 * max(l["h"], prev["h"], 1):
            prev["x1"] = l["x1"]
            prev["xc"] = (prev["x0"] + prev["x1"]) / 2
            prev["text"] += " " + l["text"]
            continue
        merged.append(l)
    return merged


def find_header(lines):
    for i in range(len(lines)):
        if is_header_line(lines, i):
            blk = _header_block(lines, i)
            words = [w for j in blk for w in lines[j].words]
            labels = _labels(words)
            if sum(1 for l in labels if l["role"] != "ignore") >= 3:
                return blk, labels
    return None, None


def role_of(word, labels):
    if not labels:
        return None
    xc = (word.x0 + word.x1) / 2.0
    best = min(labels, key=lambda l: 0 if l["x0"] <= xc <= l["x1"] else min(abs(xc - l["x0"]), abs(xc - l["x1"])))
    return best["role"]


def _money_role(word, labels, bal_x1, width, cols=None):
    """'bal' or 'amt' plus side ('dr'/'cr'/None) for a figure on a transaction line.
    cols: right edges of the figure columns on a page without a table heading; a figure that stands in
    none of them (e.g. 'INV 1,250.00' inside the narration) is text."""
    if not labels and cols and word.x1 < min(cols) - 0.03 * width:
        return "text", None                  # left of every figure column: inside the narration
    role = role_of(word, labels) if labels else None
    has_bal_col = bool(labels) and any(l["role"] == "bal" for l in labels)
    has_money_col = bool(labels) and any(l["role"] in MONEY_ROLES for l in labels)
    if labels and role not in MONEY_ROLES:
        # figures are right-aligned and may sit under a second heading word ('Debit Amt.', 'Balance (INR)')
        money_labels = [l for l in labels if l["role"] in MONEY_ROLES]
        if money_labels:
            xc = (word.x0 + word.x1) / 2.0

            def dist(l):
                return 0 if l["x0"] <= xc <= l["x1"] else min(abs(xc - l["x0"]), abs(xc - l["x1"]))
            near = min(money_labels, key=dist)
            if dist(near) < 0.08 * width:
                role = near["role"]
    if role == "bal":
        return "bal", None
    if role == "debit":
        return "amt", "dr"
    if role == "credit":
        return "amt", "cr"
    if role == "amt":
        return "amt", None
    if (has_bal_col or has_money_col) and role in ("date", "vdate", "narr", "ref", "tranid", "drcr"):
        return "text", None          # a number written inside the narration ('INV 1,250.00 DT ...')
    # no usable heading: the right-most figure column is the balance
    if bal_x1 is not None and word.x1 >= bal_x1 - 0.035 * width:
        return "bal", None
    return "amt", None


def _row_start(ln, page, labels, is_ocr):
    """Leading date of a transaction line, or None."""
    ld = leading_date(ln, 4, page.width * 0.45)
    if ld is None:
        return None
    if labels:
        dw = ln.words[ld[3]]
        if role_of(dw, labels) not in DATE_ROLES:
            return None          # a date inside the narration column (e.g. 'Int.Coll:01-03-2026 to ...')
    return ld


def _plain_ok(labels):
    """Amounts without paise are accepted only for words standing under a money heading."""
    if not labels or not any(l["role"] in MONEY_ROLES for l in labels):
        return None

    def ok(w):
        xc = (w.x0 + w.x1) / 2.0
        for l in labels:
            if l["role"] in MONEY_ROLES and l["x0"] - 4 * w.h <= xc <= l["x1"] + 0.6 * w.h and \
                    l["x0"] - 4 * w.h <= w.x1 <= l["x1"] + 2 * w.h:
                return role_of(w, labels) in MONEY_ROLES
        return False
    return ok


def _figure_columns(xs, width):
    """Right edges of the figure columns on a page (figures are right-aligned). A column needs at least
    3 figures; a lone figure elsewhere is not a column."""
    if len(xs) < 6:
        return None
    xs = sorted(xs)
    groups = [[xs[0]]]
    for x in xs[1:]:
        if x - groups[-1][-1] < 0.02 * width:
            groups[-1].append(x)
        else:
            groups.append([x])
    cols = [g[len(g) // 2] for g in groups if len(g) >= 3]
    return cols if len(cols) >= 2 else None


def _line_monies(ln, is_ocr, labels, bal_x1, width, cols=None):
    out = []
    for i, m in money_words(ln, is_ocr, _plain_ok(labels)):
        w = ln.words[i]
        role, side = _money_role(w, labels, bal_x1, width, cols)
        if role != "text":
            out.append((i, m, role, side))
    return out


# ------------------------------------------------------------ main assembly
def build_rows(pages, profile, ocr_conf_floor=70):
    rows = []
    specials = []            # (kind, page_no, line, rows_before)
    labels = None
    stop_doc = False
    for page in pages:
        if stop_doc:
            break
        is_ocr = page.source == "ocr"
        lines = [l for l in group_lines(page.words) if not profile.skip_line(l.text)]
        hb, hl = find_header(lines)
        hset = set()
        if hl:
            labels = hl
            hset = set(hb)
            # later repeats of the heading on the same page are barriers too
            for k in range(hb[-1] + 1, len(lines)):
                txt = lines[k].text.lower()
                if "balance" in txt and not money_words(lines[k]) and \
                        sum(1 for kw in ("date", "debit", "credit", "particulars", "narration", "transaction",
                                         "withdraw", "deposit") if kw in txt) >= 2:
                    hset.add(k)
        # rows may also sit above a heading that is printed at the foot of the page (BoB ledger report);
        # page-header lines are never taken as rows because a row needs a leading date AND figures
        table_from = 0
        # right-most figure column on this page (balance column when there is no usable heading)
        xs = [ln.words[i].x1 for ln in lines[table_from:] for i, _m in money_words(ln, is_ocr)]
        if is_ocr and xs:
            # balances cut off at the right edge of a scan still mark where the balance column is
            xs += [w.x1 for ln in lines[table_from:] for j, w in enumerate(ln.words)
                   if parse_money(w.text, True) is None and w.x1 > max(xs) and
                   parse_partial_balance(w.text, ln.words[j + 1].text if j + 1 < len(ln.words) else "")]
        bal_x1 = max(xs) if xs else None
        page.bal_x1 = bal_x1
        page.money_cols = _figure_columns(xs, page.width) if not labels else None
        info = []
        for k, ln in enumerate(lines):
            if k in hset:
                info.append({"ln": ln, "barrier": True})
                continue
            monies = _line_monies(ln, is_ocr, labels, bal_x1, page.width, page.money_cols)
            frag = any(money_fragment(w.text) for w in ln.words)
            ld = _row_start(ln, page, labels, is_ocr) if k >= table_from else None
            special = profile.special_line(ln)
            info.append({"ln": ln, "barrier": False, "ld": ld, "monies": monies, "frag": frag,
                         "special": special, "start": ld is not None and not special})
        # scans printed slightly tilted: the figures + value date sit on their own line and the (often
        # unreadable) date + narration line follows just under it. Such a figure line starts a transaction.
        if is_ocr:
            for k, it in enumerate(info):
                if it["barrier"] or it.get("start") or it.get("special") or not it["monies"]:
                    continue
                ln = it["ln"]
                if TOTAL_WORDS.search(ln.text.lower()):
                    continue
                n_money = len(it["monies"])

                def _has_vdate(l):
                    return any(isinstance(parse_date(w.text)[0], date) and not parse_date(w.text)[1]
                               for w in l.words if page.width * 0.3 < w.x0 < page.width * 0.75)
                has_vdate = _has_vdate(ln)
                if not has_vdate and k + 1 < len(info) and not info[k + 1]["barrier"] and \
                        not info[k + 1]["monies"] and info[k + 1]["ln"].top - ln.bottom < 2.5 * max(ln.bottom - ln.top, 1):
                    has_vdate = _has_vdate(info[k + 1]["ln"])     # value date printed on the tilted line below
                cut_bal = any(parse_partial_balance(w.text) for w in ln.words if w.x0 > page.width * 0.75)
                prev_start = next((info[j] for j in range(k - 1, -1, -1) if info[j].get("start")), None)
                nonzero = any(m.value > 0 for _i, m, _r, _s in it["monies"])
                if has_vdate and (nonzero or cut_bal) and (n_money >= 2 or cut_bal) and (prev_start is not None or rows):
                    it["start"] = True
                    it["orphan"] = True
        # a date line starts a transaction only if it, or the lines right under it, carry figures
        pitch = _pitch([it["ln"] for it in info[table_from:] if not it["barrier"]], median=True)
        for k, it in enumerate(info):
            if it.get("start") and not it["monies"] and not it["frag"]:
                ok = False
                for j in range(k + 1, min(k + 4, len(info))):
                    nx = info[j]
                    if nx["barrier"] or nx.get("start") or nx.get("special") or \
                            nx["ln"].top - info[j - 1]["ln"].bottom > pitch * 1.6 + 1:
                        break
                    if nx["monies"]:
                        ok = True
                        break
                it["start"] = ok
        first_idx = next((k for k, it in enumerate(info) if it.get("start")), None)

        # lines above the first row of this page may finish the last row of the previous page
        carry = set()
        if rows and first_idx and rows[-1].page is not page:
            k = first_idx - 1
            below = info[first_idx]["ln"]
            while k >= table_from:
                it = info[k]
                ln = it["ln"]
                if it["barrier"] or it["monies"] or below.top - ln.bottom > pitch * 1.45 + 1 or \
                        not profile.continuation_ok(ln, labels):
                    break
                low = ln.text.lower()
                if profile.doc_end(low) or profile.page_end(low) or it["special"]:
                    break
                carry.add(k)
                below = ln
                k -= 1
            for k in sorted(carry):
                rows[-1].lines.append(info[k]["ln"])

        cur = None
        last_bottom = None
        for k, it in enumerate(info):
            if k in carry:
                continue
            ln = it["ln"]
            if it["barrier"]:
                cur = None
                continue
            low = ln.text.lower()
            before_table = first_idx is None or k < first_idx
            if profile.doc_end(low) and not before_table:
                stop_doc = True
                specials.append(("end", page.number, ln, len(rows)))
                break
            if profile.page_end(low) and not before_table:
                specials.append(("pageend", page.number, ln, len(rows)))
                break
            if it["special"]:
                specials.append((it["special"], page.number, ln, len(rows)))
                cur = None
                continue
            if it["start"]:
                cur = RawRow(page, ln)
                _mark(cur, it["monies"])
                rows.append(cur)
                last_bottom = ln.bottom
                continue
            if not before_table and it["monies"] and TOTAL_WORDS.search(low):
                ln.roles = [(m, r, sd) for _i, m, r, sd in it["monies"]]
                specials.append(("total", page.number, ln, len(rows)))
                cur = None                    # a totals line printed under the table
                continue
            if cur is None or before_table:
                continue
            gap_ok = (ln.top - last_bottom) <= pitch * 1.45 + 1
            if not gap_ok:
                cur = None
                continue
            monies = it["monies"]
            if not monies:
                if profile.continuation_ok(ln, labels):
                    cur.lines.append(ln)
                    last_bottom = ln.bottom
                else:
                    cur = None
                continue
            # a line with figures but no date
            if TOTAL_WORDS.search(low):
                cur = None                    # a totals line printed under the table
                continue
            line_bal = any(r == "bal" for _i, _m, r, _s in monies)
            line_amt = any(r == "amt" for _i, _m, r, _s in monies)
            if (line_amt and not line_bal and not cur.has_amt) or (line_bal and not line_amt and not cur.has_bal) or \
                    (not cur.has_amt and not cur.has_bal):
                cur.lines.append(ln)          # the row's figures printed a little lower than its date
                _mark(cur, monies)
                last_bottom = ln.bottom
                continue
            # a complete transaction printed without its own date (date shown once per day)
            sub = RawRow(page, ln)
            sub.parent = cur
            _mark(sub, monies)
            rows.append(sub)
            cur = sub
            last_bottom = ln.bottom
    for i, r in enumerate(rows):
        r.seq = i
    for r in rows:
        _fill(r, labels, profile, ocr_conf_floor)
    # scans printed tilted can split one transaction in two: a figure line without a readable date, and
    # right under it the date line with only '0.00'. They are joined back into one row.
    merged = []
    for r in rows:
        prev = merged[-1] if merged else None
        if prev is not None and r.page is prev.page and r.page.source == "ocr" and prev.date is None and \
                getattr(r, "parent", None) is None and \
                any(m.value > 0 for m, _x in prev.amounts) and not any(m.value > 0 for m, _x in r.amounts) and \
                r.balance is None and r.top - prev.bottom < 3 * max(prev.lines[-1].bottom - prev.lines[-1].top, 1):
            prev.lines += r.lines
            prev.date = r.date or prev.date
            prev.vdate = prev.vdate or r.vdate
            prev.narr += r.narr
            prev.ref += [x for x in r.ref if x not in prev.ref]
            prev.part_date = prev.part_date or r.part_date
            continue
        if prev is not None and r.page.source == "ocr" and not any(m.value > 0 for m, _x in r.amounts) and \
                r.balance is None and getattr(r, "parent", None) is None and r.page is prev.page:
            # only a stray '0.00' and no balance: a piece of the row above (tilted scan), not a transaction
            prev.lines += r.lines
            prev.narr += [x for x in r.narr if not re.fullmatch(r"[\d/.:-]+", x)]
            continue
        merged.append(r)
    if len(merged) != len(rows):
        rows[:] = merged
        for i, r in enumerate(rows):
            r.seq = i
    # a scanned page whose balance column is cut (many balances show only part of the paise): the last
    # digit of the other balances on that page cannot be trusted either (half a digit is often read as
    # a whole one), so they are checked the same way
    by_page = {}
    for r in rows:
        if r.page.source == "ocr" and r.balance is not None:
            by_page.setdefault(r.page.number, []).append(r)
    for pg_rows in by_page.values():
        cut = sum(1 for r in pg_rows if r.balance.partial is not None)
        if cut >= 2 and cut >= 0.3 * len(pg_rows):
            for r in pg_rows:
                b = r.balance
                if b.partial is None:
                    dec = ("%.2f" % b.value).split(".")[1]
                    r.balance = Money(float(int(b.value)), b.suffix, b.minus, True, b.text, partial=dec[:1])
    # a single 'Amount' column where debits carry a minus: the unsigned amounts are credits
    if labels and any(l["role"] == "amt" for l in labels) and \
            not any(l["role"] in ("debit", "credit") for l in labels):
        amt_ms = [m for r in rows for m, _x in r.amounts]
        if any(m.minus for m in amt_ms) and not any(m.suffix for m in amt_ms):
            for m in amt_ms:
                if not m.col:
                    m.col = "dr" if m.minus else "cr"
    # carried dates are filled after the rows above have their own dates
    for r in rows:
        if getattr(r, "parent", None) is not None and r.date is None:
            p = r.parent
            while p is not None and p.date is None:
                p = getattr(p, "parent", None)
            if p is not None:
                r.date = p.date
                r.carried_date = p.date
    return rows, specials, labels


def _mark(row, monies):
    for _i, m, role, _s in monies:
        if role == "bal":
            row.has_bal = True
        elif m.value > 0:                 # '0.00' in the empty column is not the row's amount
            row.has_amt = True


def _pitch(lines, median=False):
    gaps = []
    for a, b in zip(lines, lines[1:]):
        g = b.top - a.bottom
        if g >= 0:
            gaps.append(g)
    if not gaps:
        return 10.0
    gaps.sort()
    return max(gaps[len(gaps) // 2] if median else gaps[len(gaps) // 3], 1.0)


def _fill(row, labels, profile, floor):
    """Split a row's words into date / value date / narration / ref / amounts / balance."""
    is_ocr = row.page.source == "ocr"
    first = row.lines[0]
    used = set()
    cont_words = [w for l in row.lines[1:] for w in l.words]
    ld = None if getattr(row, "parent", None) is not None else leading_date(first, 4, row.page.width * 0.45)
    last_i = -1
    if ld is not None:
        d, last_i, rest, first_i = ld
        for k in range(first_i, last_i + 1):
            used.add(id(first.words[k]))
        if rest:
            row.tranid.append(rest)
        for k in range(0, first_i):          # words before the date (serial no., tran id)
            w = first.words[k]
            used.add(id(w))
            if not re.fullmatch(r"\d{1,5}", w.text):
                row.tranid.append(w.text)
        if isinstance(d, tuple):            # '1 Jul' + '2026' on the next line
            for w in cont_words:
                if abs(w.x0 - first.words[first_i].x0) < 3 * w.h and re.fullmatch(r"20\d\d", w.text):
                    dd = complete_date(d, w.text)
                    if dd:
                        d = dd
                        used.add(id(w))
                        break
        row.date = d if isinstance(d, date) else None
        if isinstance(d, tuple):
            row.part_date = d               # day and month only; the year comes from the statement period
        # value date printed right after the date, possibly as '1 Jul' with the year below
        nxt = first.words[last_i + 1:last_i + 3]
        for span in (2, 1):
            if len(nxt) < span:
                continue
            dv, rest2 = parse_date(" ".join(w.text for w in nxt[:span]))
            if dv is None or rest2:
                continue
            if labels and role_of(nxt[0], labels) not in DATE_ROLES:
                break
            if isinstance(dv, tuple):
                for w in cont_words:
                    if id(w) not in used and abs(w.x0 - nxt[0].x0) < 3 * w.h and re.fullmatch(r"20\d\d", w.text):
                        dd = complete_date(dv, w.text)
                        if dd:
                            dv = dd
                            used.add(id(w))
                            break
            if isinstance(dv, date):
                row.vdate = dv
                for w in nxt[:span]:
                    used.add(id(w))
            break
    # figures from every line, joining digits that wrapped onto the next line
    monies = []
    bal_x1_page = getattr(row.page, "bal_x1", None)
    plain_ok = _plain_ok(labels)
    for ln in row.lines:
        for i, m in money_words(ln, is_ocr, plain_ok):
            w = ln.words[i]
            if id(w) in used:
                continue
            if _money_role(w, labels, bal_x1_page, row.page.width, getattr(row.page, "money_cols", None))[0] == "text":
                continue                     # stays part of the narration
            used.add(id(w))
            for k in range(1, getattr(m, "lead", 0) + 1):
                used.add(id(ln.words[i - k]))
            if m.suffix:
                for k in (i + 1, i - 1):
                    if 0 <= k < len(ln.words) and ln.words[k].text.lower().strip(".") in ("dr", "cr"):
                        used.add(id(ln.words[k]))
                        break
            monies.append((m, w))
        for w in ln.words:
            if id(w) in used or not money_fragment(w.text):
                continue
            for w2 in cont_words:
                if id(w2) in used or w2.top <= w.top:
                    continue
                if re.fullmatch(r"\d{1,2}(Dr|Cr|DR|CR)?", w2.text) and abs(w2.x1 - w.x1) < 4 * w.h:
                    m = parse_money(w.text + w2.text, is_ocr)
                    if m:
                        used.add(id(w))
                        used.add(id(w2))
                        monies.append((m, w))
                        break
    # a second date in a date / value-date column = value date
    for ln in row.lines:
        for w in ln.words:
            if id(w) in used:
                continue
            dv, rest = parse_date(w.text)
            if dv is None:
                continue
            role = role_of(w, labels)
            if labels and role not in ("vdate", "date"):
                continue
            if labels is None and w.x0 > row.page.width * 0.6:
                continue
            if isinstance(dv, tuple):
                for w2 in cont_words:
                    if id(w2) not in used and w2.top > w.top and abs(w2.x0 - w.x0) < 3 * w.h \
                            and re.fullmatch(r"\d{4}", w2.text):
                        dv2 = complete_date(dv, w2.text)
                        if dv2:
                            used.add(id(w2))
                            dv = dv2
                        break
            if isinstance(dv, date) and row.vdate is None and not rest:
                row.vdate = dv
                used.add(id(w))
    if monies:
        width = row.page.width
        bal_x1 = getattr(row.page, "bal_x1", None)
        if bal_x1 is None:
            bal_x1 = max(w.x1 for _m, w in monies)
        bals, amts = [], []
        for m, w in monies:
            role, side = _money_role(w, labels, bal_x1, width, getattr(row.page, "money_cols", None))
            if role == "text":
                continue
            if side and not m.col:
                m.col = side
            elif m.suffix and not m.col and role == "amt":
                m.col = "dr" if m.suffix == "DR" else "cr"      # 'Amount | Dr/Cr' layouts
            (bals if role == "bal" else amts).append((m, w))
        if len(bals) > 1:                     # two figures under 'Balance': the left one is an amount
            bals.sort(key=lambda mw: mw[1].x1)
            amts += bals[:-1]
            bals = bals[-1:]
        if not bals and not (labels and any(l["role"] == "bal" for l in labels)) and len(amts) > 1:
            amts.sort(key=lambda mw: mw[1].x1)   # no heading at all: right-most figure is the balance,
            if amts[-1][1].x1 >= bal_x1 - 0.035 * width:     # but only if it stands in the balance column
                bals = [amts.pop()]
        if bals:
            row.balance, row.bal_x = bals[0][0], bals[0][1].x1
            bw = bals[0][1]
            if is_ocr and bw.x1 >= row.page.width * 0.992 and row.balance.partial is None:
                # the figure touches the edge of the scan: its last digit may be a half-cut glyph
                b = row.balance
                dec = ("%.2f" % b.value).split(".")[1]
                row.balance = Money(float(int(b.value)), b.suffix, b.minus, True, b.text, partial=dec[:1])
        elif is_ocr:
            # balance cut off by the edge of the scan: keep the visible digits as a check
            for ln in row.lines[:2]:
                for j, w in enumerate(ln.words):
                    if id(w) in used or w.x1 < bal_x1 - 0.05 * width:
                        continue
                    nxt = ln.words[j + 1] if j + 1 < len(ln.words) else None
                    nxt_t = nxt.text if nxt is not None and id(nxt) not in used else ""
                    pm = None
                    if nxt_t[:1] in ",." and re.fullmatch(r"\d{1,3}", w.text):   # '901' + ',696.2'
                        nn = ln.words[j + 2].text if j + 2 < len(ln.words) else ""
                        pm = parse_partial_balance(w.text + nxt_t, nn)
                        if pm is not None:
                            used.add(id(nxt))
                    if pm is None:
                        pm = parse_partial_balance(w.text, nxt_t)
                        if pm is not None and nxt is not None and pm.partial and nxt_t[:1].isdigit():
                            used.add(id(nxt))
                    if pm is not None:
                        row.balance, row.bal_x = pm, w.x0
                        used.add(id(w))
                        break
                if row.balance is not None:
                    break
        # a separate 'Dr/Cr' or 'Type' column: the word on this row gives the side of a single amount
        if labels and any(l["role"] == "drcr" for l in labels):
            marks = [w for ln in row.lines for w in ln.words if id(w) not in used and role_of(w, labels) == "drcr"
                     and w.text.strip(".").lower() in ("dr", "cr", "d", "c", "debit", "credit")]
            if marks and len(amts) == 1 and not amts[0][0].col:
                amts[0][0].col = "dr" if marks[0].text.lower().startswith("d") else "cr"
                used.add(id(marks[0]))
            elif marks and bals and not bals[0][0].suffix and not bals[0][0].minus and not amts:
                pass
        for m, w in amts:                      # single 'Amount' column printed with a minus for debits
            if not m.col and m.minus and labels and role_of(w, labels) == "amt":
                m.col = "dr"
        if is_ocr and not any(m.value > 0 for m, _w in amts):
            # '6,835 00' : the scan lost the decimal point of the amount
            lim = (row.bal_x if row.bal_x is not None else bal_x1) - 0.03 * width
            for ln in row.lines[:2]:
                ws = ln.words
                for j in range(len(ws) - 1):
                    w, w2 = ws[j], ws[j + 1]
                    if id(w) in used or id(w2) in used or w2.x1 > lim:
                        continue
                    if re.fullmatch(r"\d{1,3}([.,]\d{3})*|\d{1,3}(,\d{2})+,\d{3}", w.text) and \
                            re.fullmatch(r"\d{2}", w2.text) and w2.x0 - w.x1 < 1.5 * max(w.h, 1):
                        m = parse_money(re.sub(r"[.,]", ",", w.text) + "." + w2.text)
                        if m is not None:
                            m.fixed = True
                            amts.append((m, w2))
                            used.add(id(w))
                            used.add(id(w2))
                            break
        amts.sort(key=lambda mw: mw[1].x1)
        row.amounts = [(m, w.x1) for m, w in amts]
        for m, w in monies:
            if m.fixed:
                row.fixed = True
            if is_ocr and w.conf < floor:
                row.ocr_low.append(w.text)
    # remaining words -> narration / ref
    right_limit = row.bal_x if row.bal_x is not None else 1e9
    narr_lines = []
    for ln in row.lines:
        cur = []
        for w in ln.words:
            if id(w) in used:
                continue
            if w.text in ("₹", "-", "NA", "|", "--", "INR", "Rs.", "Rs") or w.x0 > right_limit:
                continue
            role = role_of(w, labels)
            if role == "ref":
                row.ref.append(w.text)
            elif role == "tranid":
                row.tranid.append(w.text)
            elif role == "ignore" and labels is not None:
                continue
            elif role in ("debit", "credit", "bal") and parse_money(w.text, is_ocr):
                continue
            else:
                cur.append(w)
        if cur:
            narr_lines.append(cur)
    row.narr = _join_wrapped(narr_lines, getattr(profile, "glue_full", True), _narr_edge(labels))
    if is_ocr:
        row.narr = [t for t in (_clean_ocr_word(x) for x in row.narr) if t]
        # a cut-off / garbled date at the start of the narration ('908/26', '12.0826')
        while row.narr and re.fullmatch(r"\d{0,3}[./]?\d{2}[./]?\d{2,4}", row.narr[0]) and row.date is None:
            row.narr.pop(0)
    profile.fix_row(row)


_JUNK = re.compile(r"^[^A-Za-z0-9]+$")


def _clean_ocr_word(t):
    """Stray marks from scans ('—', '=~', '°°') are dropped from narration."""
    t = t.strip("“”‘’°~=*`|¦_")
    if not t or _JUNK.match(t):
        return ""
    return t


def _narr_edge(labels):
    """Right edge of the narration column: where the next column's heading starts."""
    if not labels:
        return None
    narr = [l for l in labels if l["role"] == "narr"]
    if not narr:
        return None
    n = narr[0]
    right = [l["x0"] for l in labels if l["x0"] > n["x1"]]
    return min(right) if right else None


def _same_word(left, right):
    """Could 'left' + 'right' be one word split by a line wrap?"""
    if any(c.islower() for c in right) and right[:1].isupper() and len(right) > 1 and right[1:2].islower():
        return False                        # 'Madhav' : a new capitalised word
    a, b = left[-1], right[0]
    if a.islower() and b.islower():
        return True
    if a.islower() != b.islower() and (a.isalpha() and b.isalpha()):
        return False
    if a.islower() or b.islower():
        return False                        # 'to' + '01-03-2026'
    return not any(c.islower() for c in left[-6:]) and not any(c.islower() for c in right[:6])


def _join_wrapped(narr_lines, glue_full=True, edge=None):
    """Join narration lines. A line that was cut in the middle of a word (it runs right up to the
    narration column's edge) is joined without a space; otherwise words keep their space."""
    if not narr_lines:
        return []
    x0s = [l[0].x0 for l in narr_lines]
    hs = sorted(w.bottom - w.top for l in narr_lines for w in l)
    ch = (hs[len(hs) // 2] if hs else 8.0) * 0.6          # about one character wide
    left_aligned = glue_full and edge is not None and (max(x0s) - min(x0s)) < 4 * ch
    out = []
    for i, l in enumerate(narr_lines):
        words = [w.text for w in l]
        if out and i > 0 and words:
            prev = narr_lines[i - 1]
            # cut mid-word only if the line ends right at the column edge and the two pieces look like
            # one word (same letter case: 'KR'+'ISHI', 'AXNPN0604'+'2298632'; not 'Loan'+'XX28332')
            full = left_aligned and prev[-1].x1 > edge - 2.0 * ch
            a, b = out[-1][-1:], words[0][:1]
            glue = (full and a.isalnum() and b.isalnum() and _same_word(out[-1], words[0])) or \
                a in "/-@:_" or b in "/-@:_"
            if glue:
                out[-1] = out[-1] + words[0]
                words = words[1:]
        out.extend(words)
    return out
