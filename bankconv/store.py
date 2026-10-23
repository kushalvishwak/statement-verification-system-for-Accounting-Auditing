"""Office data kept in ONE shared folder (client list, remembered PDF passwords, log, settings).

Passwords are encrypted with a key made from the office code that the CA sets once.
The key is kept only on each office PC, never in the shared folder, so a copy of the
shared folder alone cannot reveal any password. Nothing here ever goes online.
"""
import base64
import csv
import hashlib
import hmac
import json
import os
import re
import socket
import time
from datetime import datetime

APP_NAME = "BankStatementTool"
LOCAL_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_NAME)
LOCAL_CFG = os.path.join(LOCAL_DIR, "this_pc.json")


class StoreError(Exception):
    pass


def _read_json(path, default):
    """Missing file -> default. A file that exists but cannot be read (another PC is saving it,
    network hiccup) is retried; it is never silently treated as empty, so no data is overwritten."""
    if not os.path.exists(path):
        return default
    last = None
    for _ in range(10):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except Exception as e:
            last = e
            time.sleep(0.3)
    raise StoreError("Could not read %s (%s). Check that the shared folder is reachable and try again."
                     % (os.path.basename(path), last))


def _write_json(path, data):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, ensure_ascii=False)
    last = None
    for _ in range(10):
        try:
            os.replace(tmp, path)
            return
        except OSError as e:          # the file is open on another PC for a moment
            last = e
            time.sleep(0.3)
    try:
        os.remove(tmp)
    except OSError:
        pass
    raise StoreError("Could not save %s (%s)." % (os.path.basename(path), last))


def _program_dir():
    import sys
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


LINK_FILE = "office_link.json"      # written next to the program after the first setup


# ------------------------------------------------------------------ small cipher (stdlib only)
def _keystream(key, nonce, n):
    out, ctr = b"", 0
    while len(out) < n:
        out += hmac.new(key, nonce + ctr.to_bytes(8, "big"), hashlib.sha256).digest()
        ctr += 1
    return out[:n]


def encrypt(key, text):
    nonce = os.urandom(16)
    data = text.encode("utf-8")
    ct = bytes(a ^ b for a, b in zip(data, _keystream(key[:32], nonce, len(data))))
    tag = hmac.new(key[32:], nonce + ct, hashlib.sha256).digest()
    return base64.b64encode(nonce + tag + ct).decode("ascii")


def decrypt(key, blob):
    raw = base64.b64decode(blob)
    nonce, tag, ct = raw[:16], raw[16:48], raw[48:]
    if not hmac.compare_digest(tag, hmac.new(key[32:], nonce + ct, hashlib.sha256).digest()):
        raise ValueError("wrong office code or damaged data")
    return bytes(a ^ b for a, b in zip(ct, _keystream(key[:32], nonce, len(ct)))).decode("utf-8")


def derive_key(office_code, salt):
    return hashlib.pbkdf2_hmac("sha256", office_code.encode("utf-8"), salt, 200000, dklen=64)


