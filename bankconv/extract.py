"""Page reading: turns each PDF page into a list of words with positions.

Text PDFs are read directly. Pages with no usable text (scans, photos,
'Microsoft Print to PDF' copies) are rendered and read with offline OCR.
Nothing is written to disk and nothing leaves the computer.
"""
import io
import re

import pdfplumber

try:
    import pytesseract
except ImportError:  # OCR optional at import time; checked when needed
    pytesseract = None


def _find_tesseract():
    """Use the Tesseract copy shipped inside the app folder (portable install), else a normal install."""
    import os
    import sys
    base = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__)))
    for cand in (os.path.join(base, "tesseract", "tesseract.exe"),
                 os.path.join(os.path.dirname(base), "tesseract", "tesseract.exe"),
                 r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                 r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
        if os.path.exists(cand):
            os.environ.setdefault("TESSDATA_PREFIX", os.path.join(os.path.dirname(cand), "tessdata"))
            return cand
    return None


if pytesseract is not None:
    _t = _find_tesseract()
    if _t:
        pytesseract.pytesseract.tesseract_cmd = _t

RENDER_DPI = 300
MIN_TEXT_CHARS = 40          # fewer real characters than this -> treat page as image


class PdfLocked(Exception):
    pass


class Word(object):
    __slots__ = ("text", "x0", "x1", "top", "bottom", "conf", "page")

    def __init__(self, text, x0, x1, top, bottom, conf=100.0, page=0):
        self.text, self.x0, self.x1 = text, float(x0), float(x1)
        self.top, self.bottom, self.conf, self.page = float(top), float(bottom), float(conf), page

    @property
    def yc(self):
        return (self.top + self.bottom) / 2.0

    @property
    def h(self):
        return self.bottom - self.top

    def __repr__(self):
        return "W(%r %.0f-%.0f @%.0f)" % (self.text, self.x0, self.x1, self.top)


class Page(object):
    def __init__(self, number, width, height, words, source, image=None):
        self.number = number          # 1-based page number in the file
        self.width = width
        self.height = height
        self.words = words
        self.source = source          # 'text' or 'ocr'
        self.image = image            # PIL image for OCR pages (used by review screen)
        self.image_scale = 1.0
        self.full_png = None          # full-size page picture, kept compressed (scans only)
        self.photo = False

    def set_full_image(self, img):
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=False, compress_level=1)
        self.full_png = buf.getvalue()

    def get_full_image(self):
        if not self.full_png:
            return None
        from PIL import Image
        return Image.open(io.BytesIO(self.full_png)).convert("L")


def open_pdf(path, passwords=()):
    """Open a PDF, trying each password. Returns (pdfplumber.PDF, password_used)."""
    tried = [""] + [p for p in passwords if p]
    last = None
    for pw in tried:
        pdf = None
        try:
            pdf = pdfplumber.open(path, password=pw)
            if len(pdf.pages):
                pdf.pages[0].chars           # force a read so a wrong password is detected here
            return pdf, pw
        except Exception as e:  # pdfminer raises PDFPasswordIncorrect / PSException
            last = e
            try:
                if pdf is not None:
                    pdf.close()
            except Exception:
                pass
            sig = type(e).__name__ + repr(e) + repr(getattr(e, "args", ""))
            if "Password" in sig or "password" in sig or "Encrypt" in sig:
                continue
            raise
    raise PdfLocked(str(last))


def _text_words(pg, number):
    words = []
    for w in pg.extract_words(keep_blank_chars=False, use_text_flow=False,
                              extra_attrs=[], x_tolerance=1.5, y_tolerance=2):
        t = w["text"].strip()
        if t:
            words.append(Word(t, w["x0"], w["x1"], w["top"], w["bottom"], 100.0, number))
    return words


def render_page(path, index, password, dpi=RENDER_DPI):
    """Render one page to a PIL image (pdfium)."""
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(path, password=password or None)
    try:
        return doc[index].render(scale=dpi / 72.0).to_pil().convert("L")
    finally:
        doc.close()


