"""Local CC Switch account picker. Keep credentials out of Tk and app config."""

from collections import Counter
import datetime
import tkinter as tk
from tkinter import messagebox, ttk

from cc_switch import import_accounts, preview_accounts
from desktop_style import GREEN, MUTED, PRIMARY, STRIPE
from local_login import identity


class SwitchDialog(tk.Toplevel):
    def __init__(self, app, root, path, current):
        parent = app.dialog
        super().__init__(parent)
        self.withdraw()
        self.app, self.root_dir, self.path, self.current = app, root, path, current
        p, t = app.p, app.t
        self.rows, self.checked, self.saved = {}, set(), set()
        self.version = 0
        self.title(t("switch_title"))
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _: self.close())
        self.minsize(p(590), p(330))
        w, h = p(650), p(364)
        x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - h) // 2
        self.geometry(f"{w}x{h}+{max(0,x)}+{max(0,y)}")
        app.ui.heading(self, app, t("switch_title"))

        panel = ttk.Frame(self, style="Toolbar.TFrame", padding=p(10))
        panel.pack(expand=True, fill="both", padx=2, pady=2)
        bar = ttk.Frame(panel)
        bar.pack(fill="x", pady=(0, p(7)))
        self.select_btn = app._button(bar, "switch_all", self.toggle_all, "Small.TButton")
        self.select_btn.pack(side="left")
        self.refresh_btn = app._button(bar, "refresh", self.refresh, "Small.TButton")
        self.refresh_btn.pack(side="right")
        self.summary = app._label(bar, font=app.small, fg=PRIMARY)
        self.summary.pack(side="left", padx=p(9))

        bottom = ttk.Frame(panel)
        bottom.pack(side="bottom", fill="x", pady=(p(9), 0))
        app._button(bottom, "back", self.close).pack(side="right")
        self.action = app._button(bottom, "switch_import", self.submit, "Action.TButton")
        self.action.pack(side="right", padx=p(6))
        self.note = app._label(panel, "switch_note", font=app.small, fg=MUTED, justify="left",
                               wraplength=p(560))
        self.note.pack(side="bottom", fill="x", pady=(p(7), 0))
        self.hint = app._label(panel, "switch_hint", font=app.small, fg=PRIMARY, wraplength=p(560))
        self.hint.pack(side="bottom", fill="x", pady=(p(7), 0))

        listing = ttk.Frame(panel, style="Inset.TFrame", padding=2)
        listing.pack(fill="both", expand=True)
        table = self.table = ttk.Treeview(listing, columns=("status", "switch_expiry"),
                                         height=1, selectmode="none")
        for col, title, width in (("#0", "account", 300), ("status", "status", 132),
                                  ("switch_expiry", "switch_expiry", 156)):
            table.heading(col, text=t(title), anchor="w")
            table.column(col, width=p(width), minwidth=p(75), stretch=col == "#0")
        table.tag_configure("unavailable", foreground=MUTED)
        table.tag_configure("saved", foreground=GREEN)
        table.tag_configure("alternate", background=STRIPE)
        table.tag_configure("checked", foreground=PRIMARY, background="#e4efff")
        app._scrollable(table)
        table.bind("<Button-1>", self.click)
        table.bind("<space>", lambda _: self.toggle(table.focus()))
        table.bind("<Return>", lambda _: self.action.invoke())
        self.deiconify()
        self.grab_set()
        self.refresh()

    def close(self):
        if self.winfo_exists():
            self.destroy()
            if self.app.dialog is self.master:
                self.master.grab_set()
                self.app.account_btn.focus_set()

    def refresh(self):
        t = self.app.t
        self.version += 1
        version = self.version
        self.refresh_btn.state(["disabled"])
        self.select_btn.state(["disabled"])
        self.action.state(["disabled"])
        self.summary.configure(text=t("loading"))
        self.table.delete(*self.table.get_children())
        self.rows.clear()
        self.saved.clear()
        keep = self.checked.copy()
        homes = tuple(self.app.cfg["account_homes"])

        def loaded(accounts):
            if not self.winfo_exists() or version != self.version:
                return
            self.refresh_btn.state(["!disabled"])
            self.checked.clear()
            if isinstance(accounts, Exception) or not accounts:
                self.summary.configure(text=t("switch_empty"))
                self.hint.configure(text=t("switch_empty_hint"))
                return
            counts = Counter(a["email"].casefold() for a in accounts)
            for i, info in enumerate(accounts):
                row = str(i)
                name = info["email"]
                if counts[name.casefold()] > 1:
                    name += "  ·  " + (info["chatgpt_account_id"] or "")[-8:]
                expiry = "—"
                status = info["status"]
                if status == "switch_saved":
                    self.saved.add(row)
                elif status in ("switch_ready", "switch_update"):
                    self.rows[row] = info
                    if identity(info) in keep:
                        self.checked.add(identity(info))
                if info["expires"]:
                    expiry = datetime.datetime.fromtimestamp(info["expires"]).strftime("%Y-%m-%d %H:%M")
                self.table.insert("", "end", iid=row, text=name, values=(t(status), expiry))
            missing = len(self.rows) + len(self.saved) < len(accounts)
            hint = "switch_auto_hint" if self.app.cfg["sync_cc_switch"] else "switch_hint"
            self.hint.configure(text=t(hint if missing else "switch_sessions"))
            self.table.focus(next(iter(self.rows), "0"))
            self.table.focus_set()
            self.render()

        self.app._background(lambda: preview_accounts(self.path, self.current, self.root_dir, homes), loaded)

    def render(self):
        t = self.app.t
        for i, row in enumerate(self.table.get_children()):
            tags = ["alternate"] if i % 2 else []
            if row in self.saved:
                tags.append("saved")
                image = "saved"
            elif row not in self.rows:
                tags.append("unavailable")
                image = "disabled"
            elif identity(self.rows[row]) in self.checked:
                tags = ["checked"]
                image = "checked"
            else:
                image = "empty"
            self.table.item(row, image=self.app.ui.checkboxes[image], tags=tags)
        self.summary.configure(text=t("switch_count", len(self.checked), len(self.rows)))
        self.select_btn.configure(text=t("switch_clear" if self.checked and len(self.checked) == len(self.rows)
                                         else "switch_all"), state="normal" if self.rows else "disabled")
        self.action.configure(state="normal" if self.checked else "disabled")

    def click(self, event):
        row = self.table.identify_row(event.y)
        if row and self.table.identify_region(event.x, event.y) in ("tree", "cell"):
            self.table.focus(row)
            self.table.focus_set()
            self.toggle(row)
            return "break"

    def toggle(self, row):
        if row in self.rows:
            self.checked.symmetric_difference_update([identity(self.rows[row])])
            self.render()
        return "break"

    def toggle_all(self):
        if len(self.checked) == len(self.rows):
            self.checked.clear()
        else:
            self.checked = {identity(a) for a in self.rows.values()}
        self.render()

    def submit(self):
        selected = [a for a in self.rows.values() if identity(a) in self.checked]
        if not selected:
            return
        homes, errors = import_accounts(self.root_dir, self.path, self.current, selected)
        if errors:
            detail = "\n".join(f"{email} — {self.app.t(key)}" for email, key in errors)
            messagebox.showwarning(self.title(), self.app.t("switch_partial", len(homes), len(errors)) +
                                   "\n\n" + detail, parent=self)
        if homes:
            self.close()
            self.app._select_homes(homes)
        else:
            self.refresh()
