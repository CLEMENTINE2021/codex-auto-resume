"""Compact desktop task list with live countdowns."""

from dataclasses import dataclass
from functools import lru_cache
import time
import tkinter as tk
from tkinter import font, ttk

from context_menu import TaskMenu
from desktop_style import GREEN, MUTED, PRIMARY, RED, STRIPE

FAILURES = {"failed", "account_error", "provider_error"}


@dataclass(frozen=True)
class QueueRow:
    task_id: str
    countdown: tuple[str, ...]
    session: str
    message: str
    scheduled: str
    account: str
    status: str
    active: bool
    urgent: bool
    busy: bool
    has_error: bool = False


class TaskQueue(ttk.Frame):
    """Draw only visible rows. Preserve the selected task ID as the order changes."""

    # Heading, alignment, minimum width, default extra width. Session gets the remainder.
    COLUMNS = (
        (None, "center", 30, 14),
        ("countdown", "center", 174, 22),
        ("session_message", "w", 110, 0),
        ("account", "w", 100, 58),
        ("status", "center", 92, 14),
    )

    def __init__(self, parent, app):
        super().__init__(parent, style="Inset.TFrame", padding=2)
        self.p = p = app.p
        self.on_select = app._queue_buttons
        self.on_open = app.edit_selected_task
        self.app = app
        self.menu = TaskMenu(self, app)
        for name, command in (("edit", self.on_open), ("duplicate", app.duplicate_selected_task),
                              ("copy", app.copy_selected_message)):
            self.menu.add_command(command=command, image=app.ui.icons[name], compound="left")
        self.menu.add_separator()
        self.rows = []
        self._locks = {}
        self._layout = None
        self._items = []
        self._scroll_state = None
        self.selected = None
        self.offset = 0
        self.row_height = p(49)
        self.icons = app.ui.states
        self.digits = [font.Font(root=self, family=app.number_family, size=-p(size), weight="bold")
                       for size in (21, 18, 16, 14, 12)]
        self.queue_name = font.Font(root=self, family=app.content_family, size=-p(14), weight="bold")
        self.queue_text = font.Font(root=self, family=app.content_family, size=-p(12))
        self.queue_unit = font.Font(root=self, family=app.content_family, size=-p(12), weight="bold")
        self.queue_time = font.Font(root=self, family=app.number_family, size=-p(12))
        self.clock_layout = lru_cache(maxsize=64)(self._clock_layout)
        self.small, self.emphasis, self.latin = app.small, app.emphasis, app.latin
        self.fit = lru_cache(maxsize=512)(self._fit)
        self.heads = []
        # The queue fills its parent. Toggling the scrollbar must not resize the table.
        self.grid_propagate(False)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self.drag = None
        self.header = ttk.Frame(self)
        self.header.grid(row=0, column=0, sticky="ew")
        for _, anchor, _, _ in self.COLUMNS:
            header = ttk.Label(self.header, style="Column.TLabel", anchor=anchor)
            header.bind("<Motion>", self._hover)
            header.bind("<ButtonPress-1>", self._start_drag)
            header.bind("<B1-Motion>", self._drag_column)
            header.bind("<ButtonRelease-1>", self._stop_drag)
            header.bind("<Double-Button-1>", self._reset_columns)
            self.heads.append(header)
        self.body = tk.Canvas(self, width=1, height=1, bd=0, highlightthickness=0,
                              takefocus=True)
        self.body.grid(row=1, column=0, sticky="nsew")
        self.scroll = ttk.Scrollbar(self, orient="vertical", command=self._scroll)
        self.body.bind("<Configure>", self._layout_columns)
        self.body.bind("<Button-1>", self._select_or_inspect)
        self.body.bind("<Double-Button-1>", self._activate)
        self.body.bind("<Return>", self.on_open)
        self.body.bind("<F2>", self.on_open)
        self.body.bind("<<Copy>>", app.copy_selected_message)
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
        self.bind("<<ThemeChanged>>", self._theme)
        self._theme()

    def _theme(self, event=None):
        # Read the selection colors from the same theme as the session picker.
        style = ttk.Style(self)
        self.paper = style.lookup("Treeview", "background", default="white")
        self.ink = style.lookup("Treeview", "foreground", default="black")
        self.highlight = style.lookup("Treeview", "background", ("selected", "focus"))
        self.highlight_text = style.lookup("Treeview", "foreground", ("selected", "focus"))
        dark = sum(self.winfo_rgb(self.paper)) < sum(self.winfo_rgb(self.ink))
        dark_selection = sum(self.winfo_rgb(self.highlight)) < sum(self.winfo_rgb(self.highlight_text))
        self.muted = "#c0c0c0" if dark else MUTED
        self.alternate = "#2b2e33" if dark else STRIPE
        self.rule = "#484848" if dark else "#e0e6ee"
        self.urgent = "#ffbf75" if dark else "#b44c00"
        self.finished_ink = self.muted if dark else "#68778a"
        self.selected_urgent = "#ffdf8c" if dark_selection else "#a64300"
        self.alert = "#ff9084" if dark else RED
        self.state_ink = dict.fromkeys(FAILURES, self.alert)
        if not dark:
            self.state_ink.update(sending=PRIMARY, done=GREEN, retrying="#914700")
        self.body.configure(background=self.paper)
        self._layout = None
        self.localize(self.app.t)

    def _layout_columns(self, event=None):
        # Store shares of the space above the minimums, so resizing preserves proportions.
        extra = max(0, self.body.winfo_width() - sum(self.minimums))
        shares = self.app.cfg.get("queue_column_shares")
        if (isinstance(shares, list) and len(shares) in (len(self.heads), 6)
                and all(isinstance(s, (int, float)) and 0 <= s <= 1 for s in shares)
                and abs(sum(shares) - 1) < 1e-6):
            if len(shares) == 6:
                # Keep saved proportions from the layout with a separate lock column.
                shares = shares[:4] + [sum(shares[4:])]
            offsets = [round(extra * sum(shares[:i])) for i in range(len(shares) + 1)]
            growth = [b - a for a, b in zip(offsets, offsets[1:])]
        else:
            growth = [self.p(extra_width) for _, _, _, extra_width in self.COLUMNS]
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
        self.fit.cache_clear()
        self.clock_layout.cache_clear()
        self.units = tuple(t(name) for name in ("day", "hour", "minute", "second"))
        self.minimums = []
        for label, (key, _, minimum, _) in zip(self.heads, self.COLUMNS):
            label.configure(text=t(key) if key else "#")
            self.minimums.append(max(self.p(minimum), label.winfo_reqwidth()))
        self.status_text = {key: t(key) for key in self.icons if key != "warning"}
        self.warning_text = t("lock_title")
        self.inspect_text = t("view_error")
        self.status_width = max((self.queue_name if key in FAILURES else self.queue_text).measure(text)
                                for key, text in self.status_text.items())
        self.warning_width = self.emphasis.measure(self.warning_text)
        # Reserve space even while idle so a lock change never moves a column.
        self.minimums[-1] = max(self.minimums[-1], max(self.status_width, self.warning_width) + self.p(36))
        self.header.configure(height=max(label.winfo_reqheight() for label in self.heads))
        self.menu.entryconfigure(0, label=t("edit"), accelerator="F2")
        modifier = "Command" if self.tk.call("tk", "windowingsystem") == "aqua" else "Ctrl"
        self.menu.entryconfigure(1, label=t("duplicate"), accelerator=modifier + "+D")
        self.menu.entryconfigure(2, label=t("copy_message"), accelerator=modifier + "+C")
        self.empty = t("empty")
        self.empty_hint = t("empty_queue_hint", modifier)
        self._layout_columns()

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

    def _select_or_inspect(self, event):
        self._click(event)
        if self.selected and event.x >= sum(self.widths[:-1]):
            task = self.app._selected_task()
            if task and task.status in FAILURES:
                self.app.show_failure(task)
                return "break"

    def _context_menu(self, event):
        self._click(event)
        if self.selected:
            app = self.app
            self.menu.entryconfigure(0, state="normal" if app.can_edit_selected() else "disabled")
            self.menu.delete(4, "end")
            task = app._selected_task()
            if task and task.failure_reason == "cli_untrusted":
                self.menu.add_command(label=app.t("open_task_project"),
                                      command=lambda: app.open_task_project(task))
            if app.can_remove_selected():
                self.menu.add_command(label=app.t("remove"), command=app.remove_finished_task,
                                      image=app.ui.icons["cancel"], compound="left")
                finished = app.finished_ids()
                if len(finished) > 1:
                    # Leave tasks that finish while the menu is open in the queue.
                    self.menu.add_command(label=app.t("clear", len(finished)),
                                          command=lambda: app.clear_finished_tasks(finished))
            else:
                self.menu.add_command(label=app.t("cancel"), accelerator="Delete",
                                      state="normal" if app.can_cancel_selected() else "disabled",
                                      command=app.cancel_selected_task, image=app.ui.icons["cancel"],
                                      compound="left")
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

    def _clock_layout(self, width, lengths, units):
        """Center the number/unit pairs, shrinking only for long waits or narrow columns."""
        gap = self.p(6)
        label_widths = [self.queue_unit.measure(unit) + self.p(3) for unit in units]
        for face in self.digits:
            digit = max(map(face.measure, "0123456789"))
            total = sum(lengths)*digit + sum(label_widths) + gap*(len(units)-1)
            if total <= width - self.p(10):
                break
        x = (width-total)//2
        offsets = []
        for length, label_width in zip(lengths, label_widths):
            offsets.append(x + length*digit)
            x += length*digit + label_width + gap
        return face, offsets

    def _paint_time(self, paint, row, left, center, ink, muted, selected):
        parts = row.countdown
        units = self.units[4-len(parts):]
        # Reserve two digits per unit so 10 → 9 does not shift the rest of the clock.
        lengths = tuple(max(2, len(part)) for part in parts)
        face, offsets = self.clock_layout(self.widths[1], lengths, units)
        color = ink
        if row.urgent:
            color = self.selected_urgent if selected else self.urgent
        top = center - self.p(8)
        # Retain four pairs even when the leading units disappear or a row finishes.
        for i in range(4):
            split = left + (offsets[i] if i < len(parts) else 0)
            paint(self.body.create_text, split, top, anchor="e", tags="countdown",
                  text=parts[i] if i < len(parts) else "", font=face, fill=color)
            paint(self.body.create_text, split+self.p(1), top+self.p(2), anchor="w", tags="unit",
                  text=units[i] if i < len(parts) else "", font=self.queue_unit, fill=color if row.urgent else muted)
        y = center + self.p(11)
        paint(self.body.create_text, left + self.widths[1]//2, y, text=row.scheduled,
              font=self.queue_time, fill=muted, tags="time")

    def _paint_status(self, paint, row, middle, center, ink, selected):
        c, p = self.body, self.p
        y = center - p(9) if row.busy or row.has_error else center
        left = middle - (self.status_width + p(21)) // 2
        paint(c.create_image, left, y, anchor="w", tags="status_icon", image=self.icons[row.status])
        failed = row.status in FAILURES
        paint(c.create_text, left+p(21), y, anchor="w", tags="status", text=self.status_text[row.status],
              font=self.queue_name if failed else self.queue_text,
              fill=ink if selected else self.state_ink.get(row.status, self.muted))

        # Keep both items so a lock change only updates this cell.
        visibility = "normal" if row.busy else "hidden"
        left = middle - (self.warning_width + p(21)) // 2
        y = center + p(10)
        paint(c.create_image, left, y, anchor="w", tags="warning_icon",
              image=self.icons["warning"], state=visibility)
        if row.has_error:
            paint(c.create_text, middle, y, anchor="center", text=self.inspect_text,
                  font=self.small, fill=ink if selected else self.alert, state="normal", tags="warning")
        else:
            paint(c.create_text, left+p(21), y, anchor="w", text=self.warning_text if row.busy else "",
                  font=self.emphasis, fill=self.selected_urgent if selected else self.alert,
                  state=visibility, tags="warning")

    def _draw(self, event=None):
        c, p = self.body, self.p
        w, h = c.winfo_width(), c.winfo_height()
        if w <= 1:
            return
        n, page = len(self.rows), self._page()
        self.offset = max(0, min(self.offset, n-page))
        scroll = self.offset, n, page
        if scroll != self._scroll_state:
            if n > page and not self.scroll.winfo_manager():
                self.scroll.grid(row=0, column=1, rowspan=2, sticky="ns")
            elif n <= page and self.scroll.winfo_manager():
                self.scroll.grid_remove()
            self.scroll.set(self.offset / max(1, n), min(1, (self.offset + page) / max(1, n)))
            self._scroll_state = scroll

        visible = self.rows[self.offset:self.offset + page + 1]
        layout = w, h, tuple(self.widths), len(visible), self.empty
        rebuild = layout != self._layout
        if rebuild:
            c.delete("all")
            self._items.clear()
            self._layout = layout
        if not n:
            if rebuild:
                center = h//2
                c.create_image(w//2, center-p(29), image=self.app.ui.icons["empty"])
                c.create_text(w//2, center+p(22), text=self.empty, font=self.app.emphasis, fill=self.ink)
                c.create_text(w//2, center+p(46), text=self.empty_hint, font=self.small, fill=self.muted)
            return

        # Reuse canvas items. A normal tick updates only the seconds digits.
        slots = enumerate(self._items)

        def paint(create, *coords, **options):
            if rebuild:
                self._items.append((create(*coords, **options), coords, options))
            else:
                item_index, (item, position, previous) = next(slots)
                if position != coords:
                    c.coords(item, *coords)
                    self._items[item_index] = (item, coords, previous)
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
            bg = self.highlight if selected else (self.alternate if (i+self.offset) % 2 else self.paper)
            muted = self.highlight_text if selected else self.muted
            ink = self.ink if row.active else self.finished_ink
            if selected:
                ink = self.highlight_text
            paint(c.create_rectangle, 0, y, w, y+self.row_height, fill=bg, outline="", tags="row")
            center = y + self.row_height // 2
            paint(c.create_text, x[1]//2, center, text=row.task_id, font=self.latin, fill=muted)
            self._paint_time(paint, row, x[1], center, ink, muted, selected)
            paint(c.create_line, x[2]-1, y, x[2]-1, y+self.row_height,
                  fill=bg if selected else self.rule)
            paint(c.create_text, x[3]+p(10), center, anchor="w", tags="account", font=self.latin,
                  text=self.fit("latin", row.account, self.widths[3]-p(20)), fill=muted)
            width = self.widths[2] - p(20)
            paint(c.create_text, x[2]+p(10), center-p(10), anchor="w", tags="session",
                  text=self.fit("queue_name", row.session, width), font=self.queue_name, fill=ink)
            paint(c.create_text, x[2]+p(10), center+p(10), anchor="w", tags="message",
                  text=self.fit("queue_text", row.message, width), font=self.queue_text, fill=muted)
            self._paint_status(paint, row, (x[-2]+x[-1])//2, center, ink, selected)
            paint(c.create_line, 0, y+self.row_height-1, w, y+self.row_height-1,
                  fill=bg if selected else self.rule)
