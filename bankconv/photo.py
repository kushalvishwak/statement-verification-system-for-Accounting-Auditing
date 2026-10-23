"""Phone photos / poor scans: read the figure columns first, line by line, then attach the
date and narration from the same line. Used only for pages that came from a photo."""
import re
from datetime import date

from .extract import _clean_strip, _segments, NUM_WHITELIST, pytesseract
from .layout import group_lines, leading_date
from .rows import RawRow, find_header, _join_wrapped, _money_role, TOTAL_WORDS
from .tokens import parse_money, parse_date, money_in_text


def _bands(b, min_h):
    """Text lines in a cleaned strip -> list of (y0, y1)."""
    import numpy as np
    ink = (b < 128).astype("uint8").sum(1)
    thr = max(2, int(b.shape[1] * 0.002))
    on = ink > thr
    bands, y = [], 0
    n = len(on)
    while y < n:
        if on[y]:
            y0 = y
            while y < n and on[y]:
                y += 1
            if y - y0 >= min_h:
                bands.append((y0, y))
        y += 1
    return bands


def _read_tokens(b, x_off, y_off, scale):
    import cv2
    from PIL import Image
    out = []
    for sx0, sx1 in _segments(b):
        tok = b[:, max(0, sx0 - 10):sx1 + 10]
        tok = cv2.copyMakeBorder(tok, 10, 10, 10, 10, cv2.BORDER_CONSTANT, value=255)
        try:
            d = pytesseract.image_to_data(Image.fromarray(tok), config="--psm 7 --oem 1 -c tessedit_char_whitelist=" + NUM_WHITELIST,
                                          output_type=pytesseract.Output.DICT)
        except Exception:
            continue
        txt = "".join((t or "").strip() for t in d["text"])
        confs = [float(c) for c, t in zip(d["conf"], d["text"]) if (t or "").strip()]
        if txt:
            out.append((txt, x_off + sx0 / scale, x_off + sx1 / scale, min(confs) if confs else 0.0))
    return out


def _date_from_crop(img, x0, x1, y0, y1):
    import numpy as np
    import cv2
    from PIL import Image
    crop = np.asarray(img.crop((int(x0), int(y0), int(x1), int(y1))))
    if crop.size == 0:
        return None
    b = _clean_strip(crop)
    b = cv2.copyMakeBorder(b, 10, 10, 10, 10, cv2.BORDER_CONSTANT, value=255)
    try:
        txt = pytesseract.image_to_string(Image.fromarray(b), config="--psm 7 --oem 1 -c tessedit_char_whitelist=0123456789-/.S")
    except Exception:
        return None
    d, _ = parse_date(txt.strip())
    return d if isinstance(d, date) else None


_DT = re.compile(r"(\d{2})[-/.](\d{2})[-/.](\d{4})")


def loose_date(text):
    """Date from OCR text where 0 may be read as @, Q, O or o and spaces may creep in."""
    t = text[:30]
    t = re.sub(r"[@QOoD]", "0", t)
    t = re.sub(r"(?<=[\d-])\s+(?=[\d-])", "", t)
    m = _DT.search(t)
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return ("BAD", int(m.group(1)), int(m.group(2)), m.group(3))