# ------------------------------------------------------------------ store
class Store(object):
    def __init__(self):
        os.makedirs(LOCAL_DIR, exist_ok=True)
        try:
            self.local = _read_json(LOCAL_CFG, {})
        except StoreError:
            self.local = {}
        if not self.local.get("key"):
            # program folder copied from the first PC: it carries the office link, so no setup is needed
            try:
                link = _read_json(os.path.join(_program_dir(), LINK_FILE), {})
            except StoreError:
                link = {}
            if link.get("shared_folder") and link.get("key"):
                self.local.update({"shared_folder": link["shared_folder"], "key": link["key"]})
                try:
                    _write_json(LOCAL_CFG, self.local)
                except StoreError:
                    pass
        self.folder = self.local.get("shared_folder", "")
        self.key = base64.b64decode(self.local["key"]) if self.local.get("key") else None

    # ---- setup
    @property
    def ready(self):
        return bool(self.folder and os.path.isdir(self.folder) and self.key)

    def setup(self, folder, office_code):
        """First PC creates the office code; later PCs must type the same code."""
        os.makedirs(folder, exist_ok=True)
        meta_path = os.path.join(folder, "office.json")
        meta = _read_json(meta_path, None)
        if meta is None:
            salt = os.urandom(16)
            key = derive_key(office_code, salt)
            meta = {"salt": base64.b64encode(salt).decode(), "check": encrypt(key, "MAARG-OK"),
                    "created": datetime.now().isoformat(timespec="seconds")}
            _write_json(meta_path, meta)
        else:
            key = derive_key(office_code, base64.b64decode(meta["salt"]))
            try:
                if decrypt(key, meta["check"]) != "MAARG-OK":
                    raise ValueError
            except Exception:
                raise ValueError("This office code does not match the one set on the first computer.")
        self.folder, self.key = folder, key
        self.local.update({"shared_folder": folder, "key": base64.b64encode(key).decode()})
        _write_json(LOCAL_CFG, self.local)
        try:      # so that the program folder can simply be copied to the other PCs
            _write_json(os.path.join(_program_dir(), LINK_FILE),
                        {"shared_folder": folder, "key": self.local["key"]})
        except (StoreError, OSError):
            pass
        for name, default in (("clients.json", []), ("passwords.json", {}), ("settings.json", {})):
            p = os.path.join(folder, name)
            if not os.path.exists(p):
                _write_json(p, default)

    def path(self, name):
        return os.path.join(self.folder, name)

    # ---- this PC
    def get_local(self, k, default=None):
        return self.local.get(k, default)

    def set_local(self, k, v):
        self.local[k] = v
        _write_json(LOCAL_CFG, self.local)

    # ---- clients
    def clients(self):
        return sorted(_read_json(self.path("clients.json"), []), key=lambda c: c.get("name", "").lower())

    def client(self, name):
        for c in self.clients():
            if c.get("name") == name:
                return c
        return None

    def save_client(self, data, old_name=None):
        """Add or update a client. When the name is changed, the old entry and its remembered
        passwords move to the new name."""
        cl = _read_json(self.path("clients.json"), [])
        drop = {data["name"]} | ({old_name} if old_name else set())
        cl = [c for c in cl if c.get("name") not in drop] + [data]
        _write_json(self.path("clients.json"), cl)
        if old_name and old_name != data["name"]:
            pw = _read_json(self.path("passwords.json"), {})
            if old_name in pw:
                pw.setdefault(data["name"], [])
                pw[data["name"]] += [b for b in pw.pop(old_name) if b not in pw[data["name"]]]
                _write_json(self.path("passwords.json"), pw)

    def update_client_account(self, name, acct, **kw):
        c = self.client(name)
        if not c:
            return
        acc = c.setdefault("accounts", {})
        acc.setdefault(acct or "?", {}).update(kw)
        self.save_client(c)

    # ---- passwords
    def passwords(self, client_name):
        data = _read_json(self.path("passwords.json"), {})
        out = []
        for blob in data.get(client_name, []):
            try:
                out.append(decrypt(self.key, blob))
            except Exception:
                pass
        return out

    def remember_password(self, client_name, pw):
        if not pw:
            return
        data = _read_json(self.path("passwords.json"), {})
        have = self.passwords(client_name)
        if pw in have:
            return
        data.setdefault(client_name, []).append(encrypt(self.key, pw))
        _write_json(self.path("passwords.json"), data)

    # ---- settings shared by all PCs
    def settings(self):
        return _read_json(self.path("settings.json"), {})

    def save_settings(self, s):
        _write_json(self.path("settings.json"), s)

    # ---- log
    def log(self, **row):
        p = self.path("conversion_log.csv")
        cols = ["when", "computer", "staff", "client", "bank", "account", "period", "files", "rows",
                "edited_rows", "result", "output"]
        new = not os.path.exists(p)
        row.setdefault("when", datetime.now().strftime("%d-%m-%Y %H:%M:%S"))
        row.setdefault("computer", socket.gethostname())
        for _ in range(5):       # another PC may be writing at the same moment
            try:
                with open(p, "a", newline="", encoding="utf-8-sig") as fh:
                    w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
                    if new:
                        w.writeheader()
                    w.writerow(row)
                return
            except (PermissionError, OSError):
                time.sleep(0.5)
        # the shared log is open in Excel on some PC: keep the line on this PC so nothing is lost
        try:
            p2 = os.path.join(LOCAL_DIR, "conversion_log_pending.csv")
            new2 = not os.path.exists(p2)
            with open(p2, "a", newline="", encoding="utf-8-sig") as fh:
                w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
                if new2:
                    w.writeheader()
                w.writerow(row)
        except OSError:
            pass


# ------------------------------------------------------------------ password guesses
def password_guesses(client):
    """Common bank PDF password patterns built from the client's details."""
    if not client:
        return []
    name = re.sub(r"[^A-Za-z]", "", (client.get("name") or "").replace("M/S", "").replace("M/s", ""))
    words = [w for w in re.split(r"\s+", re.sub(r"[^A-Za-z ]", " ", client.get("name") or "")) if w and w.upper() not in ("M", "S", "MS", "MR", "MRS", "SHRI", "SMT")]
    pan = (client.get("pan") or "").strip()
    mob = re.sub(r"\D", "", client.get("mobile") or "")
    cust = (client.get("customer_id") or "").strip()
    dob = (client.get("dob") or "").strip()      # DD-MM-YYYY
    accts = list((client.get("accounts") or {}).keys()) + [a for a in (client.get("account_nos") or "").replace(",", " ").split()]
    d = re.findall(r"\d+", dob)
    g = []
    if pan:
        g += [pan.upper(), pan.lower()]
    if mob:
        g += [mob, mob[-4:], mob[-5:], mob[-6:]]
    if cust:
        g += [cust]
    for a in accts:
        a = re.sub(r"\D", "", a)
        if a:
            g += [a, a[-4:], a[-5:], a[-6:]]
    dates = []
    if len(d) == 3 and len(d[2]) == 4:
        dd, mm, yy = d[0].zfill(2), d[1].zfill(2), d[2]
        dates = [dd + mm + yy, dd + mm + yy[2:], dd + mm, yy + mm + dd, dd + "-" + mm + "-" + yy,
                 dd + "/" + mm + "/" + yy, yy]
        g += dates
    firsts = set()
    for src in [name] + words[:1]:
        if len(src) >= 4:
            firsts.add(src[:4])
    for f4 in firsts:
        for case in (f4.upper(), f4.lower(), f4.capitalize()):
            for tail in [x for x in (dates[2] if dates else None, dates[1] if dates else None,
                                      dates[0] if dates else None, dates[6] if dates else None,
                                      mob[-4:] if mob else None, mob[-5:] if mob else None) if x]:
                g.append(case + tail)
    if mob and dates:
        g += [mob[-5:] + dates[1], mob[-4:] + dates[2], dates[1] + mob[-5:]]
    if pan and dates:
        g += [pan.upper() + dates[2], pan.lower() + dates[2]]
    seen, out = set(), []
    for x in g:
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out
