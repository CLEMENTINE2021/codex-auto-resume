"""Shared Win9x-style chrome using Tk's built-in, keyboard-accessible controls."""

from math import hypot
import tkinter as tk
from tkinter import font, ttk

from queue_icons import checkbox_icons, status_icons, tool_icons

SILVER = "#c0c0c0"
FACE = "#d6d8dc"
INK = "#142337"
MUTED = "#536276"
PRIMARY = "#123f88"
SELECT = "#154da6"
GREEN = "#10673e"
RED = "#ac261b"
BLUE = "#185bb3"
STRIPE = "#f6f8fb"


def _bevel(root, fill, top, left, bottom, right, *, radius=0, offset=(0, 0)):
    """Rasterize a small nine-slice tile once. Tk stretches the flat center."""
    dx, dy = offset
    w, h = 32 + 2*radius, 22 + 2*radius
    image = tk.PhotoImage(master=root, width=w+dx, height=h+dy)
    shade = "#555e6c"
    colors = {c: tuple(v // 257 for v in root.winfo_rgb(c))
              for c in (FACE, fill, top, left, bottom, right, shade)}

    def mix(a, b, fraction):
        if fraction <= 0:
            return a
        if fraction >= 1:
            return b
        return "#%02x%02x%02x" % tuple(round(u+(v-u)*fraction) for u, v in zip(colors[a], colors[b]))

    def depth(x, y):
        # Signed distance from the rounded edge, sampled at the pixel center.
        u, v = min(x, w-1-x), min(y, h-1-y)
        if min(u, v) < 0:
            return 0
        if max(u, v) >= radius:
            return min(u, v) + 1
        return radius + .5 - hypot(radius-u-.5, radius-v-.5)

    def pixel(x, y):
        d = depth(x, y)
        if d >= 3:
            return fill
        light = min(x, y) < min(w-1-x, h-1-y)
        outer, inner = (top, left) if light else (right, bottom)
        if d >= 2:
            return mix(inner, fill, d-2)
        if d >= 1:
            return mix(outer, inner, d-1)
        shadow = depth(x-dx, y-dy) if dx or dy else 0
        if d <= 0:
            return mix(FACE, shade, shadow)
        return mix(shade if shadow > .5 else FACE, outer, d)

    image.put([[pixel(x, y) for x in range(w+dx)] for y in range(h+dy)])
    return image


class DesktopStyle:
    def __init__(self, app):
        root, p = app.root, app.p
        self.icons = tool_icons(root, p)
        self.states = status_icons(root, p(16))
        # Keep the images alive across picker closes. Tk images must not
        # be collected by a worker thread while loading the next dialog.
        self.checkboxes = checkbox_icons(root, p(14), p(6))
        self.checkboxes["saved"] = self.states["done"]
        for key, state in (("edit", "editing"), ("refresh", "retrying")):
            padded = tk.PhotoImage(master=root, width=p(16)+p(5), height=p(16))
            padded.tk.call(padded, "copy", self.states[state])
            self.icons[key] = padded
        root.iconphoto(True, self.icons["terminal"])
        root.configure(background=SILVER)
        root.option_add("*Toplevel.background", SILVER)
        root.option_add("*Listbox.background", "white")
        root.option_add("*Listbox.foreground", INK)
        root.option_add("*Listbox.selectBackground", SELECT)
        root.option_add("*Listbox.selectForeground", "white")
        self.title = font.Font(root=root, family=app.content_family, size=-p(17), weight="bold")
        self.clock = font.Font(root=root, family=app.number_family, size=-p(16), weight="bold")
        self.banner = self._banner(root, p)
        self.accent = self._accent(root, p)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", font=app.body, background=FACE, foreground=INK, bordercolor="#858e9a",
                        darkcolor="#a2a7af", lightcolor="white", troughcolor="#eaecef",
                        selectbackground=SELECT, selectforeground="white", focuscolor=PRIMARY)
        style.configure("Chrome.TFrame", background=SILVER)
        style.configure("Toolbar.TFrame", borderwidth=1, relief="raised")
        style.configure("Inset.TFrame", borderwidth=2, relief="sunken", bordercolor="#707986",
                        lightcolor="white", darkcolor="#808894")
        style.configure("TCheckbutton", indicatorbackground="white", indicatormargin=p(4), indicatorsize=p(13))
        style.map("TCheckbutton", background=[("active", FACE)])
        style.configure("Treeview", font=app.small, rowheight=p(27), foreground=INK,
                        background="white", fieldbackground="white", borderwidth=0)
        style.map("Treeview", foreground=[("selected", "white")], background=[("selected", SELECT)])
        style.configure("Treeview.Heading", font=app.small, padding=(p(6), p(4)), background=FACE)
        style.configure("TScrollbar", arrowsize=p(14), gripcount=3)
        for control in ("TSpinbox", "TEntry", "TCombobox"):
            style.configure(control, fieldbackground="white", padding=p(4), arrowsize=p(14),
                            lightcolor="#848b96", darkcolor="white", bordercolor="#717b89")
            style.map(control, fieldbackground=[("readonly", "white")],
                      bordercolor=[("focus", SELECT)], lightcolor=[("focus", "#96b4e1")])
        style.map("Account.TCombobox", foreground=[("readonly", INK)],
                  selectforeground=[("readonly", INK)], selectbackground=[("readonly", "white")])

        # The offset belongs to the tile, so pressing a button never reflows the toolbar.
        radius = p(4)
        shadow = (p(1), p(2))
        self.raised = _bevel(root, FACE, "white", "#e9ebef", "#89919c", "#424a55", radius=radius, offset=shadow)
        self.hover = _bevel(root, "#e5ecfa", "white", "#f6fbff", "#7590bc", "#33486d", radius=radius, offset=shadow)
        self.down = _bevel(root, "#bdc7d4", "#454e5c", "#818a97", "#e0e4ec", "white", radius=radius)
        self.active = _bevel(root, SELECT, "#092553", "#0c3576", "#759fdf", "white", radius=radius)
        self.action = _bevel(root, SELECT, "#7caaf0", "#386aba", "#0b357d", "#092757", radius=radius, offset=shadow)
        self.hot = _bevel(root, "#2064c6", "#91bdff", "#417bd4", "#104999", "#092757", radius=radius, offset=shadow)
        self.head = _bevel(root, "#dfe2e7", "white", "#dfe2e7", "#dfe2e7", "#969da8")
        self.inset = _bevel(root, "#bac2cf", "#555e6c", "#8692a3", "white", "white", radius=radius)
        for name, normal, hovered, pressed in (
            ("TButton", self.raised, self.hover, self.down),
            ("Action.TButton", self.action, self.hot, self.active),
            ("Choice.TRadiobutton", self.raised, self.hover, self.active),
            ("Language.Choice.TRadiobutton", self.raised, self.hover, self.inset),
        ):
            element = name + ".surface"
            style.element_create(element, "image", normal, ("disabled", self.raised),
                                 ("pressed", pressed), ("selected", pressed),
                                 ("active", hovered), border=radius+max(shadow),
                                 padding=(2, 2, 2+shadow[0], 2+shadow[1]), sticky="nsew")
            style.layout(name, [(element, {"sticky": "nsew", "children": [
                ("Button.focus", {"sticky": "nsew", "children": [
                    ("Button.padding", {"sticky": "nsew", "children": [
                        ("Button.label", {"sticky": "nsew"})]})]})]})])
            primary = name == "Action.TButton"
            style.configure(name, padding=(p(9), p(4)), anchor="center", width=0,
                            font=app.emphasis if primary else app.body,
                            foreground="white" if primary else INK, focuscolor="white" if primary else PRIMARY)
            pressed_ink = "white" if pressed is self.active else INK
            style.map(name, foreground=[("disabled", "#626b76"), ("selected", pressed_ink),
                                        ("pressed", pressed_ink)],
                      focuscolor=[("selected", pressed_ink)])
        style.configure("Small.TButton", padding=(p(6), p(2)), font=app.small)
        style.configure("Language.Choice.TRadiobutton", padding=(p(9), p(3)), font=app.small)
        style.element_create("Column.surface", "image", self.head, border=2, sticky="nsew")
        style.layout("Column.TLabel", [("Column.surface", {"sticky": "nsew", "children": [
            ("Label.padding", {"sticky": "nsew", "children": [
                ("Label.label", {"sticky": "nsew"})]})]})])
        style.configure("Column.TLabel", font=app.small, padding=(p(9), p(4)))
        style.configure("Status.TLabel", background=FACE, relief="sunken", borderwidth=1,
                        padding=(p(6), p(3)))

    @staticmethod
    def _banner(root, p):
        # Render once. The blue at the end continues across larger windows.
        width = p(420)
        ramp = tk.PhotoImage(master=root, width=width, height=1)
        start, end = (10, 33, 100), (24, 91, 179)
        ramp.put((tuple("#%02x%02x%02x" % tuple(a + round((b-a)*i/width) for a, b in zip(start, end))
                        for i in range(width)),))
        return ramp.zoom(1, p(40))

    @staticmethod
    def _accent(root, p):
        # Two diagonal stripes in a dithered tint. Scale once on startup.
        dot = p(2)
        w, h = round(p(240)/dot), (p(40)+dot-1)//dot
        pattern = tk.PhotoImage(master=root, width=w, height=h)

        def shade(x, y):
            if (x+y) % 2:
                return BLUE
            t = (x + .75*y)/w
            if t < .66:
                return "#%02x%02x%02x" % (24+int(16*t), 91+int(20*t), 179+int(20*t))
            if .70 <= t < .80 or .85 <= t < .93:
                return "#396fcf"
            return BLUE

        pattern.put(tuple(tuple(shade(x, y) for x in range(w)) for y in range(h)))
        return pattern.zoom(dot)

    def heading(self, parent, app, title):
        p = app.p
        band = tk.Canvas(parent, background=BLUE, height=p(40), width=1, highlightthickness=0, bd=0)
        band.pack(fill="x", padx=2, pady=(2, 0))
        band.create_image(0, 0, image=self.banner, anchor="nw")
        band.create_image(0, 0, image=self.accent, anchor="ne", tags="accent")
        band.create_image(p(10), p(20), image=self.icons["terminal"], anchor="w")
        band.create_text(p(44), p(20), text=title, anchor="w", fill="white", font=self.title, tags="title")
        clock = tk.Label(band, textvariable=app.local_time, font=self.clock, bg="#0a306f", fg="white",
                         padx=p(8), pady=p(2), bd=1, relief="sunken")
        clock.place(relx=1, x=-p(10), rely=.5, anchor="e")
        band.create_text(0, p(20), text=app.t("local"), anchor="e", fill="#ecf5ff",
                         font=app.small, tags="local")

        def align(event):
            band.coords("local", event.width - clock.winfo_reqwidth() - p(19), p(20))
            band.coords("accent", event.width - p(170), 0)

        band.bind("<Configure>", align)
        return band