def photo_rows(page, profile, prev_labels=None):
    """Returns (rows, specials, labels) for one photo page, or None if the page layout is not understood.
    A page without its own table heading uses the heading of the page before."""
    import numpy as np
    img = page.get_full_image()
    if img is None:
        return None
    lines = [l for l in group_lines(page.words) if not profile.skip_line(l.text)]
    hb, labels = find_header(lines)
    if not labels:
        if not prev_labels:
            return None
        labels, hb = prev_labels, None
    money_lab = [l for l in labels if l["role"] in ("debit", "credit", "bal")]
    date_lab = [l for l in labels if l["role"] in ("date",)]
    if len(money_lab) < 2:
        return None
    W = img.width
    c0 = min(l["x0"] for l in money_lab) - W * 0.05
    c1 = max(l["x1"] for l in money_lab) + W * 0.02
    top = (lines[hb[-1]].bottom + 2) if hb else 5
    # bottom: last line that has figures or the end-of-report line
    bottom = img.height - 5
    for ln in lines[(hb[-1] + 1) if hb else 0:]:
        if profile.doc_end(ln.text.lower()):
            bottom = ln.top - 2
            break
    hs = sorted(w.h for l in lines for w in l.words)
    h = hs[len(hs) // 2] if hs else 25
    scale = 2.0
    strip = np.asarray(img.crop((int(c0), int(top), int(c1), int(bottom))))
    b = _clean_strip(strip)
    bands = _bands(b, max(4, int(h * scale * 0.45)))
    rows, specials = [], []
    left_x0 = date_lab[0]["x0"] - W * 0.02 if date_lab else W * 0.02
    for y0, y1 in bands:
        if (y1 - y0) > h * scale * 2.6:      # two lines stuck together: split in the middle
            mids = [(y0, (y0 + y1) // 2), ((y0 + y1) // 2, y1)]
        else:
            mids = [(y0, y1)]
        for a0, a1 in mids:
            toks = _read_tokens(b[max(0, a0 - 4):a1 + 4, :], c0, 0, scale)
            monies = []
            for i, (txt, x0, x1, conf) in enumerate(toks):
                m = parse_money(txt, True)
                if m is None:
                    continue
                if not m.suffix and i + 1 < len(toks) and toks[i + 1][0].upper() in ("DR", "CR"):
                    m.suffix = toks[i + 1][0].upper()
                monies.append((m, x1, conf))
            if not monies:
                continue
            yc = top + ((a0 + a1) / 2.0) / scale
            # the first-pass line at this height gives date and narration
            near = [l for l in lines if abs(l.yc - yc) < h * 0.9 and l.top > top - h]
            ln = min(near, key=lambda l: abs(l.yc - yc)) if near else None
            text = ln.text.lower() if ln else ""
            is_total = ln is not None and re.search(r"\btotal\b", text) and leading_date(ln, 4, W * 0.45) is None \
                and loose_date(ln.text) is None
            if ln is not None and ("brought forward" in text or "opening balance" in text or is_total):
                kind = "bf" if "brought" in text else ("open" if "opening" in text else "end")
                specials.append((kind, page.number, _fake_line(ln, monies, page), len(rows)))
                continue
            from .layout import Line
            row = RawRow(page, ln if ln else _blank_line(page, yc, h))
            d = None
            narr_words = []
            if ln:
                ld = leading_date(ln, 4, W * 0.45)
                skip = []
                if ld and isinstance(ld[0], date):
                    d = ld[0]
                    if ld[2]:
                        row.tranid.append(ld[2])
                    skip = ln.words[ld[3]:ld[1] + 1]
                else:
                    ldd = loose_date(ln.text)
                    if isinstance(ldd, date):
                        d = ldd
                    elif ldd:
                        row.extra.append(ldd)
                    skip = [w for w in ln.words[:3] if re.search(r"\d{2}.?\d{2}.?\d{2,4}", w.text)]
                narr_words = [w for w in ln.words if w not in skip and w.x1 < c0 + W * 0.01]
            if d is None:
                d = _date_from_crop(img, left_x0, left_x0 + W * 0.14, yc - h * 0.8, yc + h * 0.8)
            row.date = d
            monies.sort(key=lambda z: z[1])
            bals, amts = [], []
            for m, x, cf in monies:
                probe = _Probe(x)
                role, side = _money_role(probe, labels, None, W)
                if side:
                    m.col = side
                (bals if role == "bal" else amts).append((m, x))
            if not bals and amts and not any(l["role"] == "bal" for l in labels):
                bals = [amts.pop()]
            if len(bals) > 1:
                amts += bals[:-1]
                bals = bals[-1:]
            if bals:
                row.balance, row.bal_x = bals[0]
            row.amounts = sorted(amts, key=lambda mx: mx[1])
            row.ocr_low = [m.text for m, x, cf in monies if cf < 70]
            row.narr = [w.text for w in narr_words]
            profile.fix_row(row)
            rows.append(row)
    return rows, specials, labels


class _Probe(object):
    """A figure position, shaped like a word, for the column lookup."""
    def __init__(self, x1):
        self.x1 = x1
        self.x0 = x1 - 1


def _blank_line(page, yc, h):
    from .extract import Word
    from .layout import Line
    return Line([Word("", 0, 1, yc - h / 2, yc + h / 2, 0, page.number)])


def _fake_line(ln, monies, page):
    """A brought-forward / total line rebuilt with the figures read cleanly."""
    from .extract import Word
    from .layout import Line
    words = [Word(w.text, w.x0, w.x1, w.top, w.bottom, w.conf, page.number) for w in ln.words
             if not parse_money(w.text, True)]
    for m, x, c in monies:
        words.append(Word(m.text + ("" if m.suffix and m.text.upper().endswith(m.suffix) else (m.suffix or "")),
                          x - 10, x, ln.top, ln.bottom, c, page.number))
    return Line(words)
