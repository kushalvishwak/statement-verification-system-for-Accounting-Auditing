"""Reading single pieces of text: amounts, dates, Dr/Cr marks."""
import re
from datetime import date

MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}

# ---------------------------------------------------------------- amounts
_SUFFIX = re.compile(r"(?i)(dr|cr|d|c)\.?$")
_MONEY_BODY = re.compile(r"^[-+]?\d{1,3}(,\d{2,3})*\.\d{2}$|^[-+]?\d+\.\d{2}$")
_OCR_FIX = str.maketrans({"@": "0", "O": "0", "o": "0", "l": "1", "I": "1", "|": "1", "S": "5", "B": "8"})
DRCR_WORDS = {"dr", "cr", "dr.", "cr.", "d", "c"}


class Money(object):
    __slots__ = ("value", "suffix", "minus", "fixed", "text", "col", "partial", "lead")

    def __init__(self, value, suffix, minus, fixed, text, col=None, partial=None):
        self.value = value      # always positive, rounded to paise
        self.suffix = suffix    # 'DR', 'CR' or ''
        self.minus = minus      # printed with a leading minus
        self.fixed = fixed      # OCR characters were corrected -> review
        self.text = text
        self.col = col          # for transaction amounts: 'dr' / 'cr' when the column (or a Dr/Cr mark) says so
        self.partial = partial  # scans cut at the edge: None = complete; else the visible paise digit(s) ('' = none)
        self.lead = 0           # scans: number of words before this one that belong to the same figure

    def signed(self, default_sign=1):
        if self.suffix == "DR" or self.minus:
            return -self.value
        if self.suffix == "CR":
            return self.value
        return default_sign * self.value


def _grouping_ok(intpart):
    parts = intpart.split(",")
    if len(parts) == 1:
        return True
    if not (1 <= len(parts[0]) <= 3):
        return False
    if len(parts[-1]) != 3:
        return False
    mids = parts[1:-1]
    return all(len(p) == 2 for p in mids) or all(len(p) == 3 for p in mids)


def parse_money(text, ocr=False):
    """'1,00,000.00' / '-336606.37' / '1,96,015.91DR' / '₹ 16,804.12' -> Money or None."""
    t = text.strip().replace("₹", "").replace("Rs.", "").replace(" ", "")
    junk = False
    bracket = False
    m0 = re.match(r"^(.*?)\((dr|cr|Dr|Cr|DR|CR)\)$", t)          # '1,250.00(Dr)'
    if m0 and m0.group(1)[-1:].isdigit():
        t = m0.group(1) + m0.group(2)
    if not ocr and len(t) > 2 and t[0] == "(" and t[-1] == ")" and t[1:2].isdigit():
        t, bracket = t[1:-1], True                              # '(20,01,250.00)' = minus
    if ocr:
        t2 = t.strip(";:)(|[]{}'\"*~`_—‘’“”").rstrip(",")
        if t2 != t and re.search(r"\.\d{2}(dr|cr|DR|CR|Dr|Cr)?$", t2):
            t, junk = t2, True
    if not t:
        return None
    suffix = ""
    m = _SUFFIX.search(t)
    if m and len(t) > len(m.group(0)) and t[len(t) - len(m.group(0)) - 1].isdigit():
        s = m.group(1).upper()
        suffix = "DR" if s.startswith("D") else "CR"
        t = t[: m.start()]
    fixed = False
    if ocr and re.search(r"[@Oo|lISB]", t) and re.fullmatch(r"-?[\d@Oo|lISB,.]+", t) \
            and sum(c.isdigit() for c in t) >= max(3, len(t) - 3):
        t = t.translate(_OCR_FIX)
        fixed = True
    if ocr and re.fullmatch(r"-?\d{1,3}(\.\d{3})+\.\d{2}", t):      # '9.979.00' : commas read as dots
        t = t[:-3].replace(".", ",") + t[-3:]
        fixed = True
    if ocr and re.fullmatch(r"-?[\d,]+,\d{2}", t):     # OCR read the decimal point as a comma
        head, tail = t.rsplit(",", 1)
        if _grouping_ok(head.lstrip("-")):
            t = head + "." + tail
            fixed = True
    if not _MONEY_BODY.match(t):
        return None
    if t.startswith("+"):
        t = t[1:]
    minus = t.startswith("-") or bracket
    body = t.lstrip("-")
    intpart = body.split(".")[0]
    if not _grouping_ok(intpart) or (len(intpart) > 1 and intpart[0] == "0"):
        return None                         # '09.26' is a date piece, not an amount
    value = round(float(body.replace(",", "")), 2)
    return Money(value, suffix, minus, fixed or junk, text)


_PLAIN = re.compile(r"^\d{1,3}(,\d{2,3})+(\.\d{1,2})?$|^\d{1,12}(\.\d{1,2})?$")


def parse_plain_amount(text):
    """An amount without paise (or with one decimal): 'INR 94815', 'INR 438.4', '1,00,000', '-2500', '5000 Dr'.
    Used only right after 'INR' / 'Rs.' or for a word standing in a Debit / Credit / Amount / Balance column."""
    t = text.strip().replace("₹", "")
    if not t:
        return None
    suffix = ""
    m = re.match(r"^(.*?\d)\s?\(?(dr|cr|Dr|Cr|DR|CR)\)?\.?$", t)
    if m:
        t, suffix = m.group(1), m.group(2).upper()
    minus = False
    if len(t) > 2 and t[0] == "(" and t[-1] == ")":
        t, minus = t[1:-1], True
    if t[:1] and t[0] in "-+":
        minus, t = minus or t[0] == "-", t[1:]
    if not t:
        return None
    if not _PLAIN.match(t) or (len(t) > 1 and t[0] == "0" and t[1].isdigit()):
        return None                                   # '000145' is a cheque number, not an amount
    body = t.split(".")[0]
    if "," in body and not _grouping_ok(body):
        return None
    return Money(round(float(t.replace(",", "")), 2), suffix, minus, False, text)