def _ocr_words(img, number):
    data = pytesseract.image_to_data(img, config="--psm 6 --oem 1",
                                     output_type=pytesseract.Output.DICT)
    words = []
    for i, t in enumerate(data["text"]):
        t = (t or "").strip()
        if not t or t in ("|", "||", "[", "]", "{", "}", "‘", "'", '"'):
            continue
        t = t.strip("|[]{}")
        if not t:
            continue
        x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
        words.append(Word(t, x, x + w, y, y + h, float(data["conf"][i]), number))
    return words


def _quality(words):
    """Sum of confidence of real-looking words: high when the page is upright."""
    return sum(w.conf for w in words if w.conf > 60 and len(w.text) >= 3
               and sum(c.isalnum() for c in w.text) >= 0.7 * len(w.text))


def _osd_angle(img):
    try:
        small = img.copy()
        small.thumbnail((2000, 2000))
        osd = pytesseract.image_to_osd(small, config="--psm 0")
        a = int(re.search(r"Rotate: (\d+)", osd).group(1))
        c = float(re.search(r"Orientation confidence: ([\d.]+)", osd).group(1))
        return a, c
    except Exception:
        return 0, 0.0


def _clean_photo(img, force=False):
    """Even out shadows / uneven light in phone photos and scans (no effect on clean pages)."""
    try:
        import numpy as np
        import cv2
    except ImportError:
        return img
    a = np.asarray(img)
    if not force and float(np.percentile(a, 60)) >= 245:      # clean white page: leave as is
        return img
    small = cv2.resize(a, (max(8, a.shape[1] // 8), max(8, a.shape[0] // 8)))
    bg = cv2.resize(cv2.medianBlur(small, 21), (a.shape[1], a.shape[0]))
    from PIL import Image
    return Image.fromarray(cv2.divide(a, bg, scale=255))


def _remove_grid(img):
    """Erase long table border lines so they are not read as ';', ')' or '1'."""
    try:
        import numpy as np
        import cv2
        from PIL import Image
    except ImportError:
        return img
    a = np.asarray(img).copy()
    ink = (a < 160).astype("uint8") * 255
    h, w = a.shape[:2]
    hor = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (max(40, w // 25), 1)))
    ver = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(40, h // 30))))
    mask = cv2.dilate(cv2.bitwise_or(hor, ver), np.ones((3, 3), "uint8"))
    a[mask > 0] = 255
    return Image.fromarray(a)


def _deskew(img):
    """Straighten a slightly tilted photo/scan (up to +-5 degrees)."""
    try:
        import numpy as np
        import cv2
        from PIL import Image
    except ImportError:
        return img
    a = np.asarray(img)
    small = cv2.resize(a, (a.shape[1] // 3, a.shape[0] // 3))
    ink = (small < 150).astype("float32")
    ink = cv2.dilate(ink, np.ones((1, 15), "uint8"))      # smear words into line bars
    h, w = ink.shape
    best, best_s = 0.0, -1.0
    for ang in [x / 4.0 for x in range(-20, 21)]:
        M = cv2.getRotationMatrix2D((w / 2, h / 2), ang, 1.0)
        r = cv2.warpAffine(ink, M, (w, h), flags=cv2.INTER_NEAREST, borderValue=0)
        prof = r.sum(1)
        s = float(np.var(prof))
        if s > best_s:
            best, best_s = ang, s
    if abs(best) < 0.2:
        return img
    M = cv2.getRotationMatrix2D((a.shape[1] / 2, a.shape[0] / 2), best, 1.0)
    out = cv2.warpAffine(a, M, (a.shape[1], a.shape[0]), flags=cv2.INTER_CUBIC, borderValue=255)
    return Image.fromarray(out)


def _ratio(words):
    return _quality(words) / float(len(words) or 1)


def _quick_orientation(img):
    """Try the four turns on a small centre crop and keep the one that reads best."""
    w, h = img.size
    crop = img.crop((int(w * .15), int(h * .15), int(w * .85), int(h * .85)))
    crop.thumbnail((1400, 1400))
    best_a, best_r, base = 0, -1.0, None
    for a in (0, 90, 270, 180):
        r = _ratio(_ocr_words(crop.rotate(a, expand=True), 0))
        if a == 0:
            base = r
        if r > best_r:
            best_a, best_r = a, r
    return best_a if (best_a and best_r > 2 * max(base, 1.0)) else 0


def ocr_page(img, number, photo_hint=False):
    """OCR with automatic upright-turning. Returns (words, image_used)."""
    if pytesseract is None:
        raise RuntimeError("OCR engine (Tesseract) is not installed")
    cleaned = _clean_photo(img, force=photo_hint)
    photo = photo_hint or (cleaned is not img)
    img = cleaned
    angle, conf = _osd_angle(img)
    if conf >= 1.0:
        if angle:
            img = img.rotate(angle, expand=True)
    else:
        a = _quick_orientation(img)
        if a:
            img = img.rotate(a, expand=True)
    img = _deskew(img)
    img = _remove_grid(img)
    words = _ocr_words(img, number)
    if _ratio(words) < 25:              # still reads badly: last attempt with the quick check
        a = _quick_orientation(img)
        if a:
            img = img.rotate(a, expand=True)
            words = _ocr_words(img, number)
    ocr_page.last_photo = photo
    return words, img


def read_pages(path, passwords=(), progress=None):
    """Read every page. Returns (pages, password_used, page_count)."""
    pdf, pw = open_pdf(path, passwords)
    pages = []
    try:
        n = len(pdf.pages)
        if n == 0:
            raise ValueError("This PDF has no pages.")
        for i, pg in enumerate(pdf.pages):
            if progress:
                progress(i, n)
            words = _text_words(pg, i + 1)
            real = sum(len(w.text) for w in words)
            area = float(pg.width * pg.height) or 1.0
            try:
                big = any((float(im.get("width", 0)) * float(im.get("height", 0))) / area > 0.5 for im in (pg.images or []))
            except Exception:
                big = False
            # a page is read as text when it has real text; a full-page picture with only a few words
            # of text on top (a stamp, a page number) is a scan and is read with OCR
            if real >= MIN_TEXT_CHARS and not (big and real < 300):
                pages.append(Page(i + 1, float(pg.width), float(pg.height), words, "text"))
                continue
            img = render_page(path, i, pw)
            words, img = ocr_page(img, i + 1, photo_hint=big)
            pg_obj = Page(i + 1, float(img.width), float(img.height), words, "ocr",
                          img.resize((img.width // 2, img.height // 2)))
            pg_obj.image_scale = 0.5          # small copy kept only in memory for the review screen
            pg_obj.set_full_image(img)         # used for re-reading figures, then dropped
            pg_obj.photo = getattr(ocr_page, "last_photo", False)
            pages.append(pg_obj)
    finally:
        pdf.close()
    if progress:
        progress(n, n)
    return pages, pw, n


NUM_WHITELIST = "0123456789.,DRC"


def _clean_strip(a):
    import numpy as np
    import cv2
    a = cv2.resize(a, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    a = cv2.medianBlur(a, 5)
    _, b = cv2.threshold(a, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    inv = 255 - b
    n, lab, stats, _ = cv2.connectedComponentsWithStats(inv, 8)
    keep = np.zeros_like(inv)
    for k in range(1, n):
        if stats[k, cv2.CC_STAT_AREA] >= 25:        # drop paper-texture specks
            keep[lab == k] = 255
    return 255 - keep


def _segments(b):
    import numpy as np
    ink = (b < 128).astype("uint8").sum(0)
    xs = np.where(ink > 0)[0]
    if len(xs) == 0:
        return []
    gap = b.shape[0] * 0.9
    segs, start, prev = [], xs[0], xs[0]
    for x in xs[1:]:
        if x - prev > gap:
            segs.append((start, prev))
            start = x
        prev = x
    segs.append((start, prev))
    return segs


def reread_strip(img, box):
    """Read only the figures inside box (x0, y0, x1, y1) of a page image, one figure at a time,
    after removing photo noise. Returns [(text, x0, x1, conf)] in page coordinates."""
    import numpy as np
    import cv2
    from PIL import Image
    x0, y0, x1, y1 = [int(v) for v in box]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(img.width, x1), min(img.height, y1)
    if x1 - x0 < 10 or y1 - y0 < 5:
        return []
    b = _clean_strip(np.asarray(img.crop((x0, y0, x1, y1))))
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
            out.append((txt, x0 + sx0 / 2.0, x0 + sx1 / 2.0, min(confs) if confs else 0.0))
    return out
