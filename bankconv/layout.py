"""Grouping words into lines and lines into transaction rows."""
import re
from datetime import date

from .tokens import parse_money, parse_date, complete_date, money_fragment, is_drcr, parse_plain_amount

CURRENCY_WORDS = ("INR", "RS", "₹")
NOT_AMOUNT_BEFORE = ("page", "pg", "of", "no", "sr", "sl", "s", "chq", "cheque", "ref", "id", "a/c", "ac", "account")


class Line(object):
    def __init__(self, words):
        self.words = sorted(words, key=lambda w: w.x0)
        self.top = min(w.top for w in words)
        self.bottom = max(w.bottom for w in words)
        self.page = words[0].page

    @property
    def yc(self):
        return (self.top + self.bottom) / 2.0

    @property
    def text(self):
        return " ".join(w.text for w in self.words)

    @property
    def x0(self):
        return self.words[0].x0

    def __repr__(self):
        return "L(%s)" % self.text


def group_lines(words):
    if not words:
        return []
    hs = sorted(w.h for w in words if w.h > 0)
    med = hs[len(hs) // 2] if hs else 10.0
    tol = med * 0.55
    lines = []
    for w in sorted(words, key=lambda w: (w.yc, w.x0)):
        placed = False
        for ln in reversed(lines[-3:]):
            if abs(ln["yc"] - w.yc) <= tol:
                ln["w"].append(w)
                n = len(ln["w"])
                ln["yc"] = (ln["yc"] * (n - 1) + w.yc) / n
                placed = True
                break
        if not placed:
            lines.append({"yc": w.yc, "w": [w]})
    out = [Line(l["w"]) for l in lines]
    out.sort(key=lambda l: l.yc)
    return out


# ------------------------------------------------------------ line analysis
def leading_date(line, max_tokens=4, max_x=None):
    """Find a transaction date among the first few words of a line.
    Words before the date may only be serial numbers / transaction ids (they contain a digit),
    so heading lines like 'Date : 01/10/2026' are not taken as transactions.
    Returns (date_or_PART, index_of_last_word_used, leftover_text, index_of_first_word) or None."""
    ws = line.words
    for i in range(min(max_tokens, len(ws))):
        if max_x is not None and ws[i].x0 > max_x:
            break
        if i > 0 and not any(c.isdigit() for c in ws[i - 1].text):
            break
        for span in (3, 2, 1):
            if i + span > len(ws):
                continue
            txt = " ".join(w.text for w in ws[i:i + span])
            d, rest = parse_date(txt)
            if d is None:
                continue
            if rest and (span > 1 or isinstance(d, tuple)):
                continue
            if isinstance(d, tuple) and i + span < len(ws):
                # '01 Jul 26' : a 2-digit year in the next word, unless that word starts the value date ('17 Jul 17 Jul')
                nxt = ws[i + span].text
                after = ws[i + span + 1].text if i + span + 1 < len(ws) else ""
                if re.fullmatch(r"\d{2}", nxt) and not re.match(r"(?i)[a-z]{3}", after):
                    dd = complete_date(d, nxt)
                    if dd:
                        return dd, i + span, "", i
            return d, i + span - 1, rest or "", i
    return None


def money_words(line, ocr=False, plain_ok=None):
    """List of (index, Money) for amount-looking words; joins a following (or a tight preceding) Dr/Cr word.
    plain_ok(word) -> True when the word stands in a Debit / Credit / Amount / Balance column, so an
    amount printed without paise ('25,000', '5000') is accepted there."""
    out = []
    ws = line.words
    taken = set()
    for i, w in enumerate(ws):
        m = parse_money(w.text, ocr)
        if m is None and i > 0 and ws[i - 1].text.upper().rstrip(".:") in CURRENCY_WORDS:
            m = parse_plain_amount(w.text)     # 'INR 94815', 'INR 438.4', 'Rs. 2,00,000'
        if m is None and plain_ok is not None and not ocr and plain_ok(w) and \
                not (i > 0 and ws[i - 1].text.lower().rstrip(".:-") in NOT_AMOUNT_BEFORE) and \
                not re.search(r"(?i)\bpage\b|\bpg\.?\s*\d", line.text):
            m = parse_plain_amount(w.text)
        if m is None:
            continue
        if ocr and i > 0 and re.fullmatch(r"\d{3}[.,]\d{2}(dr|cr|DR|CR)?", w.text) and \
                re.fullmatch(r"\d{1,3}", ws[i - 1].text) and w.x0 - ws[i - 1].x1 < 1.2 * max(w.h, 1):
            m2 = parse_money(ws[i - 1].text + "," + w.text, ocr)      # '708' + '164.64' = 708,164.64
            if m2 is not None:
                m2.fixed, m2.lead = True, 1
                m = m2
        gap = 3 * max(w.h, 1)
        if not ocr and i > 0 and ws[i - 1].text in ("-", "+") and w.x0 - ws[i - 1].x1 < max(w.h, 1) and \
                (i < 2 or ws[i - 1].x0 - ws[i - 2].x1 > w.x0 - ws[i - 1].x1):
            if ws[i - 1].text == "-":
                m.minus = True                 # '- 1,250.00'
            elif not m.col:
                m.col = "cr"                   # '+ 1,250.00'
            taken.add(i - 1)
        nxt_money = i + 2 < len(ws) and (parse_money(ws[i + 2].text, ocr) or parse_plain_amount(ws[i + 2].text))
        closer_to_next = not ocr and nxt_money and i + 1 < len(ws) and \
            ws[i + 2].x0 - ws[i + 1].x1 < ws[i + 1].x0 - w.x1        # 'Dr' belongs to the figure after it
        if not m.suffix and i + 1 < len(ws) and is_drcr(ws[i + 1].text) and ws[i + 1].x0 - w.x1 < gap \
                and not closer_to_next:
            m.suffix = "DR" if ws[i + 1].text.lower().startswith("d") else "CR"
            taken.add(i + 1)
        elif not ocr and not m.suffix and i > 0 and (i - 1) not in taken and is_drcr(ws[i - 1].text) \
                and w.x0 - ws[i - 1].x1 < max(w.h, 1) * 1.2 \
                and (i < 2 or ws[i - 1].x0 - ws[i - 2].x1 > w.x0 - ws[i - 1].x1):
            m.suffix = "DR" if ws[i - 1].text.lower().startswith("d") else "CR"      # 'Cr 12,000.00'
            taken.add(i - 1)
        out.append((i, m))
    return out


HEADER_WORDS = {
    "date": ("date", "txn", "tran", "post", "gl."),
    "bal": ("balance",),
    "amt": ("debit", "credit", "withdraw", "withdrawl", "withdrawal", "deposit", "dr", "cr", "amt.", "amount",
            "नामे", "कासी", "आहरण", "डेबिट", "जमा", "क्रेडिट"),
    "text": ("narration", "particulars", "description", "remarks", "details", "वरण", "ब्यौरा", "नांक", "तारीख"),
}


_BAL_WORD = re.compile(r"\bbal(ance|\.)?\b|शेष|बकाया|बाकी")


def is_header_line(lines, i):
    """A table heading: 'balance' (or 'Bal.') plus debit/credit words within this line or the next one."""
    txt = " ".join(l.text.lower() for l in lines[i:i + 2])
    if not _BAL_WORD.search(lines[i].text.lower()) and not _BAL_WORD.search(txt):
        return False
    has_amt = any(re.search((r"\b%s" if k.isascii() else "%s") % re.escape(k), txt) for k in HEADER_WORDS["amt"])
    has_txt = any(k in txt for k in HEADER_WORDS["text"]) or "date" in txt
    money = sum(1 for w in lines[i].words if parse_money(w.text))
    if money or any(isinstance(parse_date(w.text)[0], date) for w in lines[i].words):
        return False                     # 'Statement Period : 01/04/2026 to ...' is not a heading
    own = lines[i].text.lower()
    own_kw = _BAL_WORD.search(own) or any(k in own for k in HEADER_WORDS["text"]) or \
        any(re.search((r"\b%s" if k.isascii() else "%s") % re.escape(k), own) for k in HEADER_WORDS["amt"])
    return bool(has_amt and has_txt and own_kw)
