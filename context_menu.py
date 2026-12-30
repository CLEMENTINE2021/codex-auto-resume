"""Compact task popup with native menu commands and keyboard shortcuts."""
import tkinter as tk

from desktop_style import INK, MUTED, SELECT


def _panel(canvas, x, y, w, h, r, color):
    # Repeated points keep the long sides straight between rounded corners.
    return canvas.create_polygon(
        x+r,y, x+w-r,y, x+w-r,y, x+w,y, x+w,y+r, x+w,y+r,
        x+w,y+h-r, x+w,y+h-r, x+w,y+h, x+w-r,y+h, x+w-r,y+h,
        x+r,y+h, x+r,y+h, x,y+h, x,y+h-r, x,y+h-r,
        x,y+r, x,y+r, x,y, x+r,y, smooth=True, fill=color, outline="")


class TaskMenu(tk.Menu):
    """Reuse Tk's menu model. The popup is created only on the first right click."""

    def __init__(self, parent, app):
        super().__init__(parent, tearoff=False, font=app.body)
        self.app = app
        self.popup = None
        self.active_row = None

    def _create_popup(self):
        win = self.popup = tk.Toplevel(self.master)
        win.withdraw()
        win.overrideredirect(True)
        system = self.tk.call("tk", "windowingsystem")
        if system == "win32":
            win.attributes("-transparentcolor", "#ff00fe")
        elif system == "x11":
            win.attributes("-type", "popup_menu")
        c = self.canvas = tk.Canvas(win, bd=0, highlightthickness=0,
                                    background="#ff00fe" if system == "win32" else self.master.paper)
        c.pack()
        c.bind("<Motion>", lambda e: self._highlight(self._row(e)))
        c.bind("<Leave>", lambda e: self._highlight(None))
        win.bind("<ButtonPress>", self._press)
        win.bind("<ButtonRelease-1>", self._release)
        win.bind("<Escape>", self.unpost)
        win.bind("<FocusOut>", self.unpost)
        win.bind("<Delete>", lambda e: self._choose(self.index("end"))
                 if self.entrycget("end", "accelerator") == "Delete" else None)
        for key, step in (("Down", 1), ("Up", -1)):
            win.bind("<" + key + ">", lambda e, delta=step: self._move(delta))
        for key in ("Return", "KP_Enter", "space"):
            win.bind("<" + key + ">", lambda e: self._choose(self.active_row))
        for key, index in (("F2", 0), ("Control-d", 1), ("Control-c", 2)):
            win.bind("<" + key + ">", lambda e, i=index: self._choose(i))

    def _draw(self, x, y):
        c, p = self.canvas, self.app.p
        c.delete("all")
        self.active_row = None
        self.rows = {}
        font, small = self.app.body, self.app.small
        line = max(p(29), font.metrics("linespace") + p(8))
        pad = p(4)
        cursor, width = pad, p(175)
        for i in range(self.index("end") + 1):
            if self.type(i) == "separator":
                cursor += p(7)
                continue
            label = self.entrycget(i, "label")
            accel = self.entrycget(i, "accelerator")
            width = max(width, p(65) + font.measure(label) + small.measure(accel))
            self.rows[i] = cursor
            cursor += line
        height = cursor + pad
        # Keep the shadow inside the screen but outside the clickable menu.
        self.panel_size = width, height
        dx, dy = p(4), p(5)
        outer_w, outer_h = width + dx, height + dy
        c.configure(width=outer_w, height=outer_h)
        x = max(0, min(x, self.winfo_screenwidth()-outer_w))
        y = max(0, min(y, self.winfo_screenheight()-outer_h))
        r = p(7)
        if self.tk.call("tk", "windowingsystem") == "x11":
            # X11 has no transparent-color attribute. Match the exposed
            # corner pixels to the queue row directly beneath each edge.
            body = self.master.body
            for edge in (0, outer_h-r-dy):
                row_y = y + edge + (r+dy)//2 - body.winfo_rooty()
                for item in body.find_overlapping(0, row_y, 1, row_y):
                    if "row" in body.gettags(item):
                        c.create_rectangle(0, edge, outer_w, edge+r+dy, fill=body.itemcget(item, "fill"), outline="")
                        break
        _panel(c, dx, dy, width, height, r, "#8c95a3")
        _panel(c, dx-p(1), dy-p(1), width, height, r, "#555e6c")
        _panel(c, 0, 0, width, height, r, "#536174")
        _panel(c, 1, 1, width-2, height-2, r-1, "white")
        _panel(c, 2, 2, width-4, height-4, r-2, "#f0f1f4")
        self.selection = _panel(c, pad, 0, width-2*pad, line, p(5), SELECT)
        self.selection_y = 0
        c.itemconfigure(self.selection, state="hidden")
        self.line = line
        self.ready = []
        for i, top in self.rows.items():
            if i and i-1 not in self.rows:
                c.create_line(p(9), top-p(4), width-p(9), top-p(4), fill="#a8afba")
                c.create_line(p(9), top-p(4)+1, width-p(9), top-p(4)+1, fill="white")
            enabled = self.entrycget(i, "state") != "disabled"
            if enabled:
                self.ready.append(i)
            mid = top + line//2
            icon = self.entrycget(i, "image")
            if icon:
                c.create_image(p(10), mid, image=icon, anchor="w")
            c.create_text(p(34), mid, anchor="w", font=font, text=self.entrycget(i, "label"),
                          fill=INK if enabled else MUTED, tags=f"label{i}")
            c.create_text(width-p(12), mid, anchor="e", font=small, text=self.entrycget(i, "accelerator"),
                          fill=MUTED, tags=f"key{i}")
        return outer_w, outer_h, x, y

    def tk_popup(self, x, y, entry=""):
        if self.tk.call("tk", "windowingsystem") == "aqua":
            return super().tk_popup(x, y, entry)
        if self.popup is None:
            self._create_popup()
        w, h, x, y = self._draw(x, y)
        win = self.popup
        win.geometry(f"{w}x{h}+{x}+{y}")
        win.deiconify()
        win.lift()
        win.update_idletasks()
        try:
            win.grab_set_global()
        except tk.TclError:
            win.grab_set()
        win.focus_force()

    def unpost(self, event=None):
        if self.popup is None:
            return super().unpost()
        if self.popup.state() != "withdrawn":
            self.popup.grab_release()
            self.popup.withdraw()
            if event is None or event.type != tk.EventType.FocusOut:
                self.master.body.focus_set()

    def _inside_panel(self, event):
        width, height = self.panel_size
        return event.widget == self.canvas and 0 <= event.x < width and 0 <= event.y < height

    def _row(self, event):
        if self._inside_panel(event):
            return next((i for i in self.ready if self.rows[i] <= event.y < self.rows[i]+self.line), None)

    def _highlight(self, i):
        old = self.active_row
        if old == i:
            return
        c = self.canvas
        if old is not None:
            c.itemconfigure(f"label{old}", fill=INK)
            c.itemconfigure(f"key{old}", fill=MUTED)
        self.active_row = i
        if i is None:
            c.itemconfigure(self.selection, state="hidden")
        else:
            c.move(self.selection, 0, self.rows[i] - self.selection_y)
            self.selection_y = self.rows[i]
            c.itemconfigure(self.selection, state="normal")
            c.itemconfigure(f"label{i}", fill="white")
            c.itemconfigure(f"key{i}", fill="#e4efff")

    def _move(self, step):
        if self.ready:
            index = self.ready.index(self.active_row) if self.active_row is not None else (-1 if step > 0 else 0)
            self._highlight(self.ready[(index+step) % len(self.ready)])

    def _choose(self, i):
        if i in self.ready:
            self.unpost()
            self.invoke(i)

    def _press(self, event):
        if event.num != 1 or not self._inside_panel(event):
            self.unpost()

    def _release(self, event):
        if event.widget == self.canvas:
            self._choose(self._row(event))
