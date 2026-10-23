"""Tally XML for bank vouchers - imports in TallyPrime 2.1 and later
(Gateway of Tally > Import > Transactions > select this XML file)."""
import re
from xml.sax.saxutils import escape as _escape

_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def escape(text):
    """XML-safe text (control characters from PDFs make Tally reject the file)."""
    return _escape(_CTRL.sub("", text or ""))

DEFAULT_LEDGERS = {
    "Bank charges": "Bank Charges",
    "Interest paid (CC / loan)": "Interest on CC / Loan",
    "Penal charges": "Penal Interest",
    "Interest received": "Interest Received",
    "Cash deposit": "Cash",
    "Cash withdrawal": "Cash",
    "GST payment": "GST Payable",
    "TDS / Income-tax payment": "Income Tax / TDS",
    "Insurance": "Insurance",
    "Salary / Wages": "Salary & Wages",
    "Rent": "Rent",
}
SUSPENSE = "Suspense A/c"
# Contra only for cash: Tally accepts a Contra voucher only between cash / bank ledgers
CONTRA_GROUPS = ("Cash deposit", "Cash withdrawal")


def _amt(x):
    return "%.2f" % x


def _entry(ledger, debit_amount=None, credit_amount=None):
    # Tally: debit = ISDEEMEDPOSITIVE Yes with negative AMOUNT
    if debit_amount is not None:
        return ("<ALLLEDGERENTRIES.LIST><LEDGERNAME>%s</LEDGERNAME><ISDEEMEDPOSITIVE>Yes</ISDEEMEDPOSITIVE>"
                "<AMOUNT>-%s</AMOUNT></ALLLEDGERENTRIES.LIST>" % (escape(ledger), _amt(debit_amount)))
    return ("<ALLLEDGERENTRIES.LIST><LEDGERNAME>%s</LEDGERNAME><ISDEEMEDPOSITIVE>No</ISDEEMEDPOSITIVE>"
            "<AMOUNT>%s</AMOUNT></ALLLEDGERENTRIES.LIST>" % (escape(ledger), _amt(credit_amount)))


def counter_ledger(t, mapping, ledger_memory=None):
    if ledger_memory and t.party and t.party in ledger_memory:
        return ledger_memory[t.party]
    return mapping.get(t.group) or DEFAULT_LEDGERS.get(t.group) or SUSPENSE


def write_tally_xml(path, txns, company, bank_ledger, mapping=None, ledger_memory=None):
    mapping = mapping or {}
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           "<ENVELOPE><HEADER><TALLYREQUEST>Import Data</TALLYREQUEST></HEADER><BODY><IMPORTDATA>",
           "<REQUESTDESC><REPORTNAME>Vouchers</REPORTNAME><STATICVARIABLES>"
           "<SVCURRENTCOMPANY>%s</SVCURRENTCOMPANY></STATICVARIABLES></REQUESTDESC><REQUESTDATA>" % escape(company)]
    n = 0
    for t in txns:
        if not t.date or not (t.debit or t.credit):
            continue
        other = counter_ledger(t, mapping, ledger_memory)
        if t.group in CONTRA_GROUPS:
            vtype = "Contra"
        else:
            vtype = "Payment" if t.debit else "Receipt"
        narr = t.narration + ((" | Ref: " + t.ref) if t.ref else "") + ((" | " + t.remark) if t.remark else "")
        d = t.date.strftime("%Y%m%d")
        if t.debit:      # money left the bank: other ledger Dr, bank Cr
            lines = _entry(other, debit_amount=t.debit) + _entry(bank_ledger, credit_amount=t.debit)
        else:            # money came in: bank Dr, other ledger Cr
            lines = _entry(bank_ledger, debit_amount=t.credit) + _entry(other, credit_amount=t.credit)
        out.append('<TALLYMESSAGE xmlns:UDF="TallyUDF"><VOUCHER VCHTYPE="%s" ACTION="Create">'
                   "<DATE>%s</DATE><EFFECTIVEDATE>%s</EFFECTIVEDATE><VOUCHERTYPENAME>%s</VOUCHERTYPENAME>"
                   "<NARRATION>%s</NARRATION>%s</VOUCHER></TALLYMESSAGE>"
                   % (vtype, d, d, vtype, escape(narr[:500]), lines))
        n += 1
    out.append("</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out))
    return n
