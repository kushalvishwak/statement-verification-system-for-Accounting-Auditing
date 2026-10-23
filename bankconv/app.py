"""Bank Statement PDF -> Excel   (M A A R G & Associates)

Staff screen. Everything runs on this computer; no internet is used.
"""
import os
import queue
import re
import sys
import threading
import traceback
from datetime import datetime, date

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

from . import banks
from .enrich import GROUPS, enrich, similar_parties
from .excel_out import period_view, write_workbook
from .extract import PdfLocked
from .statement import (AMBER, RED, edit_row, fmt_amt, fmt_bal, merge, read_statement, set_opening, verify,
                        insert_row, delete_row, group_files)
from .store import Store, StoreError, password_guesses
from .tally_out import write_tally_xml

APP_TITLE = "Bank Statement to Excel  -  M A A R G & Associates"
FONT = ("Segoe UI", 10)
BIG = ("Segoe UI", 12, "bold")
COLORS = {"ok": "#E2EFDA", AMBER: "#FFF2CC", RED: "#F8CBAD"}


def parse_ddmmyyyy(s):
    s = (s or "").strip()
    if not s:
        return None
    m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s)
    if not m:
        raise ValueError("Please type the date as DD-MM-YYYY (for example 01-04-2026)")
    return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))


def ddmmyyyy(d):
    return d.strftime("%d-%m-%Y") if d else ""


def open_file(path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)
        elif sys.platform == "darwin":
            os.system('open "%s"' % path)
        else:
            os.system('xdg-open "%s" >/dev/null 2>&1 &' % path)
    except Exception:
        pass


# ===================================================================== dialogs
class Form(tk.Toplevel):
    """Small modal form: fields = [(key, label, default, kind)] kind: text/password/choice:<a|b>"""

    def __init__(self, parent, title, fields, note=None):
        tk.Toplevel.__init__(self, parent)
        self.title(title)
        self.transient(parent)
        self.resizable(False, False)
        self.result = None
        self.vars = {}
        f = ttk.Frame(self, padding=14)
        f.pack(fill="both", expand=True)
        r = 0
        if note:
            ttk.Label(f, text=note, wraplength=460, foreground="#444").grid(row=r, column=0, columnspan=2, sticky="w", pady=(0, 8))
            r += 1
        first = None
        for key, label, default, kind in fields:
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=3, padx=(0, 10))
            v = tk.StringVar(value=default or "")
            if kind.startswith("choice:"):
                w = ttk.Combobox(f, textvariable=v, values=kind[7:].split("|"), width=40)
            else:
                w = ttk.Entry(f, textvariable=v, width=43, show="*" if kind == "password" else "")
            w.grid(row=r, column=1, sticky="we", pady=3)
            first = first or w
            self.vars[key] = v
            r += 1
        b = ttk.Frame(f)
        b.grid(row=r, column=0, columnspan=2, sticky="e", pady=(10, 0))
        ttk.Button(b, text="OK", command=self.ok).pack(side="right", padx=4)
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="right")
        self.bind("<Return>", lambda e: self.ok())
        self.bind("<Escape>", lambda e: self.destroy())
        if first:
            first.focus_set()
        center_on(self, parent)
        self.grab_set()
        self.wait_window(self)

    def ok(self):
        self.result = dict((k, v.get().strip()) for k, v in self.vars.items())
        self.destroy()


