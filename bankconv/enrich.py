"""Party name and Group (auto-grouping) from the narration. Staff can change both."""
import re

GROUPS = [
    "Sales / Receipts", "Govt receipt - Gram Panchayat (NICMEPO)", "Purchase / Supplier payment",
    "Cash deposit", "Cash withdrawal", "Salary / Wages", "Rent", "Bank charges", "Interest paid (CC / loan)",
    "Penal charges", "Cheque return", "Interest received", "Loan / EMI", "GST payment",
    "TDS / Income-tax payment", "Drawings / Personal", "Capital introduced", "Inter-account transfer",
    "Insurance", "Other",
]

# (pattern, group, applies to: 'dr', 'cr' or None for both). First match wins.
RULES = [
    (r"CHQ DEP RET|RET CHGS|CHQ RET|\bRETURN(ED)?\b|^REJECT|\bREJECT:|INWARD RETURN|I/W RET|O/W RET", "Cheque return", None),
    (r"\bPENAL|PNLCHRG|PNL CHRG", "Penal charges", None),
    (r"\bINT\.?\s*COLL|INTEREST COLL|\bINT\.?\s*DEBIT|INTEREST DEBIT|\bINT\.?\s*ON\s*CC|:INT\.", "Interest paid (CC / loan)", "dr"),
    (r"\bINT\.?\s*PD\b|INTEREST PAID|\bINT\.?\s*CREDIT|INTEREST CREDIT|\bSB INT|CREDIT INTEREST|\bINT\.?\s*PAID",
     "Interest received", "cr"),
    (r"NICMEPO|GRAM PANCHAYAT|GRAM PANCHAYT|PANCHAYAT|\bJANPAD|\bE-?FMS\b|\bPFMS\b",
     "Govt receipt - Gram Panchayat (NICMEPO)", "cr"),
    (r"\bCHARGES?\b|\bCHRG|\bCHGS?\b|SMS ALERT|INSTAALERT|MOB ALRT|LEDGER FOLIO|PROC\.? CHG|\bPROCESSING FEE|\bCIBIL|"
     r"INSPECTION|SOUND BOX|EDC RENTAL|\bMDR\b|\bAMC\b|\bFOLIO\b|STAMP DUTY|DEBIT CARD FEE|ANNUAL FEE|BOBMEAC|"
     r"QTRCHARGES|SMSCHARGES|CASH DEP CHG|IMPS CHG|NEFT CHGS|RTGS CHGS|SERVICE CHARGE|MIN BAL", "Bank charges", "dr"),
    (r"\bGST\b.*CHALLAN|\bGSTN\b|\bCBIC\b|^GIB/.*/GST|/GST/|GST PMT|GST PAYMENT", "GST payment", "dr"),
    (r"\bCBDT\b|\bITD\b|\bTDS\b|INCOME TAX|ADVANCE TAX|\bOLTAS\b|\bDTAX\b|SELF ASSESSMENT", "TDS / Income-tax payment", "dr"),
    (r"\bEMI\b|\bLOAN\b|\bLNPY|ECS.*\bFIN|BAJAJ FIN|NACH.*\bFIN|\bCHOLA", "Loan / EMI", "dr"),
    (r"INSURANCE|\bLIC\b|PREMIUM|\bPOLICY\b|METLIFE|LIFE INS|\bGIC\b", "Insurance", "dr"),
    (r"\bSALARY\b|\bSAL\b|\bWAGES\b", "Salary / Wages", "dr"),
    (r"\bRENT\b", "Rent", "dr"),
    (r"\bATM\b|\bATMD|\bATW\b|CASH WDL|CASH WITHDRAWAL|\bCWDR\b|\bNWD\b|CASH PAID|PAID TO SELF|"
     r"\bSELF\b(?!.*(UPI|NEFT|IMPS|RTGS|TRF|TRANSFER|IB ))", "Cash withdrawal", "dr"),
    (r"BY CASH|CASH DEP|CASH DEPOSIT|\bCDM\b|CSH DEP|\bBNA\b", "Cash deposit", "cr"),
]

CASH_RX = re.compile(r"BY CASH|CASH DEP|CASH DEPOSIT|\bCDM\b|\bBNA\b|\bATM\b|\bATMD|\bATW\b|CASH WDL|CASH WITHDRAWAL|"
                     r"PAID TO SELF|CASH PAID|\bCWDR\b|\bNWD\b|\bSELF\b(?!.*(UPI|NEFT|IMPS|RTGS|TRF|TRANSFER|IB ))", re.I)


def auto_group(t):
    text = (t.narration + " " + t.ref).upper()
    side = "dr" if t.debit else "cr"
    for pat, grp, only in RULES:
        if only and only != side:
            continue
        if re.search(pat, text):
            return grp
    if side == "cr":
        return "Sales / Receipts"
    return "Purchase / Supplier payment"


def is_cash(t):
    return bool(CASH_RX.search(t.narration.upper())) and not re.search(r"CHG|CHARGE", t.narration.upper())


_NAME_OK = re.compile(r"^[A-Za-z][A-Za-z .&'()-]{2,}$")


