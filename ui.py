"""
ui.py - kleine Sammlung eigener Widgets fuer ein modernes, dunkles Erscheinungsbild.

Tkinter bringt von Haus aus nur die klassischen 3D-Bedienelemente mit. Die hier
gebauten Widgets zeichnen sich selbst auf einem Canvas: abgerundete Ecken,
flache Flaechen, Hover-Zustaende.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk, font as tkfont

# ------------------------------------------------------------- Farbwelt ----

C = {
    "bg":        "#15181e",
    "surface":   "#1d212a",
    "surface2":  "#252b36",
    "surface3":  "#2f3646",
    "border":    "#333b49",
    "border2":   "#3f4859",
    "text":      "#e9edf4",
    "muted":     "#98a2b3",
    "faint":     "#6b7382",
    "accent":    "#4c8dff",
    "accent2":   "#6ba3ff",
    "accent_dk": "#3a72d8",
    "on_accent": "#ffffff",
    "good":      "#4ec98a",
    "warn":      "#e8a33d",
    "bad":       "#e2664f",
    "tile":      "#232833",
    "tileimg":   "#f2f4f8",
}

FONT = "Segoe UI"


def fonts() -> dict:
    return {
        "base":   (FONT, 10),
        "small":  (FONT, 9),
        "tiny":   (FONT, 8),
        "semi":   (FONT + " Semibold", 10),
        "h1":     (FONT + " Semibold", 14),
        "h2":     (FONT + " Semibold", 11),
        "label":  (FONT + " Semibold", 8),
    }


def rr_points(x0, y0, x1, y1, r):
    return [
        x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r,
        x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
        x0, y1, x0, y1 - r, x0, y0 + r, x0, y0,
    ]


def draw_rr(cv: tk.Canvas, x0, y0, x1, y1, r, **kw):
    return cv.create_polygon(rr_points(x0, y0, x1, y1, r), smooth=True, splinesteps=16, **kw)


def truncate(text: str, f, max_px: int) -> str:
    if f.measure(text) <= max_px:
        return text
    ell = "…"
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi) // 2
        if f.measure(text[:mid] + ell) <= max_px:
            lo = mid + 1
        else:
            hi = mid
    return text[:max(0, lo - 1)] + ell


# --------------------------------------------------------------- Button ----

class Button(tk.Canvas):
    """Flacher Knopf mit abgerundeten Ecken."""

    PAD_X = 15
    HEIGHT = 34

    def __init__(self, master, text="", command=None, kind="ghost",
                 width=None, height=None, icon=False, tooltip=None):
        self.kind = kind
        self.command = command
        self._text = text
        self._enabled = True
        self._hover = False
        self._press = False

        self.f = tkfont.Font(family=FONT, size=10,
                             weight="bold" if kind == "primary" else "normal")
        h = height or self.HEIGHT
        w = width or (self.f.measure(text) + 2 * self.PAD_X)
        if icon:
            w = width or h

        super().__init__(master, width=w, height=h, highlightthickness=0,
                         bd=0, bg=self._parent_bg(master))
        self._cw, self._ch = w, h
        self._draw()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    @staticmethod
    def _parent_bg(master):
        try:
            return master.cget("bg")
        except tk.TclError:
            try:
                return ttk.Style().lookup(master.winfo_class(), "background") or C["surface"]
            except Exception:
                return C["surface"]

    def _colors(self):
        if not self._enabled:
            if self.kind == "subtle":
                return "", C["faint"], ""
            return C["surface2"], C["faint"], C["border"]
        if self.kind == "primary":
            fill = C["accent_dk"] if self._press else (C["accent2"] if self._hover else C["accent"])
            return fill, C["on_accent"], fill
        if self.kind == "subtle":
            if self._press or self._hover:
                return C["surface3"], C["text"], C["surface3"]
            return "", C["muted"], ""
        fill = C["surface3"] if (self._hover or self._press) else C["surface2"]
        return fill, C["text"], C["border2"]

    def _draw(self):
        self.delete("all")
        fill, fg, outline = self._colors()
        r = 8
        if fill:
            draw_rr(self, 1, 1, self._cw - 1, self._ch - 1, r,
                    fill=fill, outline=outline or fill)
        elif outline:
            draw_rr(self, 1, 1, self._cw - 1, self._ch - 1, r, fill="", outline=outline)
        self.create_text(self._cw // 2, self._ch // 2 + 1, text=self._text,
                         fill=fg, font=self.f)

    def _on_enter(self, _e):
        self._hover = True
        self._draw()

    def _on_leave(self, _e):
        self._hover = self._press = False
        self._draw()

    def _on_press(self, _e):
        if self._enabled:
            self._press = True
            self._draw()

    def _on_release(self, _e):
        was = self._press
        self._press = False
        self._draw()
        if was and self._enabled and self.command:
            self.command()

    def set_text(self, t: str):
        self._text = t
        need = self.f.measure(t) + 2 * self.PAD_X
        if need != self._cw and self.kind != "icon":
            self._cw = need
            self.configure(width=need)
        self._draw()

    def set_enabled(self, flag: bool):
        if flag != self._enabled:
            self._enabled = flag
            self._draw()


# ------------------------------------------------------------ Checkbox -----

class CheckRow(tk.Canvas):
    """Zeile mit eigener Checkbox, optionalem Hinweistext rechts."""

    def __init__(self, master, text, variable: tk.BooleanVar, hint="", command=None,
                 width=286, bg=None):
        self.var = variable
        self.command = command
        self._text = text
        self._hint = hint
        self._enabled = True
        self._hover = False
        self.f = tkfont.Font(family=FONT, size=10)
        self.fh = tkfont.Font(family=FONT, size=8)
        bg = bg or C["surface"]
        super().__init__(master, width=width, height=30, highlightthickness=0, bd=0, bg=bg)
        self._cw = width
        self._draw()
        self.bind("<Button-1>", self._toggle)
        self.bind("<Enter>", lambda e: (setattr(self, "_hover", True), self._draw()))
        self.bind("<Leave>", lambda e: (setattr(self, "_hover", False), self._draw()))

    def _draw(self):
        self.delete("all")
        on = bool(self.var.get())
        if not self._enabled:
            box_fill = C["surface2"]
            box_line = C["border"]
            fg = C["faint"]
        elif on:
            box_fill = C["accent"]
            box_line = C["accent"]
            fg = C["text"]
        else:
            box_fill = C["surface2"]
            box_line = C["border2"] if not self._hover else C["accent"]
            fg = C["text"] if self._hover else C["muted"]

        draw_rr(self, 2, 6, 20, 24, 5, fill=box_fill, outline=box_line)
        if on:
            col = C["on_accent"] if self._enabled else C["faint"]
            self.create_line(6, 15, 10, 19, 16, 10, fill=col, width=2,
                             capstyle="round", joinstyle="round")
        self.create_text(30, 15, text=self._text, fill=fg, font=self.f, anchor="w")
        if self._hint:
            self.create_text(self._cw - 2, 16, text=self._hint, fill=C["faint"],
                             font=self.fh, anchor="e")

    def _toggle(self, _e=None):
        if not self._enabled:
            return
        self.var.set(not self.var.get())
        self._draw()
        if self.command:
            self.command()

    def set_enabled(self, flag: bool, hint: str | None = None):
        self._enabled = flag
        if hint is not None:
            self._hint = hint
        self._draw()

    def refresh(self):
        self._draw()


# ----------------------------------------------------------- Textfelder ----

class Entry(tk.Frame):
    """Eingabefeld mit flachem, dunklem Rahmen und Platzhalter."""

    def __init__(self, master, textvariable, placeholder="", width=220, on_change=None):
        super().__init__(master, bg=C["border2"], highlightthickness=0, bd=0)
        inner = tk.Frame(self, bg=C["surface2"])
        inner.pack(padx=1, pady=1, fill="both", expand=True)
        self.var = textvariable
        self.entry = tk.Entry(inner, textvariable=textvariable, bd=0, relief="flat",
                              bg=C["surface2"], fg=C["text"], insertbackground=C["accent"],
                              font=(FONT, 10), highlightthickness=0)
        self.entry.pack(fill="both", expand=True, padx=9, pady=6)
        self.configure(width=width, height=32)
        self.pack_propagate(False)
        self._ph = placeholder
        self._ph_id = None
        if placeholder:
            self.ph_lbl = tk.Label(inner, text=placeholder, bg=C["surface2"],
                                   fg=C["faint"], font=(FONT, 10))
            self.ph_lbl.bind("<Button-1>", lambda e: self.entry.focus_set())
            self._sync_ph()
            textvariable.trace_add("write", lambda *a: (self._sync_ph(),
                                                        on_change() if on_change else None))
        elif on_change:
            textvariable.trace_add("write", lambda *a: on_change())

    def _sync_ph(self):
        if not self._ph:
            return
        if self.var.get():
            self.ph_lbl.place_forget()
        else:
            self.ph_lbl.place(x=10, y=6)


# ---------------------------------------------------------- ttk-Styling ----

def style_ttk(root: tk.Misc):
    """Comboboxen, Scrollbars und Fortschrittsbalken dunkel einfaerben."""
    s = ttk.Style(root)
    try:
        s.theme_use("clam")
    except tk.TclError:
        pass

    s.configure(".", background=C["bg"], foreground=C["text"], font=(FONT, 10))
    s.configure("TFrame", background=C["bg"])
    s.configure("Surface.TFrame", background=C["surface"])
    s.configure("TLabel", background=C["bg"], foreground=C["text"])

    s.configure("TCombobox",
                fieldbackground=C["surface2"], background=C["surface2"],
                foreground=C["text"], arrowcolor=C["muted"],
                bordercolor=C["border2"], lightcolor=C["surface2"],
                darkcolor=C["surface2"], selectbackground=C["surface2"],
                selectforeground=C["text"], padding=4)
    s.map("TCombobox",
          fieldbackground=[("readonly", C["surface2"])],
          background=[("readonly", C["surface2"]), ("active", C["surface3"])],
          bordercolor=[("focus", C["accent"]), ("hover", C["border2"])],
          arrowcolor=[("active", C["text"])])
    root.option_add("*TCombobox*Listbox.background", C["surface2"])
    root.option_add("*TCombobox*Listbox.foreground", C["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", C["accent"])
    root.option_add("*TCombobox*Listbox.selectForeground", C["on_accent"])
    root.option_add("*TCombobox*Listbox.borderWidth", 0)
    root.option_add("*TCombobox*Listbox.font", (FONT, 10))

    s.configure("Vertical.TScrollbar", troughcolor=C["surface"], background=C["surface3"],
                bordercolor=C["surface"], arrowcolor=C["muted"], relief="flat",
                lightcolor=C["surface3"], darkcolor=C["surface3"], width=11)
    s.map("Vertical.TScrollbar", background=[("active", C["border2"])])

    s.configure("Thin.Horizontal.TProgressbar", troughcolor=C["surface2"],
                background=C["accent"], bordercolor=C["surface2"],
                lightcolor=C["accent"], darkcolor=C["accent"], thickness=6)

    # Dialoge (messagebox) etwas anpassen - wirkt nur teilweise, ist aber besser als nichts
    root.option_add("*Dialog.msg.font", (FONT, 10))