def center_on(win, parent):
    """Open a dialog in the middle of its parent window (not in a corner of the screen)."""
    try:
        win.update_idletasks()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        x = max(0, px + (pw - w) // 2)
        y = max(0, py + (ph - h) // 3)
        win.geometry("+%d+%d" % (x, y))
    except tk.TclError:
        pass


def ask_setup(root, store):
    messagebox.showinfo(APP_TITLE, "First-time setup on this computer.\n\n"
                        "1. Choose the SHARED office folder (the same folder on every computer, e.g. on the main PC).\n"
                        "2. Type the office code. On the first computer you choose it; on other computers type the same code.",
                        parent=root)
    while True:
        folder = filedialog.askdirectory(parent=root, title="Choose the shared office folder")
        if not folder:
            return False
        f = Form(root, "Office code", [("code", "Office code", "", "password"), ("code2", "Type it again", "", "password")],
                 note="The office code protects the remembered PDF passwords. Keep it with the CA. "
                      "It is asked only once on each computer.")
        if not f.result:
            return False
        if not f.result["code"] or f.result["code"] != f.result["code2"]:
            messagebox.showerror(APP_TITLE, "The two codes are empty or do not match. Please try again.", parent=root)
            continue
        try:
            store.setup(folder, f.result["code"])
            messagebox.showinfo(APP_TITLE, "Setup done.\n\nTo set up the other computers, copy this whole program "
                                "folder to them - they will open directly, without these questions.", parent=root)
            return True
        except (ValueError, StoreError, OSError) as e:
            messagebox.showerror(APP_TITLE, str(e), parent=root)


# ===================================================================== main window
class App(tk.Tk):
    def __init__(self):
        tk.Tk.__init__(self)
        self.title(APP_TITLE)
        sh = self.winfo_screenheight()
        self.geometry("880x%d" % min(620, sh - 80))
        self.minsize(760, min(520, sh - 100))
        self.option_add("*Font", FONT)
        style = ttk.Style(self)
        try:
            style.theme_use("vista" if sys.platform.startswith("win") else "clam")
        except tk.TclError:
            pass
        style.configure("Big.TButton", font=BIG, padding=8)
        style.configure("Treeview", rowheight=22)
        # Windows Tk 8.6.9 ignores row colours in tables unless this default map is removed
        def fixed_map(option):
            return [elm for elm in style.map("Treeview", query_opt=option) if elm[:2] != ("!disabled", "!selected")]
        try:
            style.map("Treeview", foreground=fixed_map("foreground"), background=fixed_map("background"))
        except tk.TclError:
            pass
        self.ok = False
        self.store = Store()
        if not self.store.ready and not ask_setup(self, self.store):
            self.destroy()
            return
        self.ok = True
        self.files = []
        self.q = queue.Queue()
        self.build()
        self.after(200, self.poll)

    # ---------------------------------------------------------------- layout
    def build(self):
        top = ttk.Frame(self, padding=14)
        top.pack(fill="both", expand=True)
        ttk.Label(top, text="Bank statement PDF  ->  checked Excel", font=("Segoe UI", 15, "bold")).grid(
            row=0, column=0, columnspan=4, sticky="w")
        ttk.Label(top, text="Works offline. Statements never leave this office.", foreground="#2E7D32").grid(
            row=1, column=0, columnspan=4, sticky="w", pady=(0, 12))

        ttk.Label(top, text="1. Your name").grid(row=2, column=0, sticky="w")
        self.staff = tk.StringVar(value=self.store.get_local("staff", ""))
        try:
            staff_list = self.store.settings().get("staff", [])
        except StoreError:
            staff_list = []
        self.staff_cb = ttk.Combobox(top, textvariable=self.staff, values=staff_list, width=30)
        self.staff_cb.grid(row=2, column=1, sticky="w", pady=4)

        ttk.Label(top, text="2. Client").grid(row=3, column=0, sticky="w")
        self.client = tk.StringVar()
        self.client_cb = ttk.Combobox(top, textvariable=self.client, width=45)
        self.client_cb.grid(row=3, column=1, sticky="w", pady=4)
        self.client_cb.bind("<KeyRelease>", self.filter_clients)
        self.refresh_clients()
        bf = ttk.Frame(top)
        bf.grid(row=3, column=2, columnspan=2, sticky="w")
        ttk.Button(bf, text="New client", command=self.new_client).pack(side="left", padx=4)
        ttk.Button(bf, text="Edit client", command=self.edit_client).pack(side="left")

        ttk.Label(top, text="3. PDF files").grid(row=4, column=0, sticky="nw", pady=(8, 0))
        lf = ttk.Frame(top)
        lf.grid(row=4, column=1, columnspan=3, sticky="nsew", pady=(8, 0))
        self.lb = tk.Listbox(lf, height=9, selectmode="extended")
        self.lb.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(lf, command=self.lb.yview)
        sb.pack(side="left", fill="y")
        self.lb.config(yscrollcommand=sb.set)
        bf2 = ttk.Frame(lf)
        bf2.pack(side="left", fill="y", padx=6)
        ttk.Button(bf2, text="Add PDF files...", command=self.add_files).pack(fill="x", pady=2)
        ttk.Button(bf2, text="Remove selected", command=self.remove_files).pack(fill="x", pady=2)
        ttk.Button(bf2, text="Clear list", command=self.clear_files).pack(fill="x", pady=2)
        ttk.Label(bf2, text="Several months or\nseveral accounts can\nbe added together.", foreground="#555").pack(pady=8)

        ttk.Label(top, text="4. Period").grid(row=5, column=0, sticky="w", pady=(10, 0))
        pf = ttk.Frame(top)
        pf.grid(row=5, column=1, columnspan=3, sticky="w", pady=(10, 0))
        self.p_from, self.p_to = tk.StringVar(), tk.StringVar()
        ttk.Label(pf, text="From").pack(side="left")
        ttk.Entry(pf, textvariable=self.p_from, width=12).pack(side="left", padx=4)
        ttk.Label(pf, text="To").pack(side="left")
        ttk.Entry(pf, textvariable=self.p_to, width=12).pack(side="left", padx=4)
        ttk.Label(pf, text="DD-MM-YYYY.  Leave blank to keep the statement's own period.", foreground="#555").pack(side="left", padx=8)
        fy = ttk.Frame(top)
        fy.grid(row=6, column=1, columnspan=3, sticky="w")
        for label, fn in (("FY 2025-26", lambda: self.set_fy(2025)), ("FY 2026-27", lambda: self.set_fy(2026)),
                          ("Clear", lambda: (self.p_from.set(""), self.p_to.set("")))):
            ttk.Button(fy, text=label, command=fn).pack(side="left", padx=2, pady=2)

        self.go = ttk.Button(top, text="Read and check statements", style="Big.TButton", command=self.start)
        self.go.grid(row=7, column=0, columnspan=4, pady=16)
        self.pb = ttk.Progressbar(top, mode="determinate", length=500)
        self.pb.grid(row=8, column=0, columnspan=4)
        self.status = tk.StringVar(value="")
        ttk.Label(top, textvariable=self.status, foreground="#1F4E78").grid(row=9, column=0, columnspan=4, pady=4)
        menu = tk.Menu(self)
        m = tk.Menu(menu, tearoff=0)
        m.add_command(label="Staff names...", command=self.edit_staff)
        m.add_command(label="Tally ledger names for groups...", command=self.edit_ledgers)
        m.add_command(label="Open conversion log", command=lambda: open_file(self.store.path("conversion_log.csv")))
        m.add_command(label="Shared folder: change...", command=lambda: ask_setup(self, self.store))
        menu.add_cascade(label="Settings", menu=m)
        self.config(menu=menu)
        top.columnconfigure(1, weight=1)
        top.rowconfigure(4, weight=1)

    def set_fy(self, y):
        self.p_from.set("01-04-%d" % y)
        self.p_to.set("31-03-%d" % (y + 1))

    # ---------------------------------------------------------------- clients
    def refresh_clients(self):
        try:
            self.all_clients = [c["name"] for c in self.store.clients()]
        except StoreError as e:
            self.all_clients = []
            messagebox.showerror(APP_TITLE, str(e), parent=self)
        self.client_cb["values"] = self.all_clients

    def filter_clients(self, _e=None):
        t = self.client.get().lower()
        self.client_cb["values"] = [c for c in self.all_clients if t in c.lower()] or self.all_clients

    def client_form(self, c):
        fields = [("name", "Client name *", c.get("name", ""), "text"),
                  ("pan", "PAN (optional)", c.get("pan", ""), "text"),
                  ("dob", "Date of birth / incorporation DD-MM-YYYY (optional)", c.get("dob", ""), "text"),
                  ("mobile", "Mobile (optional)", c.get("mobile", ""), "text"),
                  ("customer_id", "Bank customer ID (optional)", c.get("customer_id", ""), "text"),
                  ("account_nos", "Account numbers (optional, comma separated)", c.get("account_nos", ""), "text")]
        f = Form(self, "Client", fields, note="Only the name is needed. The other details are used only to open "
                                              "password-protected PDFs automatically.")
        return f.result

    def new_client(self):
        r = self.client_form({"name": self.client.get().strip()})
        if r and r["name"]:
            if r["dob"]:
                try:
                    parse_ddmmyyyy(r["dob"])
                except ValueError as e:
                    messagebox.showerror(APP_TITLE, str(e))
                    return
            try:
                old = self.store.client(r["name"]) or {}
                old.update(r)
                self.store.save_client(old)
            except StoreError as e:
                messagebox.showerror(APP_TITLE, str(e), parent=self)
                return
            self.refresh_clients()
            self.client.set(r["name"])

    def edit_client(self):
        c = self.store.client(self.client.get())
        if not c:
            messagebox.showinfo(APP_TITLE, "Pick a client from the list first.")
            return
        old_name = c["name"]
        r = self.client_form(c)
        if r and r["name"]:
            if r["dob"]:
                try:
                    parse_ddmmyyyy(r["dob"])
                except ValueError as e:
                    messagebox.showerror(APP_TITLE, str(e), parent=self)
                    return
            if r["name"] != old_name and self.store.client(r["name"]):
                messagebox.showerror(APP_TITLE, "A client named '%s' already exists." % r["name"], parent=self)
                return
            c.update(r)
            try:
                self.store.save_client(c, old_name=old_name)
            except StoreError as e:
                messagebox.showerror(APP_TITLE, str(e), parent=self)
                return
            self.refresh_clients()
            self.client.set(r["name"])

    # ---------------------------------------------------------------- settings
    def edit_staff(self):
        s = self.store.settings()
        v = simpledialog.askstring(APP_TITLE, "Staff names, separated by commas:", initialvalue=", ".join(s.get("staff", [])), parent=self)
        if v is not None:
            s["staff"] = [x.strip() for x in v.split(",") if x.strip()]
            self.store.save_settings(s)
            self.staff_cb["values"] = s["staff"]

    def edit_ledgers(self):
        from .tally_out import DEFAULT_LEDGERS, SUSPENSE
        s = self.store.settings()
        mp = s.get("ledgers", {})
        fields = [(g, g, mp.get(g, DEFAULT_LEDGERS.get(g, SUSPENSE)), "text") for g in GROUPS]
        f = Form(self, "Tally ledger for each group", fields,
                 note="Type the Tally ledger name exactly as in Tally. Entries without a ledger go to 'Suspense A/c'.")
        if f.result:
            s["ledgers"] = f.result
            self.store.save_settings(s)

    # ---------------------------------------------------------------- files
    def add_files(self):
        fs = filedialog.askopenfilenames(parent=self, title="Choose bank statement PDF files",
                                         filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")])
        for f in fs:
            if f not in self.files:
                self.files.append(f)
                self.lb.insert("end", os.path.basename(f))

    def remove_files(self):
        for i in reversed(self.lb.curselection()):
            self.lb.delete(i)
            del self.files[i]

    def clear_files(self):
        self.lb.delete(0, "end")
        self.files = []

    # ---------------------------------------------------------------- reading
    def start(self):
        if not self.staff.get().strip():
            messagebox.showinfo(APP_TITLE, "Please select your name first.")
            return
        if not self.client.get().strip():
            messagebox.showinfo(APP_TITLE, "Please select the client (or click 'New client').")
            return
        if not self.store.client(self.client.get()):
            if messagebox.askyesno(APP_TITLE, "'%s' is a new client. Add it to the client list?" % self.client.get()):
                self.store.save_client({"name": self.client.get().strip()})
                self.refresh_clients()
            else:
                return
        if not self.files:
            messagebox.showinfo(APP_TITLE, "Please add the PDF file(s).")
            return
        try:
            self.period = (parse_ddmmyyyy(self.p_from.get()), parse_ddmmyyyy(self.p_to.get()))
        except ValueError as e:
            messagebox.showerror(APP_TITLE, str(e))
            return
        self.store.set_local("staff", self.staff.get().strip())
        self.go.config(state="disabled")
        self.pw_answer = queue.Queue()
        threading.Thread(target=self.worker, args=(list(self.files), self.client.get()), daemon=True).start()

    def worker(self, files, client_name):
        try:
            client = self.store.client(client_name) or {"name": client_name}
            guesses = self.store.passwords(client_name) + password_guesses(client)
            results, problems = [], []
            for n, path in enumerate(files):
                name = os.path.basename(path)
                extra = []
                while True:
                    try:
                        def prog(i, tot, n=n, name=name):
                            self.q.put(("progress", (n + i / float(max(tot, 1))) / len(files) * 100,
                                        "Reading %s  (page %d of %d)" % (name, min(i + 1, tot), tot)))
                        st = read_statement(path, guesses + extra, prog)
                        if st.password:
                            try:
                                self.store.remember_password(client_name, st.password)
                            except StoreError:
                                pass
                        results.append(st)
                        break
                    except PdfLocked:
                        self.q.put(("ask_pw", name))
                        pw = self.pw_answer.get()
                        if not pw:
                            problems.append("%s - skipped (password not given)" % name)
                            break
                        extra = [pw]
                    except Exception as e:
                        problems.append("%s - could not be read: %s" % (name, e))
                        break
            self.q.put(("done", results, problems))
        except Exception:
            self.q.put(("error", traceback.format_exc()))

    def poll(self):
        try:
            while True:
                kind, *rest = self.q.get_nowait()
                if kind == "progress":
                    self.pb["value"] = rest[0]
                    self.status.set(rest[1])
                elif kind == "ask_pw":
                    pw = simpledialog.askstring(APP_TITLE, "%s is password protected.\nType the password once - it will be "
                                                "remembered for this client:" % rest[0], show="*", parent=self)
                    self.pw_answer.put(pw or "")
                elif kind == "msg":
                    self.status.set(rest[0])
                elif kind == "error":
                    self.go.config(state="normal")
                    messagebox.showerror(APP_TITLE, "Something went wrong while reading:\n\n" + rest[0][-1500:])
                elif kind == "done":
                    self.go.config(state="normal")
                    self.pb["value"] = 100
                    if rest[1]:
                        messagebox.showwarning(APP_TITLE, "Some files were not read:\n\n" + "\n".join(rest[1]), parent=self)
                    self.finish(rest[0])
        except queue.Empty:
            pass
        self.after(150, self.poll)

    def finish(self, statements):
        if not statements:
            self.status.set("Nothing was read.")
            return
        merged = []
        for sts in group_files(statements):
            m = merge(sts)
            enrich(m)
            merged.append(m)
        self.status.set("Read %d file(s), %d account(s). Review the rows, then export." % (len(statements), len(merged)))
        Review(self, merged, self.client.get(), self.staff.get(), self.period)


# ===================================================================== review window
class Review(tk.Toplevel):
    def __init__(self, app, statements, client, staff, period):
        tk.Toplevel.__init__(self, app)
        self.app, self.sts, self.client, self.staff, self.period = app, statements, client, staff, period
        self.title("Review  -  %s" % client)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry("%dx%d+0+0" % (min(1360, sw - 20), min(820, sh - 80)))
        try:
            self.state("zoomed")
        except tk.TclError:
            pass
        # export bar is placed FIRST at the bottom so it is always visible, even on small / old screens
        self.build_export()
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(side="top", fill="both", expand=True, padx=6, pady=6)
        self.pages = []
        for st in statements:
            p = AccountTab(self.tabs, self, st)
            self.tabs.add(p, text="%s  %s" % (st.bank.name, st.facts.get("account_no", "")[-6:]))
            self.pages.append(p)
        self.refresh_export()

    def build_export(self):
        f = ttk.LabelFrame(self, text="Export", padding=6)
        f.pack(side="bottom", fill="x", padx=6, pady=(0, 6))
        self.export_btn = ttk.Button(f, text="Export to Excel", style="Big.TButton", command=self.export)
        self.export_btn.pack(side="right", padx=6, pady=2)
        left = ttk.Frame(f)
        left.pack(side="left", fill="x", expand=True)
        row1 = ttk.Frame(left)
        row1.pack(fill="x")
        row2 = ttk.Frame(left)
        row2.pack(fill="x", pady=(4, 0))
        self.mode = tk.StringVar(value="sheets")
        if len(self.sts) > 1:
            for v, t in (("sheets", "One file, sheet per account"), ("combined", "One file, one sheet"),
                         ("separate", "Separate files")):
                ttk.Radiobutton(row1, text=t, value=v, variable=self.mode).pack(side="left", padx=4)
        self.tally = tk.BooleanVar(value=False)
        ttk.Checkbutton(row1, text="Also make Tally XML", variable=self.tally).pack(side="left", padx=8)
        self.ex_status = tk.StringVar()
        ttk.Label(row1, textvariable=self.ex_status, foreground="#B00020").pack(side="left", padx=8)
        ttk.Label(row2, text="Save in:").pack(side="left")
        default = self.app.store.get_local("out_dir") or os.path.join(os.path.expanduser("~"), "Documents", "Bank statements")
        self.out_dir = tk.StringVar(value=default)
        ttk.Entry(row2, textvariable=self.out_dir, width=45).pack(side="left", padx=4, fill="x", expand=True)
        ttk.Button(row2, text="Change...", command=lambda: self.out_dir.set(
            filedialog.askdirectory(parent=self) or self.out_dir.get())).pack(side="left", padx=4)

    def refresh_export(self):
        if not hasattr(self, "export_btn"):
            return
        reds = sum(1 for st in self.sts if st.has_red())
        if reds:
            self.export_btn.config(state="disabled")
            self.ex_status.set("Fix the RED rows first (%d account(s) not clear)" % reds)
        else:
            self.export_btn.config(state="normal")
            self.ex_status.set("")

    def export(self):
        out = self.out_dir.get().strip()
        try:
            os.makedirs(out, exist_ok=True)
        except Exception as e:
            messagebox.showerror(APP_TITLE, "Cannot use this folder: %s" % e, parent=self)
            return
        self.app.store.set_local("out_dir", out)
        frm, to = self.period
        views = [period_view(st, frm, to) for st in self.sts]
        empty = [v for v in views if not v.txns]
        if empty:
            if len(empty) == len(views):
                messagebox.showerror(APP_TITLE, "No rows fall in the selected period. Change the period on the main "
                                     "screen and read the statements again.", parent=self)
                return
            if not messagebox.askyesno(APP_TITLE, "%d account(s) have no rows in the selected period and will be empty "
                                       "in the Excel. Continue?" % len(empty), parent=self):
                return
        ptext = ("%s to %s" % (ddmmyyyy(frm) or "start", ddmmyyyy(to) or "end")) if (frm or to) else "As in statement"
        meta = {"client": self.client, "user": self.staff, "period_text": ptext}
        safe = re.sub(r'[\\/:*?"<>|]+', "-", self.client).strip()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        made = []
        if self.mode.get() == "separate" and len(views) > 1:
            groups = [[v] for v in views]
        else:
            groups = [views]
        for g in groups:
            label = "-".join("%s %s" % (v.st.bank.key.upper(), (v.st.facts.get("account_no") or "")[-4:]) for v in g)
            path = os.path.join(out, "%s - %s - %s.xlsx" % (safe, label, stamp))
            try:
                write_workbook(path, g, meta, combined=(self.mode.get() == "combined"))
            except PermissionError:
                messagebox.showerror(APP_TITLE, "Cannot save the Excel file (it may be open in Excel, or the folder is "
                                     "read-only). Close it / choose another folder and export again.", parent=self)
                return
            except OSError as e:
                messagebox.showerror(APP_TITLE, "Cannot save the Excel file: %s" % e, parent=self)
                return
            made.append(path)
        if self.tally.get():
            try:
                s = self.app.store.settings()
            except StoreError:
                s = {}
            for v in views:
                c = self.app.store.client(self.client) or {}
                acct = v.st.facts.get("account_no") or "?"
                saved = (c.get("accounts") or {}).get(acct, {})
                f = Form(self, "Tally details for %s %s" % (v.st.bank.name, acct),
                         [("company", "Tally company name (exact)", saved.get("company", c.get("tally_company", self.client)), "text"),
                          ("ledger", "Bank ledger name in Tally (exact)", saved.get("bank_ledger", v.st.bank.name), "text")])
                if not f.result:
                    continue
                try:
                    self.app.store.update_client_account(self.client, acct, company=f.result["company"],
                                                         bank_ledger=f.result["ledger"], bank=v.st.bank.name)
                except StoreError:
                    pass
                xp = os.path.join(out, "%s - %s %s - Tally - %s.xml" % (safe, v.st.bank.key.upper(), acct[-4:], stamp))
                try:
                    write_tally_xml(xp, v.txns, f.result["company"], f.result["ledger"], s.get("ledgers", {}))
                    made.append(xp)
                except OSError as e:
                    messagebox.showerror(APP_TITLE, "Cannot save the Tally file: %s" % e, parent=self)
        for v in views:
            st = v.st
            self.app.store.log(staff=self.staff, client=self.client, bank=st.bank.name, account=st.facts.get("account_no", ""),
                               period=ptext, files="; ".join(os.path.basename(f) for f in (st.files or [st.file])),
                               rows=len(v.txns),
                               edited_rows=sum(1 for t in st.txns if any(m.startswith(("Edited", "Added")) for _, m in t.issues)),
                               result="all rows tie" if not st.has_red() else "not clear", output="; ".join(made))
        messagebox.showinfo(APP_TITLE, "Done. Saved:\n\n" + "\n".join(os.path.basename(m) for m in made), parent=self)
        open_file(made[0])


class ScrollFrame(ttk.Frame):
    """A panel that scrolls when the screen is too small to show everything."""

    def __init__(self, parent, **kw):
        ttk.Frame.__init__(self, parent)
        self.cv = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.cv.yview)
        self.inner = ttk.Frame(self.cv, **kw)
        self.inner.bind("<Configure>", lambda e: self.cv.configure(scrollregion=self.cv.bbox("all")))
        self._win = self.cv.create_window((0, 0), window=self.inner, anchor="nw")
        self.cv.bind("<Configure>", lambda e: self.cv.itemconfigure(self._win, width=e.width))
        self.cv.configure(yscrollcommand=sb.set)
        self.cv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        for w in (self.cv, self.inner):
            w.bind("<Enter>", lambda e: self.cv.bind_all("<MouseWheel>", self._wheel))
            w.bind("<Leave>", lambda e: self.cv.unbind_all("<MouseWheel>"))

    def _wheel(self, e):
        self.cv.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")


class AccountTab(ttk.Frame):
    COLS = ("date", "narr", "dr", "cr", "bal", "party", "group", "status")

    def __init__(self, nb, review, st):
        ttk.Frame.__init__(self, nb, padding=6)
        self.review, self.st = review, st
        self.sel = None
        self._page_cache = {}
        self.head = tk.StringVar()
        small = self.winfo_screenheight() < 850
        ttk.Label(self, textvariable=self.head, font=BIG, wraplength=self.winfo_screenwidth() - 60).pack(anchor="w")
        head = ttk.Frame(self)
        head.pack(fill="x", pady=(4, 0))
        ttk.Button(head, text="Merge similar party names", command=self.merge_parties).pack(side="right", padx=4)
        ttk.Button(head, text="Change opening balance", command=self.change_opening).pack(side="right", padx=4)
        ttk.Button(head, text="Next row to check  >", command=self.next_problem).pack(side="left", padx=(0, 10))
        self.only = tk.BooleanVar(value=False)
        ttk.Checkbutton(head, text="Show only rows needing attention", variable=self.only, command=self.fill).pack(side="left")
        lg = ttk.Frame(head)
        lg.pack(side="left", padx=14)
        for lv, txt in (("ok", " OK "), (AMBER, " Check "), (RED, " Fix ")):
            tk.Label(lg, text=txt, background=COLORS[lv], relief="solid", borderwidth=1).pack(side="left", padx=2)
        self.notes = tk.Listbox(self, height=2 if small else 4, foreground="#7A0000")
        self.notes.pack(fill="x", pady=4)
        self.notes.bind("<Double-Button-1>", self.confirm_note)
        ttk.Label(self, text="Double-click a FIX note only after checking it in the PDF yourself.",
                  foreground="#555").pack(anchor="w")
        body = ttk.PanedWindow(self, orient="horizontal")
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body)
        self.tv = ttk.Treeview(left, columns=self.COLS, show="headings", selectmode="browse")
        for c, t, w in (("date", "Date", 96), ("narr", "Narration", 300), ("dr", "Debit", 100), ("cr", "Credit", 100),
                        ("bal", "Balance", 120), ("party", "Party", 130), ("group", "Group", 150), ("status", "Check", 60)):
            self.tv.heading(c, text=t)
            self.tv.column(c, width=w, anchor="e" if c in ("dr", "cr", "bal") else "w", stretch=(c == "narr"))
        for k, col in COLORS.items():
            self.tv.tag_configure(k, background=col)
        ys = ttk.Scrollbar(left, command=self.tv.yview)
        self.tv.config(yscrollcommand=ys.set)
        # totals bar under the list (always the whole statement, even when only problem rows are shown)
        self.totals = tk.StringVar()
        tk.Label(left, textvariable=self.totals, anchor="w", font=("Segoe UI", 10, "bold"),
                 background="#DDEBF7", relief="groove", padx=8, pady=4).pack(side="bottom", fill="x")
        self.tv.pack(side="left", fill="both", expand=True)
        ys.pack(side="left", fill="y")
        self.tv.bind("<<TreeviewSelect>>", self.on_select)
        body.add(left, weight=3)
        rs = ScrollFrame(body, padding=6)
        body.add(rs, weight=2)
        right = rs.inner
        def _sash(_e=None, body=body):
            try:
                w = body.winfo_width()
                if w > 200:
                    body.sashpos(0, int(w * 0.6))
            except tk.TclError:
                pass
        self.after(300, _sash)
        self.issue = tk.StringVar()
        ttk.Label(right, textvariable=self.issue, wraplength=430, foreground="#7A0000").pack(anchor="w")
        self.canvas = tk.Label(right, background="white", relief="sunken")
        self.canvas.pack(fill="x", pady=6)
        self.rawtext = tk.Text(right, height=3 if small else 5, wrap="word", background="#F7F7F7")
        form = ttk.Frame(right)
        form.pack(fill="x", pady=6)
        self.fv = {}
        for i, (k, lab) in enumerate((("date", "Date"), ("debit", "Debit"), ("credit", "Credit"),
                                      ("balance", "Balance"), ("party", "Party name"), ("remark", "Remark"))):
            ttk.Label(form, text=lab).grid(row=i, column=0, sticky="w", pady=2)
            v = tk.StringVar()
            ttk.Entry(form, textvariable=v, width=24).grid(row=i, column=1, sticky="w", pady=2)
            self.fv[k] = v
        self.drcr = tk.StringVar(value="Cr")
        rb = ttk.Frame(form)
        rb.grid(row=3, column=2, sticky="w")
        ttk.Radiobutton(rb, text="Cr", value="Cr", variable=self.drcr).pack(side="left")
        ttk.Radiobutton(rb, text="Dr", value="Dr", variable=self.drcr).pack(side="left")
        ttk.Label(form, text="Group").grid(row=6, column=0, sticky="w")
        self.group = tk.StringVar()
        ttk.Combobox(form, textvariable=self.group, values=GROUPS, width=24, state="readonly").grid(row=6, column=1, sticky="w", pady=2)
        ttk.Label(form, text="Type the amount in Debit OR Credit - the side you type is kept.",
                  foreground="#555").grid(row=7, column=0, columnspan=3, sticky="w", pady=(2, 0))
        bb = ttk.Frame(right)
        bb.pack(fill="x", pady=6)
        ttk.Button(bb, text="Save and re-check", command=self.save_row).pack(side="left", padx=2)
        ttk.Button(bb, text="Matches the PDF (confirm)", command=self.confirm_row).pack(side="left", padx=2)
        bb2 = ttk.Frame(right)
        bb2.pack(fill="x", pady=2)
        ttk.Button(bb2, text="Insert a missing row below", command=self.add_row).pack(side="left", padx=2)
        ttk.Button(bb2, text="Delete this row", command=self.del_row).pack(side="left", padx=2)
        self.rawtext.pack(fill="x", pady=(6, 0))
        ttk.Label(right, text="Tip: type the figures exactly as printed in the PDF.\n"
                              "Every row is re-checked against the balance after saving.", foreground="#555").pack(anchor="w")
        self.fill()
        self.after(400, self.next_problem)          # open on the first row that needs a look

    # ---------------------------------------------------------------- display
    def fill(self):
        st = self.st
        enrich(st)                                   # groups follow corrections (staff-chosen groups stay)
        c = st.counts()
        self.head.set("%s   A/c %s     Opening %s     Closing %s     Rows %d     OK %d  |  Check %d  |  Fix %d" % (
            st.bank.name, st.facts.get("account_no", "?"), fmt_bal(st.opening), fmt_bal(st.closing), len(st.txns),
            c["ok"], c[AMBER], c[RED]))
        self.notes.delete(0, "end")
        self._note_msgs = []
        frm, to = self.review.period
        if frm or to:
            out = sum(1 for t in st.txns if t.date and ((frm and t.date < frm) or (to and t.date > to)))
            if out:
                self.notes.insert("end", "INFO:  %d row(s) are outside the selected period %s to %s and will be left "
                                         "out of the Excel." % (out, ddmmyyyy(frm) or "start", ddmmyyyy(to) or "end"))
                self._note_msgs.append(("info", ""))
        for m in st.info:
            self.notes.insert("end", "INFO:  " + m)
            self._note_msgs.append(("info", m))
        for lv, m in st.issues:
            done = m in st.confirmed_notes
            self.notes.insert("end", ("CHECKED BY STAFF:  " if done else ("FIX:  " if lv == RED else "CHECK:  ")) + m)
            self._note_msgs.append((lv, m))
            if lv == RED and not done:
                self.notes.itemconfig("end", background=COLORS[RED])
            elif lv == AMBER:
                self.notes.itemconfig("end", background=COLORS[AMBER])
        if not self._note_msgs:
            self.notes.insert("end", "No statement-level notes. Opening + credits - debits = closing.")
        ndr = sum(1 for t in st.txns if t.debit)
        ncr = sum(1 for t in st.txns if t.credit)
        self.totals.set("TOTAL     Debit: %s  (%d entries)        Credit: %s  (%d entries)" % (
            fmt_amt(st.total_dr), ndr, fmt_amt(st.total_cr), ncr))
        self.tv.delete(*self.tv.get_children())
        for i, t in enumerate(st.txns):
            lv = t.shown_level
            if self.only.get() and lv == "ok":
                continue
            status = {"ok": "OK", AMBER: "Check", RED: "FIX"}[lv]
            if t.confirmed and t.level != "ok":
                status = "Confirmed"
            bal = fmt_bal(t.balance) + (" *" if t.bal_computed else "")
            self.tv.insert("", "end", iid=str(i), tags=(lv,), values=(
                ddmmyyyy(t.date), t.narration[:120], fmt_amt(t.debit) if t.debit else "",
                fmt_amt(t.credit) if t.credit else "", bal, t.party, t.group, status))
        self.review.refresh_export()

    def next_problem(self):
        """Select the next row that is red (or yellow when no red is left) after the current one."""
        txns = self.st.txns
        if not txns:
            return
        start = txns.index(self.sel) + 1 if self.sel in txns else 0
        for want in (RED, AMBER):
            order = list(range(start, len(txns))) + list(range(0, start))
            for i in order:
                if txns[i].shown_level == want and self.tv.exists(str(i)):
                    self.tv.selection_set(str(i))
                    self.tv.see(str(i))
                    self.tv.focus(str(i))
                    return

    def on_select(self, _e=None):
        s = self.tv.selection()
        if not s:
            return
        try:
            t = self.st.txns[int(s[0])]
        except (IndexError, ValueError):
            return
        self.sel = t
        msgs = ["%s: %s" % ("FIX" if lv == RED else "Check", m) for lv, m in t.issues]
        self.issue.set("\n".join(msgs) or "This row ties to the balance.")
        self.fv["date"].set(ddmmyyyy(t.date))
        self.fv["debit"].set("%.2f" % t.debit if t.debit else "")
        self.fv["credit"].set("%.2f" % t.credit if t.credit else "")
        self.fv["balance"].set("%.2f" % abs(t.balance) if t.balance is not None else "")
        self.drcr.set("Dr" if (t.balance or 0) < 0 else "Cr")
        self.fv["party"].set(t.party)
        self.fv["remark"].set(t.remark)
        self.group.set(t.group)
        self.rawtext.delete("1.0", "end")
        extra = ""
        if t.bal_computed:
            extra = "\n(Balance not printed on this row - worked out from the amount; marked * in the list.)"
        self.rawtext.insert("1.0", "As read from %s:\n%s%s" % (t.source, t.raw.raw_text, extra))
        self.show_crop(t)

    def show_crop(self, t):
        try:
            from PIL import ImageTk
            from .extract import render_page
            pg = t.raw.page
            if not t.raw.lines:
                raise ValueError("typed row")
            if pg.image is not None:
                img, sc = pg.image, getattr(pg, "image_scale", 1.0)
            else:
                key = (t.file, pg.number)
                if key not in self._page_cache:
                    if len(self._page_cache) > 6:
                        self._page_cache.clear()
                    self._page_cache[key] = render_page(t.file, pg.number - 1, self.st.password, dpi=200)
                img = self._page_cache[key]
                sc = 200 / 72.0
            ws = [w for l in t.raw.lines for w in l.words]
            lh = (t.raw.lines[0].bottom - t.raw.lines[0].top) * sc
            pad = max(2, int(lh * 0.3))
            top = max(0, int(t.raw.top * sc) - pad)
            bot = int(t.raw.bottom * sc) + pad
            x0 = max(0, int(min(w.x0 for w in ws) * sc) - 15)
            x1 = min(img.width, int(max(w.x1 for w in ws) * sc) + 15)
            crop = img.crop((x0, top, x1, min(img.height, bot)))
            from PIL import Image
            lines = max(1, len(t.raw.lines))
            k = min(1.0, (22.0 * min(lines, 3) + 10) / max(crop.height, 1))
            crop = crop.resize((max(1, int(crop.width * k)), max(1, int(crop.height * k))))
            strip_w = 480
            n = min(3, -(-crop.width // strip_w))
            if n > 1:            # long row: show it in stacked strips so the figures stay readable
                sheet = Image.new(crop.mode, (strip_w, crop.height * n + 4 * (n - 1)), 255)
                for i in range(n):
                    sheet.paste(crop.crop((i * strip_w, 0, min(crop.width, (i + 1) * strip_w), crop.height)),
                                (0, i * (crop.height + 4)))
                crop = sheet
            self._img = ImageTk.PhotoImage(crop)
            self.canvas.config(image=self._img, text="")
        except Exception:
            self.canvas.config(image="", text="(picture of the PDF row not available)")

    # ---------------------------------------------------------------- actions
    def _num(self, k):
        v = self.fv[k].get().replace(",", "").replace("₹", "").strip()
        return float(v) if v else None

    def save_row(self):
        t = self.sel
        if t is None:
            return
        try:
            d = parse_ddmmyyyy(self.fv["date"].get())
            dr, cr, bal = self._num("debit"), self._num("credit"), self._num("balance")
        except ValueError as e:
            messagebox.showerror(APP_TITLE, str(e) if "DD-MM" in str(e) else "Amounts must be numbers.", parent=self)
            return
        if dr and cr:
            messagebox.showerror(APP_TITLE, "A row cannot have both Debit and Credit.", parent=self)
            return
        if (dr is not None and dr < 0) or (cr is not None and cr < 0) or (bal is not None and bal < 0):
            messagebox.showerror(APP_TITLE, "Type amounts without a minus sign. Use the Dr / Cr choice for the balance.",
                                 parent=self)
            return
        if d is None:
            messagebox.showerror(APP_TITLE, "Please type the date (DD-MM-YYYY).", parent=self)
            return
        t.party = self.fv["party"].get().strip()
        t.remark = self.fv["remark"].get().strip()
        if self.group.get() and self.group.get() != t.group:
            t.group = self.group.get()
            t.group_manual = True
        amount_changed = ((dr or 0) != t.debit) or ((cr or 0) != t.credit)
        bal_changed = bal is not None and (t.balance is None or abs(bal - abs(t.balance)) > 0.004 or
                                           (self.drcr.get() == "Dr") != (t.balance < 0))
        if d != t.date or amount_changed or bal_changed:
            edit_row(self.st, t, date_=d,
                     debit=dr if amount_changed else None, credit=cr if amount_changed else None,
                     balance=bal if bal_changed else None, balance_dr=(self.drcr.get() == "Dr"))
        self.fill()
        self.reselect(t)

    def confirm_row(self):
        t = self.sel
        if t is None:
            return
        if t.level == RED:
            why = simpledialog.askstring(APP_TITLE, "You are confirming that this row matches the PDF exactly although it "
                                         "does not tie.\nWrite the reason (saved in Remark and in the log):", parent=self)
            if not why:
                return
            t.remark = (t.remark + " | " if t.remark else "") + "Confirmed: " + why
        t.confirmed = True
        self.fill()
        self.reselect(t)

    def confirm_note(self, _e=None):
        sel = self.notes.curselection()
        if not sel or sel[0] >= len(getattr(self, "_note_msgs", [])):
            return
        lv, m = self._note_msgs[sel[0]]
        if lv != RED:
            return
        if any(t.level == RED and not t.confirmed for t in self.st.txns):
            messagebox.showinfo(APP_TITLE, "Fix the red rows first - most notes clear by themselves after that.", parent=self)
            return
        why = simpledialog.askstring(APP_TITLE, "You have checked this note against the PDF:\n\n%s\n\nWrite what you found "
                                     "(saved in the Excel Info sheet and the log):" % m, parent=self)
        if why:
            self.st.confirmed_notes[m] = why
            self.fill()

    def add_row(self):
        i = self.st.txns.index(self.sel) if self.sel in self.st.txns else len(self.st.txns) - 1
        f = Form(self, "Insert a row missed by the reader (type it exactly as in the PDF)",
                 [("date", "Date DD-MM-YYYY", ddmmyyyy(self.sel.date) if self.sel else "", "text"),
                  ("narr", "Narration", "", "text"), ("debit", "Debit", "", "text"), ("credit", "Credit", "", "text"),
                  ("bal", "Balance", "", "text"), ("drcr", "Balance Dr or Cr", "Cr", "choice:Cr|Dr")])
        if not f.result:
            return
        try:
            d = parse_ddmmyyyy(f.result["date"])
            dr = float(f.result["debit"].replace(",", "") or 0)
            cr = float(f.result["credit"].replace(",", "") or 0)
            bal = float(f.result["bal"].replace(",", ""))
        except ValueError:
            messagebox.showerror(APP_TITLE, "Please type the date as DD-MM-YYYY and amounts as numbers.", parent=self)
            return
        if bool(dr) == bool(cr):
            messagebox.showerror(APP_TITLE, "Type either a Debit or a Credit amount.", parent=self)
            return
        if d is None:
            messagebox.showerror(APP_TITLE, "Please type the date (DD-MM-YYYY).", parent=self)
            return
        t = insert_row(self.st, i, d, f.result["narr"], dr, cr, -bal if f.result["drcr"] == "Dr" else bal)
        self.fill()
        self.reselect(t)

    def del_row(self):
        t = self.sel
        if t is None:
            return
        why = simpledialog.askstring(APP_TITLE, "Delete this row? Use this only for a line that is not a transaction "
                                     "(e.g. a total or heading read by mistake).\nReason:", parent=self)
        if not why:
            return
        delete_row(self.st, t, why)
        self.sel = None
        self.fill()

    def reselect(self, t):
        try:
            i = str(self.st.txns.index(t))
            if self.tv.exists(i):
                self.tv.selection_set(i)
                self.tv.see(i)
        except ValueError:
            pass

    def change_opening(self):
        v = simpledialog.askstring(APP_TITLE, "Opening balance (type a minus sign for a Dr / overdrawn balance):",
                                   initialvalue=("%.2f" % self.st.opening) if self.st.opening is not None else "", parent=self)
        if v is None:
            return
        try:
            set_opening(self.st, float(v.replace(",", "")))
        except ValueError:
            messagebox.showerror(APP_TITLE, "Please type a number.", parent=self)
            return
        self.fill()

    def merge_parties(self):
        groups = similar_parties([t.party for t in self.st.txns])
        if not groups:
            messagebox.showinfo(APP_TITLE, "No similar party names found.", parent=self)
            return
        for g in groups:
            name = simpledialog.askstring(APP_TITLE, "These look like the same party:\n\n%s\n\nType the one name to use "
                                          "(Cancel to keep them separate):" % "\n".join(g), initialvalue=g[0], parent=self)
            if name:
                for t in self.st.txns:
                    if t.party in g:
                        t.party = name.strip().upper()
        self.fill()


def _dpi_aware():
    if sys.platform.startswith("win"):
        try:
            import ctypes
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)      # Windows 8.1 / 10 / 11
            except Exception:
                ctypes.windll.user32.SetProcessDPIAware()           # Windows 7
        except Exception:
            pass


def main():
    _dpi_aware()
    app = App()
    if getattr(app, "ok", False):
        app.mainloop()


if __name__ == "__main__":
    main()