def _clean(n):
    n = re.sub(r"\s+", " ", n or "").strip(" -/:.,")
    n = re.sub(r"^(MR|MRS|MS|M/S|SHRI|SMT)\.?\s+", "", n, flags=re.I)
    return n.upper()


def party_name(t):
    s = re.sub(r"(?<=[0-9/@-])\s+(?=[0-9A-Za-z/@-])|(?<=[0-9A-Za-z])\s+(?=[/@-]|[0-9]{3,})", "", t.narration)
    s = re.sub(r"\b([A-Z]{2}) ([A-Z]{2}0[A-Z0-9]{6})\b", r"\1\2", s)
    u = s.upper()
    pats = [
        r"TRANSFER TO\s+\d+\s+(?:MR\.?|MRS\.?|MS\.?|M/S\.?)?\s*([A-Z .]+?)\s*/?\s*$",
        r"TRANSFER FROM\s+\d+\s+(?:MR\.?|MRS\.?|MS\.?|M/S\.?)?\s*([A-Z .]+?)\s*/?\s*$",
        r"NEFT (?:CR|DR)-[A-Z0-9]{11}-([^-]+)",
        r"RTGS (?:CR|DR)-[A-Z0-9]{11}-([^-]+)",
        r"IMPS-\d+-([^-]+)",
        r"WBO:\s*([^:]+?)\s*:",
        r"FT - (?:CR|DR) - \d+ - (.+)$",
        r"CASH DEPOSIT BY - ([^-]+)",
        r"UPI-([A-Z][A-Z .]+?)-[A-Z0-9.@_-]*@",
        r"UPI-\d+-([A-Z][A-Z .]{2,})-",
        r"(?:NEFT|RTGS|IMPS)/[A-Z]{4}/(.+)$",
        r"(?:INF/NEFT|RTGS|MMT/IMPS)/[^/]+/(?:[A-Z]{4}0[A-Z0-9]{6}/)?([^/]+?)(?:/[A-Z]{4}0[A-Z0-9]{6})?$",
        r"CLG/([^/]+)/",
        r"ECS-(.+)$",
        r"NEFT-[A-Z0-9]+-([A-Z][A-Z .]+?)(?:-|$)",
        r"\bTO TRF\s+(.+)$",
        r"^TO\s+([A-Z][A-Z .]{3,})$",
    ]
    for p in pats:
        m = re.search(p, u)
        if m:
            n = _clean(m.group(1))
            if _NAME_OK.match(n) and not re.search(r"PAYMENT ?FROM|^UPI$|^TRANSFER|^SELF$|^CASH", n):
                return n
    m = re.search(r"([A-Za-z0-9._]{3,}@[A-Za-z]{2,})", t.narration.replace(" ", ""))
    if m:
        return m.group(1).lower()
    if re.fullmatch(r"[A-Z][A-Z .]{3,40}", u.strip()) and not re.search(
            r"CASH|CHARGE|CHG|TRANSFER|INTEREST|INT\.|NICMEPO|SMS|SELF|ECS", u):
        return _clean(u)
    return ""


def enrich(st):
    """Party name and Group for every row. A Group chosen by staff is never changed; other groups are
    worked out again (a row corrected from Credit to Debit gets a matching group)."""
    for t in st.txns:
        if not t.party:
            t.party = party_name(t)
        if not t.group_manual:
            t.group = auto_group(t)
    _pair_returns(st.txns)


def _pair_returns(txns):
    """A returned cheque reverses an earlier credit (or debit): tag both so sales / payments are not overstated."""
    used = set()
    for i, t in enumerate(txns):
        if t.group != "Cheque return" or re.search(r"CHG|CHARGE", t.narration.upper()):
            continue
        amt = t.debit or t.credit
        if not amt:
            continue
        for j in range(i - 1, max(-1, i - 300), -1):
            o = txns[j]
            if j in used or o.group == "Cheque return" or o.group_manual:
                continue
            same_side_opposite = (t.debit and abs(o.credit - amt) < 0.005) or (t.credit and abs(o.debit - amt) < 0.005)
            if same_side_opposite and (not t.date or not o.date or 0 <= (t.date - o.date).days <= 45):
                o.group = "Cheque return"
                note = "Cheque returned on %s" % (t.date.strftime("%d-%m-%Y") if t.date else "later date")
                if note not in o.remark:
                    o.remark = (o.remark + " | " if o.remark else "") + note
                back = "Return of entry dated %s" % (o.date.strftime("%d-%m-%Y") if o.date else "")
                if back not in t.remark:
                    t.remark = (t.remark + " | " if t.remark else "") + back
                used.add(j)
                break


def similar_parties(names):
    """Spelling variants of one party (DINESH SHARMA / DENESH SHARMA / DINESH SHRAMA)."""
    import difflib
    names = sorted(set(n for n in names if n and "@" not in n))
    groups, seen = [], set()
    for a in names:
        if a in seen:
            continue
        g = [a]
        for b in names:
            if b != a and b not in seen and difflib.SequenceMatcher(None, a, b).ratio() >= 0.86:
                g.append(b)
        if len(g) > 1:
            seen.update(g)
            groups.append(g)
    return groups
