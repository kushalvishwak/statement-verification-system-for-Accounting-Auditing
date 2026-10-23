"""The checking engine: every row is proved against the bank's own running balance.

* Statements printed newest-first are put in date order before checking.
* Debit / credit is decided from how the balance moved; the column the bank printed the amount in
  is used as a second check (and to place the amount when the balance does not tie).
* Rows corrected by staff keep the Debit / Credit side the staff typed.
"""
import os
from datetime import date

from . import banks
from .extract import read_pages
from .layout import group_lines
from .rows import build_rows, find_header
from .tokens import Money, money_in_text, partial_matches

RED, AMBER = "red", "amber"
EPS = 0.005
STAFF_PREFIXES = ("Edited by staff", "Added by staff")


def r2(x):
    return round(x + 0.0, 2)


class Txn(object):
    def __init__(self, raw):
        self.raw = raw
        self.date = raw.date
        self.vdate = raw.vdate
        self.narration = raw.narr_text
        self.ref = raw.ref_text or " ".join(raw.tranid).strip()
        self.tranid = " ".join(raw.tranid).strip()
        self.party = ""
        self.debit = 0.0
        self.credit = 0.0
        self.balance = None          # signed: + = credit balance, - = debit (overdrawn / CC)
        self.bal_computed = False    # balance not printed on this row; worked out from the amount
        self.issues = []             # (level, message)
        self.group = ""
        self.group_manual = False    # staff chose the group: never changed automatically
        self.remark = ""
        self.confirmed = False       # staff confirmed the row against the PDF
        self.source = "%s p%d" % ("scan" if raw.page.source == "ocr" else "pdf", raw.page.number)
        self.file = ""

    @property
    def page(self):
        return self.raw.page.number

    @property
    def amount(self):
        return self.debit or self.credit

    @property
    def level(self):
        lv = [l for l, _ in self.issues]
        if RED in lv:
            return RED
        if AMBER in lv:
            return AMBER
        return "ok"

    @property
    def shown_level(self):
        """What the screen shows: a red row confirmed by staff counts as checked."""
        if self.confirmed:
            return "ok"
        return self.level

    def add(self, level, msg):
        if (level, msg) not in self.issues:
            self.issues.append((level, msg))


class Statement(object):
    def __init__(self):
        self.file = ""
        self.bank = banks.GENERAL
        self.facts = {}
        self.opening = None
        self.opening_derived = False
        self.closing = None
        self.txns = []
        self.issues = []            # statement-level (level, message)
        self.info = []              # plain information (no colour), e.g. 'statement was newest-first'
        self.removed = []           # repeated rows left out (Txn)
        self.pre_removed = []       # repeated rows found while reading (kept across re-checks)
        self.deleted = []           # (Txn, reason) deleted by staff
        self.pages = []
        self.page_count = 0
        self.password = ""
        self.flipped = False
        self.reversed = False
        self.files = []
        self.specials = []
        self.confirmed_notes = {}   # statement note -> reason given by staff

    def add(self, level, msg):
        if (level, msg) not in self.issues:
            self.issues.append((level, msg))

    # ---------------------------------------------------------------- results
    @property
    def total_dr(self):
        return r2(sum(t.debit for t in self.txns))

    @property
    def total_cr(self):
        return r2(sum(t.credit for t in self.txns))

    def counts(self):
        """Row counts only (statement notes are shown separately)."""
        c = {"ok": 0, AMBER: 0, RED: 0}
        for t in self.txns:
            c[t.shown_level] += 1
        return c

    def open_notes(self):
        return [(l, m) for l, m in self.issues if l == RED and m not in self.confirmed_notes]

    def has_red(self):
        return any(t.shown_level == RED for t in self.txns) or bool(self.open_notes())


# ====================================================================== build
def read_statement(path, passwords=(), progress=None, bank_key=None):
    pages, pw, n = read_pages(path, passwords, progress)
    st = build_statement(path, pages, n, pw, bank_key)
    if any(p.source == "ocr" for p in pages) and any(t.level != "ok" for t in st.txns):
        reread_figures(st)
    for p in pages:
        p.full_png = None
    return st


