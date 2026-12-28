"""Scrollable desktop task list with a different font for each column."""

from dataclasses import dataclass
from functools import lru_cache
import time
import tkinter as tk
from tkinter import font, ttk


@dataclass(frozen=True)
class QueueRow:
    task_id: str
    countdown: str
    session: str
    message: str
    scheduled: str
    account: str
    status: str
    lock: str
    active: bool
    urgent: bool
    warning: bool


class TaskQueue(ttk.Frame):
    """Draw only visible rows. Preserve the selected task ID as the order changes."""

    def __init__(self, parent, app):
        super().__init__(parent)
        self.p = p = app.p
        self.on_select = app._queue_buttons
        self.on_open = app.edit_selected_task
        self.app = app
        self.menu = tk.Menu(self, tearoff=False)
        self.menu.add_command(command=self.on_open)
        self.menu.add_command(command=app.duplicate_selected_task)
        self.menu.add_command(command=app.copy_selected_message)
        self.menu.add_separator()
        self.rows = []
        self._locks = {}
        self._layout = None
        self._items = []
        self._scroll_state = None
        self.selected = None
        self.offset = 0
        self.row_height = p(59)
        self.clock = font.Font(family=font.nametofont("TkFixedFont").actual("family"),
                               size=-p(26), weight="bold")
        self.title = font.Font(family=app.body[0], size=-p(16), weight="bold")
        self.small = font.Font(font=app.small)
        self.bold = font.Font(font=app.bold)
        self.fit = lru_cache(maxsize=512)(self._fit)
        self.heads = []
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.minimums = [p(30), self.clock.measure("999:59:59") + p(8), p(110), p(100), p(72)]
        self.widths = self.minimums.copy()
        self.drag = None
        self.header = ttk.Frame(self)
        self.header.grid(row=0, column=0, sticky="ew")
        for _ in self.minimums:
            header = tk.Label(self.header, relief="raised", bd=1, font=app.small, pady=p(3), width=1)
            header.bind("<Motion>", self._hover)
            header.bind("<ButtonPress-1>", self._start_drag)
            header.bind("<B1-Motion>", self._drag_column)
            header.bind("<ButtonRelease-1>", self._stop_drag)
            header.bind("<Double-Button-1>", self._reset_columns)
            self.heads.append(header)
        self.header.configure(height=self.heads[0].winfo_reqheight())
        self.body = tk.Canvas(self, width=1, height=1, bd=0, bg="white", highlightthickness=0,
                              takefocus=True)
        self.body.grid(row=1, column=0, sticky="nsew")
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self._scroll)
        self.scroll.grid(row=1, column=1, sticky="ns")
        self.body.bind("<Configure>", self._layout_columns)
        self.body.bind("<Button-1>", self._click)
        self.body.bind("<Double-Button-1>", self._activate)
        self.body.bind("<Return>", self.on_open)
        self.body.bind("<F2>", self.on_open)
        self.body.bind("<Control-d>", app.duplicate_selected_task)
        self.body.bind("<Button-3>", self._context_menu)
        if self.tk.call("tk", "windowingsystem") == "aqua":
            self.body.bind("<Command-d>", app.duplicate_selected_task)
            self.body.bind("<Button-2>", self._context_menu)
            self.body.bind("<Control-Button-1>", self._context_menu)
        for key, step in (("Up", -1), ("Down", 1), ("Prior", -1), ("Next", 1),
                          ("Home", -1), ("End", 1)):
            self.body.bind("<" + key + ">", lambda e, n=step: self._move(e.keysym, n))
        self.body.bind("<MouseWheel>", lambda e: self._shift(-3 if e.delta > 0 else 3))
        self.body.bind("<Button-4>", lambda e: self._shift(-3))
        self.body.bind("<Button-5>", lambda e: self._shift(3))
        self.localize(app.t)

    def _layout_columns(self, event=None):
        # Store shares of the space above the minimums, so resizing preserves proportions.
        extra = max(0, self.body.winfo_width() - sum(self.minimums))
        shares = self.app.cfg.get("queue_column_shares")
        if (isinstance(shares, list) and len(shares) == len(self.heads)
                and all(isinstance(s, (int, float)) and 0 <= s <= 1 for s in shares)
                and abs(sum(shares) - 1) < 1e-6):
            offsets = [round(extra * sum(shares[:i])) for i in range(len(shares) + 1)]
            growth = [b - a for a, b in zip(offsets, offsets[1:])]
        else:
            growth = [self.p(x) for x in (14, 14, 0, 84, 42)]
            if extra < sum(growth):
                growth = [int(x * extra / sum(growth)) for x in growth]
            growth[2] = extra - sum(growth)
        self.widths = [base + delta for base, delta in zip(self.minimums, growth)]
        self._position_headers()

    def _position_headers(self):
        left = 0
        for header, width in zip(self.heads, self.widths):
            header.place(x=left, width=width, relheight=1)
            left += width
        self._draw()

    def _divider(self, event):
        index = self.heads.index(event.widget)
        if event.x <= self.p(5) and index > 0:
            return index - 1
        if event.x >= event.widget.winfo_width() - self.p(5) and index < len(self.heads) - 1:
            return index
        return None

    def _hover(self, event):
        event.widget.configure(cursor="sb_h_double_arrow" if self._divider(event) is not None else "")

    def _start_drag(self, event):
        index = self._divider(event)
        if index is not None:
            self.drag = index, event.x_root, self.widths[index], self.widths[index + 1]

    def _drag_column(self, event):
        if self.drag is None:
            return
        i, origin, left, right = self.drag
        delta = max(self.minimums[i] - left, min(event.x_root - origin, right - self.minimums[i+1]))
        self.widths[i:i+2] = left + delta, right - delta
        self._position_headers()

    def _stop_drag(self, event):
        if self.drag is not None:
            self.drag = None
            growth = [width - base for width, base in zip(self.widths, self.minimums)]
            total = sum(growth)
            if total:
                self.app.cfg["queue_column_shares"] = [value / total for value in growth]
        self._hover(event)

    def _reset_columns(self, event):
        if self._divider(event) is not None:
            self.drag = None
            self.app.cfg.pop("queue_column_shares", None)
            self._layout_columns()

    def localize(self, t):
        for label, key in zip(self.heads, (None, "countdown", "session_message", "time_account", "status")):
            label.configure(text=t(key) if key else "#")
        self.menu.entryconfigure(0, label=t("edit"), accelerator="F2")
        duplicate_key = "Command+D" if self.tk.call("tk", "windowingsystem") == "aqua" else "Ctrl+D"
        self.menu.entryconfigure(1, label=t("duplicate"), accelerator=duplicate_key)
        self.menu.entryconfigure(2, label=t("copy_message"))
        self.empty = t("empty")
        self._draw()

    def update_rows(self, rows):
        self.rows = rows
        self._locks.clear()
        if self.selected and not any(row.task_id == self.selected for row in rows):
            self.selected = None
        self._draw()

    def select(self, task_id, reveal=True):
        self.selected = task_id
        if task_id and reveal:
            index = next(i for i, row in enumerate(self.rows) if row.task_id == task_id)
            self.offset = min(index, max(self.offset, index - self._page() + 1))
        self._draw()
        self.on_select()

    def _move(self, key, step):
        if not self.rows:
            return
        index = next((i for i, row in enumerate(self.rows) if row.task_id == self.selected), -1)
        if key in ("Home", "End"):
            index = 0 if step < 0 else len(self.rows) - 1
        elif index < 0:
            index = self.offset
        else:
            index += step * (self._page() if key in ("Prior", "Next") else 1)
        self.select(self.rows[max(0, min(index, len(self.rows)-1))].task_id)

    def _click(self, event):
        self.body.focus_set()
        index = self.offset + event.y // self.row_height
        self.select(self.rows[index].task_id if 0 <= index < len(self.rows) else None)

    def _context_menu(self, event):
        self._click(event)
        if self.selected:
            app = self.app
            self.menu.entryconfigure(0, state="normal" if app.can_edit_selected() else "disabled")
            self.menu.delete(4, "end")
            if app.can_remove_selected():
                self.menu.add_command(label=app.t("remove"), command=app.remove_finished_task)
                finished = app.finished_ids()
                if len(finished) > 1:
                    # Leave tasks that finish while the menu is open in the queue.
                    self.menu.add_command(label=app.t("clear", len(finished)),
                                          command=lambda: app.clear_finished_tasks(finished))
            else:
                self.menu.add_command(label=app.t("cancel"), accelerator="Delete",
                                      state="normal" if app.can_cancel_selected() else "disabled",
                                      command=app.cancel_selected_task)
            # Tk owns the popup grab until dismissal. Releasing it here loses outside clicks on X11.
            self.menu.tk_popup(event.x_root, event.y_root)
        return "break"

    def _activate(self, event):
        self._click(event)
        if self.selected:
            self.on_open(event)

    def _page(self):
        return max(1, self.body.winfo_height() // self.row_height)

    def _shift(self, count):
        self.offset += count
        self._draw()

    def _scroll(self, operation, value, units=None):
        if operation == "moveto":
            self.offset = round(float(value) * len(self.rows))
            self._draw()
        else:
            self._shift(int(value) * (self._page() if units == "pages" else 1))

    def _fit(self, font_name, text, width):
        face = getattr(self, font_name)
        if face.measure(text) <= width:
            return text
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if face.measure(text[:mid] + "…") <= width:
                lo = mid
            else:
                hi = mid - 1
        return text[:lo] + "…"

    def _draw(self, event=None):
        c, p = self.body, self.p
        w, h = c.winfo_width(), c.winfo_height()
        if w <= 1:
            return
        n, page = len(self.rows), self._page()
        self.offset = max(0, min(self.offset, n-page))
        scroll = self.offset, n, page
        if scroll != self._scroll_state:
            self.scroll.set(self.offset / max(1, n), min(1, (self.offset + page) / max(1, n)))
            self._scroll_state = scroll

        visible = self.rows[self.offset:self.offset + page + 1]
        layout = w, h, tuple(self.widths), len(visible), min(h, n*self.row_height), self.empty
        rebuild = layout != self._layout
        if rebuild:
            c.delete("all")
            self._items.clear()
            self._layout = layout
        if not n:
            if rebuild:
                c.create_text(w//2, min(h//2, p(62)), text=self.empty, font=self.small, fill="#555")
            return

        # Canvas slots stay put when scrolling, selecting, or ticking. Only send
        # changed attributes to Tk, so a normal tick touches the countdowns alone.
        slots = iter(self._items)

        def paint(create, *coords, **options):
            if rebuild:
                self._items.append((create(*coords, **options), options))
            else:
                item, previous = next(slots)
                if options != previous:
                    changes = {k: v for k, v in options.items() if v != previous[k]}
                    c.itemconfigure(item, **changes)
                    previous.update(changes)

        x = [0]
        for width in self.widths:
            x.append(x[-1] + width)
        now = time.time()
        for i, task in enumerate(visible):
            row = self.app.queue_row(task, now, self._locks)
            y = i * self.row_height
            selected = row.task_id == self.selected
            bg = "#cde3fc" if selected else ("#f3f5f7" if (self.offset + i) % 2 else "white")
            ink = "#101820" if row.active else "#636970"
            muted = "#45515e" if selected else "#60686f"
            clock_color = "#a44300" if row.urgent else "#123b6a"
            paint(c.create_rectangle, 0, y, w, y+self.row_height, fill=bg, outline="")
            center = y + self.row_height // 2
            paint(c.create_text, x[1]//2, center, text=row.task_id, font=self.small, fill=muted)
            paint(c.create_text, (x[1]+x[2])//2, center, text=row.countdown, tags="countdown",
                  font=self.clock if row.active else self.small,
                  fill=clock_color if row.active else muted)
            for col, main, detail, name in (
                    (2, row.session, row.message, "title"),
                    (3, row.scheduled, row.account, "small"),
                    (4, row.status, row.lock, "bold")):
                width = x[col+1] - x[col] - p(16)
                left = x[col] + p(8)
                paint(c.create_text, left, center - p(11), anchor="w", text=self.fit(name, main, width),
                      tags=("session", "time", "status")[col-2],
                      font=getattr(self, name), fill="#a1271a" if col == 4 and row.warning else ink)
                paint(c.create_text, left, center + p(12), anchor="w", text=self.fit("small", detail, width),
                      font=self.small, fill=muted)
            paint(c.create_line, 0, y+self.row_height-1, w, y+self.row_height-1, fill="#d8dde1")
        for pos in x[1:-1]:
            paint(c.create_line, pos, 0, pos, min(h, n*self.row_height), fill="#d8dde1")