_PART_BAL = re.compile(r"(\d{1,3}(?:[.,]\d{3})+|\d{1,3}(?:,\d{2})+,\d{3})(?:[.,](\d?))?")


def parse_partial_balance(text, follow=""):
    """A balance whose last digit(s) are cut off by the edge of a scan: '583,434' + '61', '1,010,029.' + '7',
    '1,018,240.7', '822.437.%'. Returns Money(value=rupees, partial=visible paise digit) or None."""
    t = text.strip().rstrip("¢%:;'\"`©$|)(_-~")
    m = _PART_BAL.fullmatch(t)
    if not m:
        return None
    groups = re.split(r"[.,]", m.group(1))
    if len(groups[-1]) != 3 or not (1 <= len(groups[0]) <= 3):
        return None
    rupees = int("".join(groups))
    dec = m.group(2)
    if not dec:
        f = follow.strip()
        dec = f[0] if f[:1].isdigit() and len(f) <= 3 else ""     # '61', '2¢'; not a repeated '37.958' 
    return Money(float(rupees), "", False, True, (text + " " + follow).strip(), partial=dec)


def partial_matches(value, m):
    """Does a worked-out balance agree with every visible digit of a cut-off balance?"""
    v = abs(round(value, 2))
    if int(v) != int(m.value):
        return False
    if m.partial:
        return ("%.2f" % v).split(".")[1].startswith(m.partial)
    return True


def money_fragment(text):
    """Start of an amount cut by a line wrap: '1,00,000.0' or '1,00,000.' """
    t = text.replace("₹", "").strip()
    return bool(re.fullmatch(r"-?[\d,]+\.\d?", t)) and any(c.isdigit() for c in t)


def is_drcr(text):
    return text.strip().lower() in ("dr", "cr", "dr.", "cr.")


# ---------------------------------------------------------------- dates
_D_NUM = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})")
_D_MON = re.compile(r"^(\d{1,2})[-/. ]?([A-Za-z]{3})[A-Za-z]*(?:[-/.,]\s?(\d{4}(?!\d)|\d{2}(?!\d))|,?\s(\d{4}(?!\d))|-\s?$|\s?$)")
_D_PART_NUM = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.]?$")
_D_ISO = re.compile(r"^(20\d\d)[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")


def _mk(d, m, y):
    if y < 100:
        y += 2000
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_date(text):
    """Returns (date, rest_of_token) or (None, None). Year may be missing -> (('PART', d, m), rest)."""
    t = text.strip().replace("@", "0")
    t = re.sub(r"(?<=\d)[Oo]|[Oo](?=\d)", "0", t)
    m = _D_ISO.match(t)
    if m:
        dt = _mk(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        return (dt, t[m.end():]) if dt else (None, None)
    m = _D_NUM.match(t)
    if m:
        y = m.group(3)
        rest = t[m.end():]
        if len(y) == 2 and rest[:2].isdigit():   # '01-07-2026S...' safety, keep 4-digit
            return None, None
        dt = _mk(int(m.group(1)), int(m.group(2)), int(y))
        return (dt, rest) if dt else (None, None)
    m = _D_MON.match(t)
    if m is None:
        m2 = re.match(r"^(\d{1,2})[-/. ]?([A-Za-z]{3})[A-Za-z]*\b", t)
        if m2 and m2.group(2).lower()[:3] in MONTHS:
            return ("PART", int(m2.group(1)), MONTHS[m2.group(2).lower()[:3]]), t[m2.end():]
    if m and m.group(2).lower()[:3] in MONTHS:
        mon = MONTHS[m.group(2).lower()[:3]]
        yr = m.group(3) or m.group(4)
        if yr:
            dt = _mk(int(m.group(1)), mon, int(yr))
            return (dt, t[m.end():]) if dt else (None, None)
        return ("PART", int(m.group(1)), mon), t[m.end():]
    m = _D_PART_NUM.match(t)
    if m and t.endswith(("-", "/", ".")):
        return ("PART", int(m.group(1)), int(m.group(2))), ""
    m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})", t)          # '02/04' : day / month, no year
    if m and 1 <= int(m.group(1)) <= 31 and 1 <= int(m.group(2)) <= 12:
        return ("PART", int(m.group(1)), int(m.group(2))), ""
    return None, None


def complete_date(part, year_text):
    y = year_text.strip().strip("-/.,")
    if not re.fullmatch(r"\d{4}|\d{2}", y):
        return None
    return _mk(part[1], part[2], int(y))


DATE_IN_TEXT = re.compile(
    r"(\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}|\d{1,2}[- ]?(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*[- ,]?\d{2,4})",
    re.I)


def find_dates(text):
    out = []
    for m in DATE_IN_TEXT.finditer(text):
        d, _ = parse_date(m.group(1).replace(" ", "-"))
        if isinstance(d, date):
            out.append(d)
    return out


def money_in_text(text):
    out = []
    for tok in re.findall(r"-?₹?\s?[\d,]+\.\d{2}\s?(?:Dr|DR|Cr|CR)?", text):
        m = parse_money(tok)
        if m:
            out.append(m)
    return out