def _money_cols(st, page):
    """x-range of the Debit/Credit/Balance columns on a page."""
    xs = [x for t in st.txns if t.raw.page is page for _, x in t.raw.amounts] + \
         [t.raw.bal_x for t in st.txns if t.raw.page is page and t.raw.bal_x]
    lefts = []
    from .tokens import parse_money
    for t in st.txns:
        if t.raw.page is not page:
            continue
        for ln in t.raw.lines:
            for w in ln.words:
                if parse_money(w.text, True):
                    lefts.append(w.x0)
    if not xs or not lefts:
        return None
    lefts.sort()
    lo = lefts[max(0, len(lefts) // 20)]
    return lo - page.width * 0.04, max(xs) + page.width * 0.03


def reread_figures(st):
    """Second look at scanned rows that do not tie: only the figure columns of that row are read again
    with a digits-only reader. The roles (debit / credit / balance) found the first time are kept."""
    from .extract import reread_strip
    from .tokens import parse_money
    cols = {}
    images = {}
    changed = 0
    backup = []
    for t in st.txns:
        pg = t.raw.page
        if pg.source != "ocr" or t.level == "ok" or t.raw.manual or not getattr(pg, "full_png", None):
            continue
        if pg.number not in images:
            images[pg.number] = pg.get_full_image()
        img = images[pg.number]
        if img is None:
            continue
        if pg.number not in cols:
            cols[pg.number] = _money_cols(st, pg)
        c = cols[pg.number]
        if not c or not t.raw.lines:
            continue
        ln = t.raw.lines[0]
        ws = [w for w in ln.words if w.x0 >= c[0] - 5] or ln.words
        yc = sum(w.yc for w in ws) / float(len(ws))
        hs = sorted(w.h for w in ln.words)
        h = hs[len(hs) // 2]
        toks = reread_strip(img, (c[0], yc - 0.9 * h, c[1], yc + 0.9 * h))
        monies = []
        for i, (txt, x0, x1, conf) in enumerate(toks):
            m = parse_money(txt, True)
            if m is None:
                continue
            if not m.suffix and i + 1 < len(toks) and toks[i + 1][0].upper() in ("DR", "CR"):
                m.suffix = toks[i + 1][0].upper()
            monies.append((m, x1, conf))
        if len(monies) < 2:
            continue
        monies.sort(key=lambda z: z[1])
        old_bal = t.raw.balance
        bx_page = getattr(pg, "bal_x1", None)
        cut_old = (old_bal is not None and old_bal.partial is not None) or getattr(t.raw, "cut_partial", None) \
            or getattr(t.raw, "cut_balance", None) or monies[-1][1] >= pg.width * 0.992
        if cut_old and bx_page is not None and monies[-1][1] >= bx_page - pg.width * 0.04:
            # balance cut at the scan edge: a second reading cannot see the missing digits either
            bal, bx = (old_bal if old_bal is not None else getattr(t.raw, "cut_partial", None)), t.raw.bal_x
            amt_part = monies[:-1]
        elif bx_page is not None and monies[-1][1] < bx_page - pg.width * 0.04:
            # the right-most figure is not in the balance column (balance cut off / unreadable): keep the old one
            bal, bx = old_bal, t.raw.bal_x
            amt_part = monies
        else:
            bal, bx, _ = monies[-1]
            amt_part = monies[:-1]
            if old_bal is not None and not bal.suffix and old_bal.suffix:
                bal.suffix = old_bal.suffix
        new_amts = []
        for m, x, _cf in amt_part:
            # keep the debit / credit column found in the first reading (nearest old figure)
            near = min(t.raw.amounts, key=lambda ax: abs(ax[1] - x)) if t.raw.amounts else None
            if near is not None and abs(near[1] - x) < pg.width * 0.06:
                m.col = near[0].col
            new_amts.append((m, x))
        backup.append((t, t.level, t.raw.balance, t.raw.bal_x, t.raw.amounts, t.raw.ocr_low, t.raw.fixed,
                       getattr(t.raw, "cut_partial", None)))
        t.raw.balance, t.raw.bal_x = bal, bx
        t.raw.amounts = new_amts
        t.raw.ocr_low = [m.text for m, x, cf in monies if cf < 70]
        t.raw.fixed = False
        changed += 1
    if changed:
        verify(st)
        # keep the second reading only where it did not make the row worse
        rank = {"ok": 0, AMBER: 1, RED: 2}
        worse = [b for b in backup if rank.get(b[0].level, 2) > rank.get(b[1], 2)]
        for t, _lv, bal, bx, amts, low, fx, cut in worse:
            t.raw.balance, t.raw.bal_x, t.raw.amounts, t.raw.ocr_low, t.raw.fixed = bal, bx, amts, low, fx
            t.raw.cut_partial = cut
        if worse:
            verify(st)
    return changed


def build_statement(path, pages, n, pw="", bank_key=None):
    st = Statement()
    st.file, st.pages, st.page_count, st.password = path, pages, n, pw
    st.files = [path]
    head = _head_text(pages)
    st.bank = banks.by_key(bank_key) if bank_key else banks.detect(head)
    raw_rows, specials, labels = build_rows(pages, st.bank)
    if any(getattr(p, "photo", False) for p in pages):
        raw_rows, specials = _photo_pass(pages, raw_rows, specials, st.bank)
    pages_text = ["\n".join(l.text for l in group_lines(p.words)) for p in pages]
    st.facts = st.bank.facts(pages_text, specials)
    _generic_totals(st.facts, specials)
    st.specials = specials
    _year_from_period(raw_rows, st)
    txns = [Txn(r) for r in raw_rows]
    for t in txns:
        t.file = path
    # pages photographed twice / overlapping photos: drop the repeated run at the top of a page
    kept, dropped = [], []
    by_page = []
    for t in txns:
        if by_page and by_page[-1][0] == t.page:
            by_page[-1][1].append(t)
        else:
            by_page.append((t.page, [t]))
    for _, rows in by_page:
        k = overlap_len(kept, rows)
        dropped += rows[:k]
        kept += rows[k:]
    st.txns = kept
    st.pre_removed = dropped
    put_in_date_order(st)
    verify(st)
    return st


def _generic_totals(f, specials):
    """A 'TOTAL' line under the table (Debit and Credit columns) and a 'Closing Balance' line, for banks
    without their own rules. Used as a check only; page totals are left out."""
    totals = []
    for kind, _pg, ln, _n in specials:
        low = ln.text.lower()
        if kind == "close" or (kind == "total" and "closing balance" in low):
            ms = money_in_text(ln.text)
            if ms and "closing" not in f and "closing_abs" not in f:
                f["closing"] = ms[-1]
            continue
        if kind != "total" or "page" in low or "count" in low or "opening" in low or "forward" in low \
                or "b/f" in low or "c/f" in low:
            continue
        roles = getattr(ln, "roles", [])
        dr = [m for m, r, sd in roles if r == "amt" and sd == "dr"]
        cr = [m for m, r, sd in roles if r == "amt" and sd == "cr"]
        if len(dr) == 1 and len(cr) == 1:
            totals.append((dr[0].value, cr[0].value))
    if len(totals) == 1 and "total_dr" not in f and "total_cr" not in f:
        f["gen_totals"] = totals[0]


def _year_from_period(rows, st):
    """Dates printed without a year ('02 Apr', '02/04'): the year is taken from the statement period."""
    period = st.facts.get("period")
    todo = [r for r in rows if r.date is None and r.part_date and getattr(r, "parent", None) is None]
    if not todo:
        return
    if not period:
        st.info.append("The bank printed dates without the year and no statement period was found, "
                       "so those dates could not be completed.")
        return
    a, b = period
    for r in todo:
        _p, dd, mm = r.part_date
        best = None
        for y in range(a.year - 1, b.year + 2):
            try:
                cand = date(y, mm, dd)
            except ValueError:
                continue
            gap = 0 if a <= cand <= b else min(abs((cand - a).days), abs((cand - b).days))
            if best is None or gap < best[0]:
                best = (gap, cand)
        if best:
            r.date = best[1]
    for r in rows:                              # rows that carry the date of the row above
        p = getattr(r, "parent", None)
        if p is not None and r.carried_date is None and r.date is None:
            while p is not None and p.date is None:
                p = getattr(p, "parent", None)
            if p is not None:
                r.date = r.carried_date = p.date
    st.info.append("The bank printed dates without the year. The year was taken from the statement period "
                   "(%s to %s)." % (a.strftime("%d-%m-%Y"), b.strftime("%d-%m-%Y")))


def _first_page_no(st):
    """Printed page number of the file's first page (1 when unknown). Scanned page numbers are trusted
    only when they all agree with the page order."""
    labels = st.facts.get("page_labels") or []
    if not labels:
        return 1
    offs = set(no - phys for phys, no in labels)
    ocr = any(p.source == "ocr" for p in st.pages)
    if len(offs) != 1 or (ocr and len(labels) < 2):
        return 1
    return 1 + offs.pop()


def _bal_missing(raw):
    cut = getattr(raw, "cut_balance", None)
    if cut:
        return ("Balance cut off at the edge of the scan (visible: %s) and it could not be proved from the amounts. "
                "Type the balance from the bank's copy." % cut)
    return "Balance not read"


def _resolve_partials(st, sides):
    """Balances cut off by the edge of a scan ('583,434.6' with the last paise digit missing).
    Each cut balance still shows its rupees (and usually the first paise digit), i.e. a narrow range.
    Walking down the rows, the previous range moved by the row's amount must overlap this row's range;
    the overlap is kept, and walking back up narrows the earlier rows too. Where nothing overlaps, the
    row's amount or balance is wrong and the walk restarts there (that row then shows RED).
    A balance is filled in only from this proof."""
    txns = st.txns
    for t in txns:                               # retry cut-off balances left unproved last time
        if t.raw.balance is None and getattr(t.raw, "cut_partial", None) is not None:
            t.raw.balance = t.raw.cut_partial
    if not any(t.raw.balance is not None and t.raw.balance.partial is not None for t in txns):
        return
    if any(t.raw.balance is not None and t.raw.balance.partial is None and t.raw.balance.signed() < 0
           for t in txns):
        for t in txns:                           # overdrawn balances mixed in: not handled here
            b = t.raw.balance
            if b is not None and b.partial is not None:
                t.raw.cut_balance, t.raw.cut_partial, t.raw.balance = b.text, b, None
        return
    n = len(txns)
    rng, amts, hint = [], [], []
    for t in txns:
        b = t.raw.balance
        if b is None:
            rng.append(None)
        elif b.partial is None:
            v = abs(b.signed())
            rng.append((v, v))
        else:
            lo = b.value + (int(b.partial[0]) / 10.0 if b.partial else 0.0)
            rng.append((r2(lo), r2(lo + (0.09 if b.partial else 0.99))))
        nz = _nz(t.raw.amounts)
        amts.append([m.value for m, _x in nz])
        h = None
        if len(nz) == 1:
            h = t.raw.manual_side or _side_of(t, nz[0][0], nz[0][1], sides)[0]
        hint.append(h)

    def inter(a, b):
        if a is None:
            return b
        if b is None:
            return a
        lo, hi = max(a[0], b[0]), min(a[1], b[1])
        return (lo, hi) if lo <= hi + EPS else False

    op = st.facts.get("opening")
    cur = None
    if isinstance(op, Money) and getattr(st, "opening_typed", False):
        cur = (abs(op.signed()), abs(op.signed()))
    fw = [None] * n
    link = [None] * n                # signed amount from row i-1 to row i when the walk continues
    slip = [False] * n
    t_is_cut = [t.raw.balance is not None and t.raw.balance.partial is not None for t in txns]
    for i in range(n):
        own = rng[i]
        nxt = None
        if not amts[i] and own is None:
            fw[i], link[i] = cur, (0.0 if cur is not None else None)     # nothing on this row moves the balance
            continue
        if cur is not None and amts[i]:
            fits = []
            for a in amts[i]:
                for sg in (-1, 1):
                    moved = (r2(cur[0] + sg * a), r2(cur[1] + sg * a))
                    x = inter(moved, own)
                    if x:
                        fits.append((x, sg * a, ("cr" if sg > 0 else "dr")))
            if own is None:          # no balance on this row: follow the column side
                fits = [f for f in fits if f[2] == hint[i]] if hint[i] else []
            if len(fits) > 1:
                fits = [f for f in fits if f[2] == hint[i]] or fits[:1]
            if fits:
                nxt, link[i] = fits[0][0], fits[0][1]
            elif own is not None and t_is_cut[i]:
                # visible digits one scan slip away from what the amount gives (6 read as 0, 4 as 1 ...)
                for a in amts[i]:
                    for sg in (-1, 1):
                        moved = (r2(cur[0] + sg * a), r2(cur[1] + sg * a))
                        mi, oi = str(int(moved[0])), str(int(own[0]))
                        dropped = len(mi) == len(oi) + 1 and len(oi) >= 4 and mi[1:] == oi   # first digit lost
                        if nxt is None and (_similar(float(int(moved[0])), float(int(own[0]))) or dropped) and \
                                int(moved[0]) != int(own[0]) and (hint[i] is None or hint[i] == ("cr" if sg > 0 else "dr")):
                            nxt, link[i] = moved, sg * a
                            slip[i] = True
        if nxt is None:
            nxt = own                # restart from this row's own visible digits
        fw[i] = nxt
        cur = nxt
    # walk back up: a later row narrows the earlier ones
    for i in range(n - 2, -1, -1):
        if link[i + 1] is None or fw[i + 1] is None or fw[i] is None:
            continue
        back = (r2(fw[i + 1][0] - link[i + 1]), r2(fw[i + 1][1] - link[i + 1]))
        x = inter(fw[i], back)
        if x:
            fw[i] = x
    fixed = unsure = 0
    for i, t in enumerate(txns):
        b = t.raw.balance
        if b is None or b.partial is None:
            continue
        r = fw[i]
        if r and slip[i]:
            t.raw.balance = Money(r2(r[0]), "", False, True, b.text)
            t.raw.cut_balance = b.text
            t.raw.repair_note = ("Scan: balance read as %s; the amounts prove it is %s. Compare with the PDF."
                                 % (b.text, fmt_bal(r2(r[0]))))
            if r[1] - r[0] > EPS:
                unsure += 1
            fixed += 1
        elif r and partial_matches(r[0], b):
            if r[1] - r[0] > EPS:
                unsure += 1
            t.raw.balance = Money(r2(r[0]), "", False, True, b.text)
            t.raw.cut_balance = b.text
            fixed += 1
        else:
            t.raw.cut_balance, t.raw.cut_partial, t.raw.balance = b.text, b, None
    if unsure:
        st.paise_unsure = True


def _ties_count(txns):
    """How many rows tie to the row above (using the printed figures only)."""
    n = 0
    prev = None
    for t in txns:
        b = t.raw.balance.signed() if t.raw.balance is not None else None
        if prev is not None and b is not None:
            d = abs(r2(b - prev))
            if any(abs(d - m.value) < EPS and m.value > 0 for m, _x in t.raw.amounts):
                n += 1
        if b is not None:
            prev = b
    return n


def put_in_date_order(st):
    """Many net-banking statements list the newest entry first. Put them oldest-first."""
    txns = st.txns
    if len(txns) < 2:
        return
    dates = [t.raw.date for t in txns if t.raw.date]
    desc = len(dates) >= 2 and dates[0] > dates[-1]
    asc = len(dates) >= 2 and dates[0] < dates[-1]
    fwd = _ties_count(txns)
    rev = _ties_count(list(reversed(txns)))
    if (desc and rev >= fwd) or (not asc and rev > fwd):
        st.txns = list(reversed(txns))
        total = len(txns)
        for i, t in enumerate(st.txns):
            t.raw.seq = i
        # page totals and brought-forward lines refer to the printed order; they cannot be used reversed
        st.specials = [s for s in st.specials if s[0] in ("open", "end", "pageend")]
        st.reversed = True
        st.info.append("The bank printed this statement newest-first. Rows were put in date order (oldest first).")


def _key(t):
    r = t.raw
    return (r.date, tuple(sorted(m.value for m, _ in r.amounts)), r.balance.value if r.balance else None,
            r.balance.suffix if r.balance else None)


def overlap_len(before, after):
    """How many rows at the start of 'after' repeat the rows at the end of 'before'."""
    if not before or not after:
        return 0
    first = _key(after[0])
    for p in range(len(before) - 1, max(-1, len(before) - 400), -1):
        if _key(before[p]) != first:
            continue
        tail = before[p:]
        if len(tail) <= len(after) and all(_key(x) == _key(y) for x, y in zip(tail, after)):
            return len(tail)
    return 0


def _photo_pass(pages, raw_rows, specials, bank):
    from .photo import photo_rows
    new_rows, new_sp = [], []
    labels = None
    for page in pages:
        pr = [r for r in raw_rows if r.page is page]
        before = sum(1 for r in raw_rows if r.page.number < page.number)
        ps = [(k, pg, ln, n - before) for k, pg, ln, n in specials if pg == page.number]
        use_rows, use_sp = pr, ps
        if getattr(page, "photo", False):
            try:
                res = photo_rows(page, bank, labels)
            except Exception:
                res = None
            if res:
                labels = res[2]
            if res and len(res[0]) >= max(1, int(0.6 * len(pr))):
                use_rows = res[0]
                use_sp = res[1] + [(k, pg, ln, len(res[0])) for k, pg, ln, n in ps if k in ("end", "pageend")]
        off = len(new_rows)
        new_sp += [(k, pg, ln, n + off) for k, pg, ln, n in use_sp]
        new_rows += use_rows
    for i, r in enumerate(new_rows):
        r.seq = i
    _fix_photo_dates(new_rows)
    return new_rows, new_sp


def _fix_photo_dates(rows):
    """Photo dates: correct an impossible year using the other rows; a missing date is taken from the
    rows around it only when both neighbours have the same date. Such rows are marked for review."""
    ys = sorted(r.date.year for r in rows if r.date)
    if not ys:
        return
    year = ys[len(ys) // 2]
    for r in rows:
        if r.date and abs(r.date.year - year) > 1:
            try:
                r.date = r.date.replace(year=year)
                r.date_note = "year corrected"
            except ValueError:
                r.date = None
    for i, r in enumerate(rows):
        if r.date:
            continue
        a = next((rows[j].date for j in range(i - 1, -1, -1) if rows[j].date), None)
        b = next((rows[j].date for j in range(i + 1, len(rows)) if rows[j].date), None)
        bad = [e for e in r.extra if isinstance(e, tuple) and e and e[0] == "BAD"]
        if a and b and a == b:
            r.date = a
            r.date_note = "date taken from the rows around it"
        elif a and b and bad:
            dd = bad[0][1]
            for cand in ((date(a.year, a.month, dd) if dd <= 28 else None),
                         (date(b.year, b.month, dd) if dd <= 28 else None)):
                if cand and a <= cand <= b:
                    r.date = cand
                    r.date_note = "date partly unreadable; fitted between the rows around it"
                    break


def _head_text(pages):
    if not pages:
        return ""
    lines = group_lines(pages[0].words)
    hb, _ = find_header(lines)
    upto = hb[0] if hb else min(len(lines), 25)
    return "\n".join(l.text for l in lines[:upto])


# ===================================================================== verify
def _signed(m, flip):
    if m is None:
        return None
    if m.suffix or m.minus:
        return m.signed()
    return -m.value if flip else m.value


def _nz(amounts):
    """Figures on the row that are not zero ('0.00' printed in the empty column is ignored)."""
    nz = [(m, x) for m, x in amounts if m.value > 0]
    return nz


def _is_manual(t):
    return bool(t.raw.manual_side) or bool(t.raw.manual)


def _amount_side_clusters(txns):
    """Where Debit and Credit amounts sit on each page (left = debit). Used only for amounts whose
    column is not known from the table heading. Staff-typed rows are left out."""
    by_page = {}
    for t in txns:
        if _is_manual(t):
            continue
        for m, x in _nz(t.raw.amounts):
            if m.col:
                continue
            by_page.setdefault(t.page, []).append(x)
    sides = {}
    width = txns[0].raw.page.width if txns else 1.0
    for pg, xs in list(by_page.items()) + [("all", [x for v in by_page.values() for x in v])]:
        xs = sorted(xs)
        gap_best, split = 0, None
        for a, b in zip(xs, xs[1:]):
            if b - a > gap_best:
                gap_best, split = b - a, (a + b) / 2
        if split is not None and gap_best > width * 0.03:
            sides[pg] = split
    return sides


def _side_of(t, m, x, sides):
    """Debit / credit column of a printed amount: from the heading / Dr-Cr mark, else from position."""
    if m.col in ("dr", "cr"):
        return m.col, True
    if _is_manual(t):
        return None, False
    split = sides.get(t.page, sides.get("all"))
    if split is None:
        return None, False
    return ("dr" if x < split else "cr"), False


def verify(st, _again=False):
    txns = st.txns
    for t in txns:
        t.issues = [i for i in t.issues if i[1].startswith(STAFF_PREFIXES)]
    st.issues = []
    st.vdate_used = 0
    st.paise_unsure = False
    st.info = [x for x in st.info if not x.startswith("Scan: ")]
    st.opening_derived = False
    st.removed = list(st.pre_removed)
    if not txns:
        st.add(RED, "No transactions could be read from this file.")
        st.closing = st.opening = None
        return st
    sides = _amount_side_clusters(txns)
    _resolve_partials(st, sides)
    explicit = any(t.raw.balance is not None and (t.raw.balance.suffix or t.raw.balance.minus) for t in txns)

    # balances printed without Dr/Cr: an overdrawn (CC/OD) account shows up as every movement
    # disagreeing with the Debit/Credit columns
    flip = False
    if not explicit:
        agree = disagree = 0
        prev = None
        for t in txns:
            b = t.raw.balance.value if t.raw.balance is not None else None
            if prev is not None and b is not None:
                d = r2(b - prev)
                for m, x in _nz(t.raw.amounts):
                    if abs(abs(d) - m.value) < EPS:
                        cs, _sure = _side_of(t, m, x, sides)
                        if cs:
                            if cs == ("cr" if d > 0 else "dr"):
                                agree += 1
                            else:
                                disagree += 1
                        break
            if b is not None:
                prev = b
        if disagree >= 3 and disagree >= 0.7 * (agree + disagree):
            flip = True
            st.add(AMBER, "Balances carry no Dr/Cr mark. The Debit/Credit columns show this is an overdrawn "
                          "(CC / OD) balance, so balances are read as Dr. Please confirm.")
    st.flipped = flip

    # ---------------- opening balance
    op = st.facts.get("opening")
    if _first_page_no(st) > 2:
        op = None                     # the bank's opening belongs to page 1, which is not in this file
    opening = _signed(op, flip) if isinstance(op, Money) else None
    if opening is not None and st.facts.get("opening_derived"):
        st.opening_derived = True
    if opening is None:
        first = txns[0]
        fb = _signed(first.raw.balance, flip)
        nz = _nz(first.raw.amounts)
        if fb is not None and nz:
            m, x = nz[0]
            side = first.raw.manual_side or _side_of(first, m, x, sides)[0]
            if side is not None:
                opening = r2(fb + m.value) if side == "dr" else r2(fb - m.value)
                st.opening_derived = True
    if st.opening_derived:
        st.add(AMBER, "Opening balance is not printed in the statement. Worked back from the first row: %s. "
                      "Confirm it against the previous statement or Tally." % fmt_bal(opening))
    if opening is None:
        st.add(RED, "Opening balance could not be found. Click 'Change opening balance' and type it.")
    st.opening = opening

    # ---------------- row by row
    period = st.facts.get("period")
    prev = opening
    kept = []
    last_date = None
    for t in txns:
        raw = t.raw
        t.debit = t.credit = 0.0
        t.bal_computed = False
        t.date = raw.date
        t.vdate = raw.vdate
        bp = _signed(raw.balance, flip)
        nz = _nz(raw.amounts)
        manual = raw.manual_side
        if bp is not None and prev is not None and nz and raw.page.source == "ocr" and not manual \
                and not raw.manual and abs(prev) >= 10000:
            exp = [abs(r2(prev + sg * m.value)) for m, _x in nz for sg in (-1, 1)]
            if abs(bp) * 100 < min(exp):
                # only a piece of the balance was read (the rest cut off or smudged): ignore it
                t.add(AMBER, "Scan: balance read as %s, which is only part of the figure; worked out from the "
                             "amount instead. Compare with the PDF." % raw.balance.text)
                bp = None
        # dates
        if getattr(raw, "repair_note", None):
            t.add(AMBER, raw.repair_note)
        if raw.carried_date and raw.vdate and raw.vdate != raw.date and raw.page.source == "ocr":
            raw.date = None                   # date cut off in the scan: not a 'date printed once a day' row
        if raw.date is None and raw.vdate is not None and raw.page.source == "ocr":
            nxt_d = next((x.raw.date for x in txns[txns.index(t) + 1:] if x.raw.date), None)
            t.date = raw.vdate
            if (last_date and raw.vdate < last_date) or (nxt_d and raw.vdate > nxt_d):
                t.add(AMBER, "Scan: date cut off or unreadable; the value date %s was used. Compare with the PDF."
                      % raw.vdate.strftime("%d-%m-%Y"))
            else:
                st.vdate_used = getattr(st, "vdate_used", 0) + 1
        elif raw.date is None:
            t.add(RED, "Date not read")
        else:
            if raw.date_note:
                t.add(AMBER, "Scan: %s. Compare with the PDF." % raw.date_note)
            if last_date and raw.date < last_date:
                t.add(AMBER, "Date is earlier than the row above")
            if period and not (period[0] <= raw.date <= period[1]):
                t.add(AMBER, "Date is outside the statement period (%s to %s)"
                      % (period[0].strftime("%d-%m-%Y"), period[1].strftime("%d-%m-%Y")))
            if raw.vdate and abs((raw.vdate - raw.date).days) > 7:
                t.add(AMBER, "Value date %s is more than 7 days from the date" % raw.vdate.strftime("%d-%m-%Y"))
        if not nz:
            if raw.amounts and not (bp is not None and prev is not None and abs(r2(bp - prev)) > EPS):
                pass                          # only zeros printed: a 0.00 entry, nothing to post
            elif raw.amounts:
                t.add(RED, "Only 0.00 was read as the amount, but the balance changed by %s. "
                           "Type the amount from the PDF." % fmt_amt(abs(r2(bp - prev))))
            else:
                t.add(RED, "Amount not read")
        side = None
        amt = None
        tied = False
        if manual and nz:
            amt, side = nz[0][0].value, manual
            if prev is not None and bp is not None:
                exp = r2(prev - amt) if side == "dr" else r2(prev + amt)
                tied = abs(exp - bp) < EPS
                if not tied:
                    t.add(RED, "Balance does not tie: previous %s %s %s should give %s, but the balance is %s"
                          % (fmt_bal(prev), "-" if side == "dr" else "+", fmt_amt(amt), fmt_bal(exp), fmt_bal(bp)))
        elif nz and prev is not None and bp is not None:
            d = r2(bp - prev)
            for m, x in nz:
                if abs(abs(d) - m.value) < EPS:
                    amt, side, tied = m.value, ("cr" if d > 0 else "dr"), True
                    cs, sure = _side_of(t, m, x, sides)
                    if sure and cs != side:
                        t.add(RED, "Amount is printed in the %s column but the balance moved the other way. "
                                   "Check the row against the PDF." % ("Debit" if cs == "dr" else "Credit"))
                    break
            if not tied:
                if _is_duplicate(t, kept):
                    st.removed.append(t)
                    continue
                m, x = nz[0]
                amt = m.value
                side = _side_of(t, m, x, sides)[0]
                if side is None:
                    t.add(RED, "Balance does not tie and the Debit/Credit side of %s is not known. "
                               "Type it in the Debit or Credit box." % fmt_amt(amt))
                else:
                    exp = r2(prev - amt) if side == "dr" else r2(prev + amt)
                    t.add(RED, "Balance does not tie: previous %s %s %s should give %s, but the balance is %s%s"
                          % (fmt_bal(prev), "-" if side == "dr" else "+", fmt_amt(amt), fmt_bal(exp), fmt_bal(bp),
                             (" (cut off in the scan; visible: %s)" % raw.cut_balance)
                             if getattr(raw, "cut_balance", None) else ""))
        elif nz and bp is None:
            m, x = nz[0]
            amt = m.value
            side = _side_of(t, m, x, sides)[0]
            if side is not None and prev is not None:
                bp = r2(prev - amt) if side == "dr" else r2(prev + amt)
                t.bal_computed = True
                if raw.page.source == "ocr":
                    t.add(AMBER, "Scan: balance not read on this row; worked out from the amount and "
                                 "checked against the next balance that could be read.")
            else:
                t.add(RED, _bal_missing(raw))
        elif nz:
            m, x = nz[0]
            amt = m.value
            side = _side_of(t, m, x, sides)[0]
        if amt is not None:
            if side == "dr":
                t.debit = amt
            elif side == "cr":
                t.credit = amt
            else:
                t.debit = amt                 # unknown side: the row is already red
        if bp is None and not nz and raw.balance is None:
            t.add(RED, _bal_missing(raw))
        t.balance = bp
        if not manual and len(nz) > 1:
            t.add(AMBER, "More than one amount on this row; the one that ties to the balance was used")
        if (raw.ocr_low or raw.fixed) and not tied:
            t.add(AMBER, "Scan: some digits were hard to read%s. Compare with the PDF."
                  % ((" (%s)" % ", ".join(raw.ocr_low[:3])) if raw.ocr_low else ""))
        if t.date:
            last_date = t.date
        if bp is not None:
            prev = bp
        kept.append(t)
    st.txns = kept
    if _repair_scanned(st) and not _again and any(t.bal_computed or getattr(t.raw, "cut_partial", None)
                                                   for t in kept):
        return verify(st, _again=True)        # rows worked out after a repaired figure are worked out again
    removed_now = [t for t in st.removed if t not in st.pre_removed]
    if st.pre_removed:
        st.add(AMBER, "%d row(s) repeated at the top of a page or in two files were counted once. "
                      "Listed on the Info sheet." % len(st.pre_removed))
    if removed_now:
        st.add(AMBER, "%d repeated row(s) left out (same date, amount and balance as an earlier row). "
                      "Listed on the Info sheet." % len(removed_now))
    for d, why in st.deleted:
        st.add(AMBER, "Row deleted by staff: %s %s %s (%s)" % (d.date.strftime("%d-%m-%Y") if d.date else "",
                                                              d.narration[:40], fmt_amt(d.amount), why))
    st.closing = kept[-1].balance if kept else opening
    if st.paise_unsure and not getattr(st, "opening_typed", False):
        st.add(AMBER, "The scan cuts off the last paise digit of the balances, so balances may differ by up to "
                      "Rs 0.09 (all amounts agree with every visible digit). Click 'Change opening balance' and type "
                      "the opening from the previous statement or Tally to make the balances exact.")
    n_cut = sum(1 for t in kept if getattr(t.raw, "cut_balance", None) and t.balance is not None
                and not t.bal_computed)
    if n_cut:
        st.info.append("Scan: the scan cuts off the last digit(s) of the balance on %d row(s). Those balances were "
                       "worked out from the amounts and agree with every visible digit." % n_cut)
    if st.vdate_used:
        st.info.append("Scan: on %d row(s) the date was cut off or unreadable; the value date printed on the same row "
                       "was used (it fits between the dates of the rows around it)." % st.vdate_used)
    _statement_checks(st)
    _clear_proved(st)
    return st


WORKED_OUT = "Scan: balance not read on this row; worked out from the amount"


def _clear_proved(st):
    """A worked-out balance followed (without a break) by a printed balance that ties - or by the bank's
    closing balance - is proved, so its 'check' mark is removed (the balance keeps its * sign)."""
    f = st.facts
    cp, cl = f.get("closing_part"), f.get("closing")
    closing_ok = False
    if st.txns and st.txns[-1].balance is not None and not any(l == RED for l, _m in st.issues):
        last = st.txns[-1].balance
        if cp is not None:
            closing_ok = partial_matches(last, cp) if cp.partial is not None else abs(cp.value - abs(last)) <= EPS
        elif isinstance(cl, Money):
            closing_ok = abs(_signed(cl, st.flipped) - last) <= EPS
    proved = closing_ok
    for t in reversed(st.txns):
        if t.level == RED:
            proved = False
            continue
        if t.bal_computed:
            if proved:
                t.issues = [x for x in t.issues if not x[1].startswith(WORKED_OUT)]
        else:
            proved = t.balance is not None and t.raw.balance is not None


CONFUSABLE = {frozenset(p) for p in ("08", "06", "09", "38", "56", "17", "35", "89", "02")}


def _similar(a, b):
    """Two amounts that differ only by typical scan digit slips (e.g. 0 read as 8)."""
    sa, sb = "%.2f" % a, "%.2f" % b
    if len(sa) != len(sb):
        return False
    diffs = [(x, y) for x, y in zip(sa, sb) if x != y]
    if not diffs:
        return True
    if any(not (x.isdigit() and y.isdigit()) for x, y in diffs):
        return False
    other = sum(1 for x, y in diffs if frozenset((x, y)) not in CONFUSABLE)
    return (other == 0 and len(diffs) <= 4) or (other <= 1 and len(diffs) <= 1)


def _ties(prev, t):
    if prev is None or t.balance is None:
        return None
    d = r2(t.balance - prev)
    for m, _x in _nz(t.raw.amounts):
        if abs(abs(d) - m.value) < EPS:
            return d
    return None


def _repair_scanned(st):
    """SCANNED pages only. When a figure read from a scan is only a scan slip away (e.g. 0 read as 8)
    from what the balances prove, the proved figure is used and the row is marked for review.
    Text PDFs and rows typed by staff are never changed."""
    txns = st.txns
    any_change = False
    for _round in range(6):
        changed = False
        for i, t in enumerate(txns):
            if t.raw.page.source != "ocr" or t.level != RED or t.confirmed or _is_manual(t) or t.bal_computed:
                continue
            prev = txns[i - 1].balance if i > 0 else st.opening
            if prev is None:
                continue
            nz = _nz(t.raw.amounts)
            read = nz[0][0].value if nz else None
            # (a) amount misread: only when this row's balance is itself proved by the next row
            nxt_ok = i + 1 < len(txns) and t.balance is not None and _ties(t.balance, txns[i + 1]) is not None
            # both balances must be printed in full (not worked out, not cut off at the scan edge)
            def printed(x):     # a balance not taken from a scan-cut figure
                return x is not None and x.balance is not None and not getattr(x.raw, "cut_balance", None)
            prev_printed = (i == 0 and not st.opening_derived) or (i > 0 and printed(txns[i - 1]))
            nxt_ok = nxt_ok and printed(t) and prev_printed and printed(txns[i + 1])
            if t.balance is not None and read is not None and nxt_ok:
                d = r2(t.balance - prev)
                if abs(d) > EPS and _similar(abs(d), read):
                    side = "dr" if d < 0 else "cr"
                    t.debit, t.credit = (abs(d), 0.0) if side == "dr" else (0.0, abs(d))
                    m = Money(abs(d), "", False, True, fmt_amt(abs(d)), col=nz[0][0].col)
                    t.raw.amounts = [(m, nz[0][1])]
                    t.issues = [x for x in t.issues if x[0] != RED or "Date" in x[1]]
                    note = ("Scan: amount read as %s; the balances before and after prove it is %s. "
                            "Compare with the PDF." % (fmt_amt(read), fmt_amt(abs(d))))
                    t.add(AMBER, note)
                    t.raw.repair_note = note
                    changed = True
                    continue
            # (b) balance misread or missing: the amount and the next row decide it
            # (only from a balance printed in full above, never from a worked-out one)
            if read is not None and i + 1 < len(txns) and prev_printed:
                nxt = txns[i + 1]
                for sign in (-1, 1):
                    cand = r2(prev + sign * read)
                    nxt_cut = getattr(nxt.raw, "cut_partial", None)
                    ties_next = _ties(cand, nxt) is not None or (
                        nxt.balance is None or nxt.bal_computed) and nxt_cut is not None and \
                        any(partial_matches(r2(cand + sg * a), nxt_cut) for a in [m.value for m, _x in _nz(nxt.raw.amounts)]
                            for sg in (-1, 1))
                    if ties_next and (t.balance is None or _similar(abs(cand), abs(t.balance))):
                        old = t.balance
                        t.balance = cand
                        ob = t.raw.balance or getattr(t.raw, "cut_partial", None)
                        if ob is not None and not ob.suffix and not ob.minus and not st.flipped:
                            t.raw.balance = Money(abs(cand), "", cand < 0, True, fmt_bal(cand))
                        elif ob is not None and not ob.suffix and not ob.minus:
                            t.raw.balance = Money(abs(cand), "", False, True, fmt_bal(cand))   # unmarked CC
                        else:
                            t.raw.balance = money_from(cand)
                        t.raw.cut_partial = None
                        t.debit, t.credit = (read, 0.0) if sign < 0 else (0.0, read)
                        t.issues = [x for x in t.issues if x[0] != RED or "Date" in x[1]]
                        note = ("Scan: balance %s; the rows before and after prove it is %s. Compare with the PDF."
                                % ("not read" if old is None else "read as " + fmt_bal(old), fmt_bal(cand)))
                        t.add(AMBER, note)
                        t.raw.repair_note = note
                        if nxt.balance is not None and not nxt.bal_computed:
                            nd = r2(nxt.balance - cand)
                            nxt.debit, nxt.credit = (abs(nd), 0.0) if nd < 0 else (0.0, abs(nd))
                        nxt.issues = [x for x in nxt.issues if "does not tie" not in x[1]]
                        changed = True
                        break
        if not changed:
            break
        any_change = True
    return any_change


def _is_duplicate(t, kept):
    if _is_manual(t) or t.raw.balance is None:
        return False
    for k in kept[-60:]:
        if k.date == t.raw.date and k.balance is not None and \
                abs(abs(k.balance) - t.raw.balance.value) < EPS and \
                any(abs(k.amount - m.value) < EPS for m, _ in _nz(t.raw.amounts)):
            return True
    return False


def _statement_checks(st):
    f = st.facts
    txns = st.txns
    if st.opening is not None and txns and txns[-1].balance is not None:
        calc = r2(st.opening + st.total_cr - st.total_dr)
        if abs(calc - txns[-1].balance) > EPS:
            st.add(RED, "Opening %s + credits %s - debits %s = %s, but the last balance is %s"
                   % (fmt_bal(st.opening), fmt_amt(st.total_cr), fmt_amt(st.total_dr), fmt_bal(calc),
                      fmt_bal(txns[-1].balance)))
    tdr, tcr = st.total_dr, st.total_cr
    if _first_page_no(st) > 2:        # whole-statement totals cannot match a file that starts mid-way
        f = dict(f)
        for k in ("total_dr", "total_cr", "count_dr", "count_cr", "gen_totals"):
            f.pop(k, None)
    if f.get("totals_include_opening") and st.opening is not None:
        if st.opening < 0:
            tdr = r2(tdr - st.opening)
        else:
            tcr = r2(tcr + st.opening)
    if "total_dr" in f and abs(f["total_dr"] - tdr) > EPS:
        st.add(RED, "Bank's total debit %s does not match the rows read %s" % (fmt_amt(f["total_dr"]), fmt_amt(tdr)))
    if "total_cr" in f and abs(f["total_cr"] - tcr) > EPS:
        st.add(RED, "Bank's total credit %s does not match the rows read %s" % (fmt_amt(f["total_cr"]), fmt_amt(tcr)))
    if f.get("multi_accounts"):
        st.add(RED, "This PDF seems to hold more than one account (account numbers ending %s). Make a separate "
                    "PDF for each account, or check that this is one account." % ", ".join(f["multi_accounts"]))
    if "gen_totals" in f:
        gdr, gcr = f["gen_totals"]
        op = st.opening or 0.0
        plain = abs(gdr - st.total_dr) <= EPS and abs(gcr - st.total_cr) <= EPS
        with_op = abs(gdr - r2(st.total_dr + (-op if op < 0 else 0))) <= EPS and \
            abs(gcr - r2(st.total_cr + (op if op > 0 else 0))) <= EPS
        if not (plain or with_op):
            st.add(RED, "Bank's totals (debit %s, credit %s) do not match the rows read (debit %s, credit %s)"
                   % (fmt_amt(gdr), fmt_amt(gcr), fmt_amt(st.total_dr), fmt_amt(st.total_cr)))
    if txns and all(t.raw.balance is None for t in txns):
        proof = []
        if "gen_totals" in f or "total_dr" in f:
            proof.append("the bank's totals")
        if isinstance(f.get("closing"), Money) or "closing_abs" in f:
            proof.append("the bank's closing balance")
        if proof and not any(l == RED for l, _m in st.issues):
            st.info.append("This statement has no balance column, so rows were checked against %s (matched)."
                           % " and ".join(proof))
        elif not proof:
            st.add(AMBER, "This statement has no balance column and no bank totals, so the rows could not be "
                          "proved. Compare the number of rows and the totals with the PDF.")
    if "count_dr" in f:
        ndr = sum(1 for t in txns if t.debit)
        ncr = sum(1 for t in txns if t.credit)
        if ndr != f["count_dr"] or ncr != f["count_cr"]:
            st.add(RED, "Bank shows %d debit and %d credit entries; %d and %d were read"
                   % (f["count_dr"], f["count_cr"], ndr, ncr))
    cl = f.get("closing")
    if isinstance(cl, Money) and txns and txns[-1].balance is not None:
        c = _signed(cl, st.flipped)
        if abs(c - txns[-1].balance) > EPS:
            st.add(RED, "Bank's closing balance %s differs from the last row %s" % (fmt_bal(c), fmt_bal(txns[-1].balance)))
    cp = f.get("closing_part")
    if cp is not None and txns and txns[-1].balance is not None:
        last = txns[-1].balance
        ok = partial_matches(last, cp) if cp.partial is not None else abs(cp.value - abs(last)) <= EPS
        if not ok:
            st.add(RED, "Bank's closing balance in the summary is %s, but the last row is %s"
                   % (cp.text + ("…" if cp.partial is not None else ""), fmt_bal(last)))
        elif txns[-1].bal_computed:
            st.info.append("The closing balance agrees with the bank's summary (%s)." % cp.text)
    elif txns and txns[-1].bal_computed and not isinstance(cl, Money) and "closing_abs" not in f:
        st.add(AMBER, "The last balance (%s) could not be read in the file; it was worked out from the amounts. "
                      "Compare the closing balance with the bank's copy." % fmt_bal(txns[-1].balance))
    if "closing_abs" in f and txns and txns[-1].balance is not None:
        if abs(f["closing_abs"] - abs(txns[-1].balance)) > EPS:
            st.add(RED, "Bank's closing balance %s differs from the last row %s"
                   % (fmt_amt(f["closing_abs"]), fmt_bal(txns[-1].balance)))
    _check_specials(st)
    # pages
    labels = f.get("page_labels")          # [(physical_page, printed_page_no), ...]
    if labels:
        seq = []
        for phys, no in labels:
            if not seq or no != seq[-1][1]:
                seq.append((phys, no))
        ocr = any(p.source == "ocr" for p in st.pages)
        if ocr and not (len(labels) >= 2 and len(set(no - phys for phys, no in labels)) == 1):
            seq = []                 # page numbers read from scans are trusted only when they all agree
        for (pa, a), (pb, b) in zip(seq, seq[1:]):
            if b - a > max(1, pb - pa) and b - a < 50:
                lv = AMBER if ocr else RED
                st.add(lv, "Page %d of the bank statement seems to be missing (page %d is followed by page %d)."
                       % (a + 1, a, b))
        first_no = (seq[0][1] - (seq[0][0] - 1)) if seq else 1      # printed number of the file's first page
        if seq and 2 < first_no < 500:
            st.add(AMBER, "This file starts at page %d of the bank statement: pages 1 to %d are not in it, so "
                          "transactions before %s are missing. Ask the client for the complete statement. "
                          "The bank's summary (opening balance, totals) covers the whole statement and was not "
                          "compared." % (first_no, first_no - 1,
                                         txns[0].date.strftime("%d-%m-%Y") if txns and txns[0].date else "the first row"))
        elif seq and first_no == 2:
            st.add(AMBER, "The statement starts at page 2. Check whether page 1 is missing "
                          "(it may only be a cover page).")
        tot = f.get("pages_total")
        if tot and seq and max(no for _p, no in seq) < tot:
            st.add(RED, "The statement has %d pages but only up to page %d was found."
                   % (tot, max(no for _p, no in seq)))
    if f.get("pages_printed") and labels and max(no for _p, no in labels) < f["pages_printed"]:
        st.add(RED, "Bank printed %d pages but only up to page %d was found."
               % (f["pages_printed"], max(no for _p, no in labels)))
    if f.get("row_limit") and len(txns) >= f["row_limit"]:
        st.add(AMBER, "This bank allows only %d rows per download and this file has %d. The download may be "
                      "cut short - check the period end." % (f["row_limit"], len(txns)))


def _check_specials(st):
    """Brought-forward lines must equal the balance at that point; page totals must equal the rows."""
    from .tokens import money_in_text
    last_pt = 0
    for kind, pg, ln, n in st.specials:
        kept_before = [t for t in st.txns if t.raw.seq < n]
        bal = kept_before[-1].balance if kept_before else st.opening
        ms = money_in_text(ln.text)
        if kind == "bf" and ms and bal is not None:
            b = _signed(ms[-1], st.flipped)
            unmarked = not ms[-1].suffix and not ms[-1].minus
            if (abs(abs(b) - abs(bal)) > EPS) if unmarked else (abs(b - bal) > EPS):
                st.add(RED, "Page %d brought-forward balance %s does not match the balance read %s"
                       % (pg, fmt_bal(b), fmt_bal(bal)))
            if len(ms) >= 3 and st.facts.get("totals_include_opening") and st.opening is not None:
                dr = r2(sum(t.debit for t in kept_before) + (-st.opening if st.opening < 0 else 0))
                cr = r2(sum(t.credit for t in kept_before) + (st.opening if st.opening > 0 else 0))
                if abs(ms[0].value - dr) > EPS or abs(ms[1].value - cr) > EPS:
                    st.add(RED, "Page %d brought-forward totals %s / %s do not match the rows read %s / %s"
                           % (pg, fmt_amt(ms[0].value), fmt_amt(ms[1].value), fmt_amt(dr), fmt_amt(cr)))
        if kind == "pagetotal" and ms:
            seg = [t for t in st.txns if last_pt <= t.raw.seq < n]
            low = ln.text.lower()
            val = ms[-1].value
            dr, cr = r2(sum(t.debit for t in seg)), r2(sum(t.credit for t in seg))
            want = cr if "credit" in low else dr
            if abs(val - want) > EPS:
                st.add(RED, "Bank's page total (%s) %s does not match the rows on that page %s"
                       % ("credit" if "credit" in low else "debit", fmt_amt(val), fmt_amt(want)))
            if "debit" in low:
                last_pt = n


# ===================================================================== format
def fmt_amt(v):
    if v is None:
        return ""
    neg = v < 0
    v = abs(v)
    s = "%.2f" % v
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
    return ("-" if neg else "") + i + "." + d


def fmt_bal(v):
    if v is None:
        return "?"
    return fmt_amt(abs(v)) + (" Dr" if v < 0 else " Cr")


# ===================================================================== merge / edit
def money_from(v):
    return Money(abs(round(v, 2)), "DR" if v < 0 else "CR", False, False, fmt_bal(v))


def merge(statements):
    """Several files of the same account -> one statement. Overlapping rows are counted once;
    a gap between files shows up as a red note."""
    sts = sorted(statements, key=lambda s: (s.txns[0].date or date.min) if s.txns else date.max)
    if len(sts) == 1:
        sts[0].files = [sts[0].file]
        return sts[0]
    m = Statement()
    first = sts[0]
    m.file = first.file
    m.files = [s.file for s in sts]
    m.bank = first.bank
    m.pages = [p for s in sts for p in s.pages]
    m.page_count = sum(s.page_count for s in sts)
    m.password = first.password
    keep = ("account_no", "name", "ifsc", "limits")
    m.facts = dict((k, v) for k, v in first.facts.items() if k in keep)
    periods = [s.facts["period"] for s in sts if s.facts.get("period")]
    if periods:
        m.facts["period"] = (min(p[0] for p in periods), max(p[1] for p in periods))
    if first.opening is not None:
        m.facts["opening"] = money_from(first.opening)
        m.facts["opening_derived"] = first.opening_derived
    m.reversed = any(s.reversed for s in sts)
    for s in sts:
        for msg in s.info:
            m.info.append("%s: %s" % (os.path.basename(s.file), msg))
    m.txns = []
    pre = []
    for s in sts:
        pre += s.pre_removed
        k = overlap_len(m.txns, s.txns)
        pre += s.txns[:k]
        m.txns += s.txns[k:]
    for i, t in enumerate(m.txns):
        t.raw.seq = i
    m.pre_removed = pre
    verify(m)
    # checks that need each file's own printed totals / pages are carried over from that file
    recomputed = ("Opening balance", "Balances carry", "Opening ", "No transactions")
    for one in sts:
        for lv, msg in one.issues:
            if msg.startswith(recomputed) or "repeated" in msg or msg.startswith("Row deleted"):
                continue
            m.add(lv, "%s: %s" % (os.path.basename(one.file), msg))
    for a, b in zip(sts, sts[1:]):
        if a.txns and b.txns and a.closing is not None and b.opening is not None and abs(a.closing - b.opening) > EPS:
            ad, bd = a.txns[-1].date, b.txns[0].date
            if not (bd and ad and bd <= ad):        # not an overlap
                m.add(RED, "Gap between files: %s ends with %s on %s but %s starts with %s on %s. A statement for "
                           "the days in between may be missing." % (os.path.basename(a.file), fmt_bal(a.closing),
                                                                    ad, os.path.basename(b.file), fmt_bal(b.opening), bd))
    return m


def _staff_mark(t, msg):
    t.issues = [i for i in t.issues if not i[1].startswith(STAFF_PREFIXES)]
    t.add(AMBER, msg)


def edit_row(st, t, date_=None, debit=None, credit=None, balance=None, balance_dr=None):
    """Staff correction from the review screen. The Debit / Credit side typed by staff is kept.
    Values are re-proved immediately."""
    raw = t.raw
    if date_ is not None:
        raw.date = date_
        raw.date_note = None
    if debit or credit:
        amt = debit or credit
        side = "dr" if debit else "cr"
        x = raw.amounts[0][1] if raw.amounts else 0.0
        raw.amounts = [(Money(round(amt, 2), "", False, False, "%.2f" % amt, col=side), x)]
        raw.manual_side = side
    if balance is not None:
        raw.balance = Money(round(abs(balance), 2), "DR" if balance_dr else "CR", False, False, "%.2f" % abs(balance))
    raw.ocr_low, raw.fixed = [], False
    t.confirmed = False
    _staff_mark(t, "Edited by staff")
    verify(st)


def set_opening(st, value):
    st.facts["opening"] = money_from(value)
    st.facts["opening_derived"] = False
    st.opening_typed = True
    verify(st)


def insert_row(st, after, date_, narration, debit, credit, balance):
    """Staff adds a row the reader missed (typed from the PDF). 'after' = index of the row above (-1 = top)."""
    from .rows import RawRow
    ref = st.txns[min(max(0, after), len(st.txns) - 1)] if st.txns else None
    page = ref.raw.page if ref else st.pages[0]
    raw = RawRow(page, ref.raw.lines[0] if (ref and ref.raw.lines) else None)
    raw.manual = True
    raw.date = date_
    raw.narr = [narration] if narration else []
    side = "dr" if debit else "cr"
    amt = debit or credit or 0.0
    raw.amounts = [(Money(round(amt, 2), "", False, False, "%.2f" % amt, col=side), 0.0)]
    raw.manual_side = side
    raw.balance = money_from(balance)
    raw.seq = ref.raw.seq if ref else 0
    t = Txn(raw)
    t.file = ref.file if ref else st.file
    t.source = "typed by staff"
    _staff_mark(t, "Added by staff from the PDF")
    st.txns.insert(after + 1, t)
    verify(st)
    return t


def delete_row(st, t, reason):
    st.txns.remove(t)
    st.deleted.append((t, reason))
    verify(st)


def group_files(statements):
    """Put files of the same account together. A file without an account number (e.g. later pages saved
    separately) joins the account whose balances run straight into it."""
    groups = {}
    loose = []
    for st in statements:
        acct = st.facts.get("account_no")
        if acct:
            groups.setdefault((st.bank.key, acct), []).append(st)
        else:
            loose.append(st)
    for st in loose:
        home = None
        for key, sts in groups.items():
            for o in sts:
                if overlap_len(o.txns, st.txns) or overlap_len(st.txns, o.txns) or \
                        (o.closing is not None and st.opening is not None and abs(o.closing - st.opening) < EPS) or \
                        (st.closing is not None and o.opening is not None and abs(st.closing - o.opening) < EPS):
                    home = key
                    break
            if home:
                break
        if home:
            if st.bank is banks.GENERAL or st.bank.key != home[0]:
                st.bank = banks.by_key(home[0])
            st.facts["account_no"] = home[1]
            groups[home].append(st)
        else:
            groups[(st.bank.key, "file " + os.path.basename(st.file))] = [st]
    return list(groups.values())
