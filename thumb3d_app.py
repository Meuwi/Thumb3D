"""
Thumb3D - Vorschaubilder fuer 3D-Druckdateien
=============================================
Rendert Vorschaubilder aus STL / 3MF / OBJ oder uebernimmt ein eigenes Bild
(Datei, Zwischenablage, Drag & Drop) und legt es dort ab, wo man es braucht.

Version 2.4
  * 3MF: eigenes Bild wird ungeschnitten eingebettet (nicht mehr auf ein Quadrat
    zugeschnitten); PNG daneben bleibt quadratisch

Version 2.3
  * 3MF: alle drei MakerWorld-Titelbilder werden 680x510 gross geschrieben

Version 2.2
  * 3MF: die MakerWorld-Titelbilder (Auxiliaries/.thumbnails) werden in den
    Originalgroessen 240x180 / 680x510 / 251x188 geschrieben

Version 2.1
  * 3MF: Titelbilder und das Ziel der Thumbnail-Beziehung werden mit ersetzt

Version 2.0
  * Dateitypen einzeln an-/abwaehlbar, auffaelliger Update-Hinweis

Version 1.9
  * Update-Hinweis: prueft bei GitHub, ob eine neuere Version da ist

Version 1.8
  * richtiger Windows-Installer (Setup.exe), Update per Drueberinstallieren

Version 1.7
  * Rueckgaengig-Verlauf bleibt ueber Sitzungen hinweg erhalten (Fenster "Verlauf")

Version 1.6
  * Rueckgaengig: jeder Speichervorgang laesst sich komplett zurueckdrehen
  * Bild laesst sich waehlen, ohne vorher eine Kachel anzuklicken

Version 1.5
  * 3MF: auch das Plattenbild (Metadata/plate_*.png) wird ersetzt - erst dadurch
    zeigen Bambu Studio, Orca und der Windows-Explorer das neue Bild
  * Speichern laeuft im Hintergrund und wartet geduldig auf gesperrte Dateien
  * Dateityp-Filter (z.B. nur 3MF / ohne STL)
  * Haekchen in jeder Kachel - Auswahl ohne Tastenkombination
  * ein geladenes Bild bleibt stehen, bis es gespeichert oder verworfen wird
  * Explorer-Rechtsklick "Vorschaubild erzeugen" ein-/ausschaltbar
  * dunkle, flache Oberflaeche mit eigenen Widgets
  * einzelne Dateien oeffnen, nicht nur Ordner
  * Drag & Drop: 3D-Dateien ins Fenster, Bilder direkt auf eine Kachel
  * Speicherziele zeigen klar, fuer welche Datei(en) sie gelten
"""

from __future__ import annotations

import json
import os
import queue
import re
import shutil
import sys
import threading
import traceback
import webbrowser
from datetime import datetime, timedelta

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, font as tkfont

from PIL import Image, ImageTk, ImageDraw

import mesh3d
from mesh3d import (
    SUPPORTED_ALL, SUPPORTED_MESH, SUPPORTED_GCODE,
    PRESET_COLORS, BG_PRESETS,
)
import ui
from ui import C, Button, CheckRow, Entry, draw_rr, truncate, FONT

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    HAS_DND = True
except Exception:
    HAS_DND = False
    DND_FILES = None

APP_NAME = "Thumb3D"
APP_VERSION = "2.4"

# GitHub-Repository fuer die Update-Pruefung, z.B. "meuwi/Thumb3D".
# Leer = das Programm sucht von sich aus nicht nach Updates.
DEFAULT_REPO = "Meuwi/Thumb3D"
IS_WINDOWS = os.name == "nt"

TILE_W, TILE_H = 170, 206
IMG_BOX = 146
PAGE_SIZE = 60
MAX_FILES = 100_000
SIZES = [128, 256, 320, 512, 768, 1024]
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif", ".tif", ".tiff")

SKIP_DIRS = {
    "$recycle.bin", "system volume information", "node_modules",
    "__pycache__", "windows", "$windows.~bt", "appdata",
}

# Welche Dateitypen die Liste zeigt. Jede Gruppe hat ein eigenes Haekchen in
# der Leiste; die Auswahl wird in den Einstellungen gemerkt.
TYPE_GROUPS: tuple[tuple[str, tuple[str, ...], int], ...] = (
    ("3MF",   (".3mf",),       74),
    ("STL",   (".stl",),       72),
    ("OBJ",   (".obj",),       72),
    ("GCODE", SUPPORTED_GCODE, 90),
)
TYPE_NAMES = tuple(n for n, _e, _w in TYPE_GROUPS)

# Uebersetzung der alten Auswahl (Version 1.9 und aelter) auf die neuen Gruppen
LEGACY_TYPES = {
    "Alle Typen":  list(TYPE_NAMES),
    "nur 3MF":     ["3MF"],
    "nur STL":     ["STL"],
    "nur OBJ":     ["OBJ"],
    "nur GCODE":   ["GCODE"],
    "3MF + GCODE": ["3MF", "GCODE"],
    "ohne STL":    ["3MF", "OBJ", "GCODE"],
}


def exts_for(names) -> tuple[str, ...]:
    """Dateiendungen zu einer Liste von Gruppennamen."""
    out: list[str] = []
    chosen = set(names or ())
    for name, exts, _w in TYPE_GROUPS:
        if name in chosen:
            out.extend(exts)
    return tuple(out)


def groups_for(path: str) -> str | None:
    """Zu welcher Gruppe gehoert diese Datei?"""
    low = path.lower()
    for name, exts, _w in TYPE_GROUPS:
        if low.endswith(exts):
            return name
    return None


# ------------------------------------------------------------- Settings ----

def config_dir() -> str:
    base = (os.environ.get("APPDATA") or os.path.expanduser("~")) if IS_WINDOWS \
        else os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, APP_NAME)
    os.makedirs(d, exist_ok=True)
    return d


DEFAULTS = {
    "folder": "", "recursive": True, "size": 512, "color": "Orange",
    "background": "Hell (Verlauf)", "shadow": True, "azimuth": 35.0, "elevation": 25.0,
    "save_png": True, "save_embed": True, "save_folder_icon": False,
    "png_suffix": "", "quality": 3,
    "update_repo": DEFAULT_REPO, "update_check": True,
    "show_types": list(TYPE_NAMES),
}


def load_settings() -> dict:
    s = dict(DEFAULTS)
    saved: dict = {}
    try:
        with open(os.path.join(config_dir(), "settings.json"), encoding="utf-8") as fh:
            saved = json.load(fh)
        s.update(saved)
    except Exception:
        pass

    # Alte Einstellung "types" (Dropdown bis Version 1.9) auf die neuen
    # Haekchen uebertragen - aber nur, wenn noch keine neuen gespeichert sind.
    if not isinstance(saved.get("show_types"), list):
        s["show_types"] = LEGACY_TYPES.get(str(saved.get("types", "")), list(TYPE_NAMES))
    s["show_types"] = [n for n in s["show_types"] if n in TYPE_NAMES]
    return s


def save_settings(s: dict) -> None:
    try:
        with open(os.path.join(config_dir(), "settings.json"), "w", encoding="utf-8") as fh:
            json.dump(s, fh, indent=2)
    except Exception:
        pass


# ------------------------------------------------------- Datei-Werkzeuge ---

def sidecar_path(p: str, suffix: str = "") -> str:
    return os.path.splitext(p)[0] + suffix + ".png"


def find_existing_thumb(p: str, suffix: str = "") -> str | None:
    base = os.path.splitext(p)[0]
    for cand in (base + suffix + ".png", base + ".png", base + "_thumb.png",
                 base + ".jpg", base + ".jpeg", base + ".webp"):
        try:
            if os.path.isfile(cand):
                return cand
        except OSError:
            pass
    return None


def open_image(path: str) -> Image.Image | None:
    try:
        with Image.open(path) as im:
            im.load()
            return im.convert("RGBA")
    except Exception:
        return None


def walk_files(folder, recursive, stop, on_progress=None):
    out, truncated, stack, seen = [], False, [folder], 0
    while stack:
        if stop.is_set():
            break
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    if stop.is_set():
                        break
                    try:
                        if e.is_dir(follow_symlinks=False):
                            n = e.name.lower()
                            if recursive and not n.startswith(".") and n not in SKIP_DIRS:
                                stack.append(e.path)
                        elif e.is_file(follow_symlinks=False) and \
                                e.name.lower().endswith(SUPPORTED_ALL):
                            out.append(e.path)
                            if len(out) >= MAX_FILES:
                                truncated = True
                                stack.clear()
                                break
                    except OSError:
                        continue
        except (OSError, PermissionError):
            continue
        seen += 1
        if on_progress and seen % 25 == 0:
            on_progress(len(out))
    out.sort(key=lambda p: (os.path.dirname(p).lower(), os.path.basename(p).lower()))
    return out, truncated


def set_folder_thumbnail(folder: str, img: Image.Image) -> None:
    ico = os.path.join(folder, "folder.ico")
    base = img.convert("RGBA")
    if base.width != 256:
        base = base.resize((256, 256), Image.LANCZOS)
    base.save(ico, format="ICO",
              sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    ini = os.path.join(folder, "desktop.ini")
    with open(ini, "w", encoding="utf-8") as fh:
        fh.write("[.ShellClassInfo]\r\nIconResource=folder.ico,0\r\n"
                 "IconFile=folder.ico\r\nIconIndex=0\r\n"
                 "[ViewState]\r\nMode=\r\nVid=\r\nFolderType=Generic\r\n")
    if IS_WINDOWS:
        import ctypes
        sa = ctypes.windll.kernel32.SetFileAttributesW
        sa(ini, 0x2 | 0x4)
        sa(ico, 0x2)
        sa(folder, 0x1)


def can_embed(path: str) -> bool:
    return path.lower().endswith((".3mf",) + SUPPORTED_GCODE)


def shell_refresh(paths) -> None:
    """Windows-Explorer bitten, seine Miniaturansichten neu zu holen."""
    if not IS_WINDOWS:
        return
    try:
        import ctypes
        SHCNE_UPDATEITEM, SHCNE_UPDATEDIR, SHCNF_PATHW = 0x2000, 0x1000, 0x0005
        shell = ctypes.windll.shell32
        dirs = set()
        for p in paths:
            shell.SHChangeNotify(SHCNE_UPDATEITEM, SHCNF_PATHW,
                                 ctypes.c_wchar_p(p), None)
            dirs.add(os.path.dirname(p))
        for d in dirs:
            shell.SHChangeNotify(SHCNE_UPDATEDIR, SHCNF_PATHW,
                                 ctypes.c_wchar_p(d), None)
    except Exception:
        pass


def apply_image(path, img, suffix, do_png, do_embed, do_folder, stash=None, embed_img=None):
    """Bild ablegen. `stash(pfad)` sichert vorher den bisherigen Zustand."""
    done, errs = [], []
    keep = stash or (lambda p: None)
    if do_png:
        try:
            out = sidecar_path(path, suffix)
            keep(out)
            img.convert("RGBA").save(out, "PNG", optimize=True)
            done.append("PNG")
        except Exception as e:
            errs.append(f"PNG: {e}")
    if do_embed and can_embed(path):
        try:
            keep(path)
            if path.lower().endswith(".3mf"):
                mesh3d.embed_3mf_thumbnail(path, embed_img or img)
                done.append("3MF")
            else:
                mesh3d.embed_gcode_thumbnail(path, img)
                done.append("GCODE")
        except Exception as e:
            errs.append(f"Einbetten: {e}")
    if do_folder:
        try:
            d = os.path.dirname(path)
            keep(os.path.join(d, "folder.ico"))
            keep(os.path.join(d, "desktop.ini"))
            set_folder_thumbnail(d, img)
            done.append("Ordner-Vorschau")
        except Exception as e:
            errs.append(f"Ordner-Vorschau: {e}")
    return done, errs


# ---------------------------------------------------------- Rückgängig -----
#
# Vor jedem Überschreiben wird der bisherige Zustand in
# %APPDATA%\Thumb3D\backup gesichert. Ein Speichervorgang (auch ein
# kompletter Stapellauf) ist genau ein Schritt.

def copy_file(src: str, dst: str) -> None:
    """Datei kopieren ohne shutil.copy2 - das nutzt intern CopyFile2, das nicht
    ueberall vorhanden ist. Hier reicht ein simples Lesen/Schreiben."""
    with open(src, "rb") as fs, open(dst, "wb") as fd:
        shutil.copyfileobj(fs, fd, 1024 * 1024)
    try:
        shutil.copystat(src, dst)
    except Exception:
        pass


MAX_UNDO = 60                            # so viele Schritte werden aufgehoben
MAX_UNDO_DAYS = 90                       # aelter als das wird weggeraeumt
MAX_UNDO_BYTES = 3 * 1024 ** 3           # und mehr als das nicht insgesamt
MAX_BACKUP_FILE = 400 * 1024 * 1024      # einzelne Datei bis 400 MB sichern


def backup_root() -> str:
    d = os.path.join(config_dir(), "backup")
    os.makedirs(d, exist_ok=True)
    return d


def index_path() -> str:
    return os.path.join(backup_root(), "index.json")


def dir_size(path: str) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


class UndoStep:
    def __init__(self, label: str, sid: int | None = None, when: str | None = None):
        self.id = sid if sid is not None else next_step_id()
        self.label = label
        self.when = when or datetime.now().isoformat(timespec="seconds")
        self.dir = os.path.join(backup_root(), f"step{self.id:05d}")
        self.entries: list[dict] = []
        self._seen: set[str] = set()
        self.skipped = 0

    # ---- speichern / laden
    def to_dict(self) -> dict:
        return {"id": self.id, "label": self.label, "when": self.when,
                "skipped": self.skipped, "entries": self.entries}

    @classmethod
    def from_dict(cls, d: dict) -> "UndoStep":
        s = cls(d.get("label", "Speichern"), sid=int(d.get("id", 0)),
                when=d.get("when"))
        s.entries = list(d.get("entries", []))
        s.skipped = int(d.get("skipped", 0))
        return s

    def when_text(self) -> str:
        try:
            dt = datetime.fromisoformat(self.when)
        except Exception:
            return "?"
        heute = datetime.now().date()
        if dt.date() == heute:
            return "heute " + dt.strftime("%H:%M")
        if (heute - dt.date()).days == 1:
            return "gestern " + dt.strftime("%H:%M")
        return dt.strftime("%d.%m.%Y %H:%M")

    def stash(self, path: str) -> None:
        key = os.path.normcase(os.path.abspath(path))
        if key in self._seen:
            return
        self._seen.add(key)
        try:
            if not os.path.isfile(path):
                self.entries.append({"path": path, "backup": None, "existed": False})
                return
            if os.path.getsize(path) > MAX_BACKUP_FILE:
                self.skipped += 1
                return
            os.makedirs(self.dir, exist_ok=True)
            dst = os.path.join(self.dir, f"{len(self.entries):04d}_{os.path.basename(path)}")
            copy_file(path, dst)
            self.entries.append({"path": path, "backup": dst, "existed": True})
        except Exception:
            self.skipped += 1

    @property
    def files(self) -> list[str]:
        return [e["path"] for e in self.entries]

    def revert(self) -> tuple[int, list[str]]:
        ok, errs = 0, []
        for e in reversed(self.entries):
            p = e["path"]
            try:
                if e["existed"] and e["backup"] and os.path.isfile(e["backup"]):
                    tmp = p + ".undotmp"
                    copy_file(e["backup"], tmp)
                    mesh3d.replace_file(tmp, p)
                    ok += 1
                elif not e["existed"]:
                    if os.path.isfile(p):
                        if IS_WINDOWS:
                            try:
                                import ctypes
                                ctypes.windll.kernel32.SetFileAttributesW(p, 0x80)
                            except Exception:
                                pass
                        os.remove(p)
                        ok += 1
            except Exception as ex:
                errs.append(f"{os.path.basename(p)} – {ex}")
        shutil.rmtree(self.dir, ignore_errors=True)
        return ok, errs


# ------------------------------- Verlauf auf der Platte (ueber Sitzungen) ---

def load_history() -> list[UndoStep]:
    """Liest den Verlauf vergangener Sitzungen und raeumt dabei auf."""
    steps: list[UndoStep] = []
    try:
        with open(index_path(), encoding="utf-8") as fh:
            raw = json.load(fh)
        for d in raw.get("steps", []):
            s = UndoStep.from_dict(d)
            if os.path.isdir(s.dir) or all(not e["existed"] for e in s.entries):
                steps.append(s)
    except Exception:
        steps = []
    steps.sort(key=lambda s: s.id)
    steps = prune_history(steps)
    save_history(steps)
    return steps


def prune_history(steps: list[UndoStep]) -> list[UndoStep]:
    keep: list[UndoStep] = []
    limit = datetime.now() - timedelta(days=MAX_UNDO_DAYS)
    for s in steps:
        try:
            too_old = datetime.fromisoformat(s.when) < limit
        except Exception:
            too_old = False
        if too_old:
            shutil.rmtree(s.dir, ignore_errors=True)
        else:
            keep.append(s)

    while len(keep) > MAX_UNDO:
        shutil.rmtree(keep.pop(0).dir, ignore_errors=True)

    total = sum(dir_size(s.dir) for s in keep if os.path.isdir(s.dir))
    while total > MAX_UNDO_BYTES and len(keep) > 1:
        old = keep.pop(0)
        total -= dir_size(old.dir) if os.path.isdir(old.dir) else 0
        shutil.rmtree(old.dir, ignore_errors=True)

    # verwaiste Ordner entfernen, die in keinem Schritt mehr vorkommen
    live = {os.path.normcase(s.dir) for s in keep}
    try:
        for name in os.listdir(backup_root()):
            p = os.path.join(backup_root(), name)
            if os.path.isdir(p) and os.path.normcase(p) not in live:
                shutil.rmtree(p, ignore_errors=True)
    except OSError:
        pass
    return keep


def save_history(steps: list[UndoStep]) -> None:
    try:
        with open(index_path(), "w", encoding="utf-8") as fh:
            json.dump({"steps": [s.to_dict() for s in steps]}, fh, indent=1)
    except Exception:
        pass


def next_step_id() -> int:
    try:
        with open(index_path(), encoding="utf-8") as fh:
            raw = json.load(fh)
        ids = [int(d.get("id", 0)) for d in raw.get("steps", [])]
        base = max(ids) if ids else 0
    except Exception:
        base = 0
    UndoStep._last = max(getattr(UndoStep, "_last", 0), base) + 1
    return UndoStep._last


def clear_history() -> None:
    shutil.rmtree(backup_root(), ignore_errors=True)
    os.makedirs(backup_root(), exist_ok=True)


def history_size() -> int:
    return dir_size(backup_root())


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GB"


# -------------------------------------------------------- Update-Pruefung ---
#
# Fragt bei GitHub nach dem neuesten Release. Ohne eingetragenes Repository
# passiert gar nichts - das Programm nimmt von sich aus keine Verbindung auf.

UPDATE_API = "https://api.github.com/repos/{repo}/releases/latest"
RELEASE_PAGE = "https://github.com/{repo}/releases/latest"


def version_tuple(s: str) -> tuple:
    nums = re.findall(r"\d+", s or "")
    return tuple(int(x) for x in nums[:4]) if nums else (0,)


def is_newer(remote: str, local: str) -> bool:
    a, b = version_tuple(remote), version_tuple(local)
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return a > b


def check_update(repo: str, timeout: float = 8.0) -> dict | None:
    """Gibt {'version', 'url', 'notes'} zurueck oder None."""
    repo = (repo or "").strip().strip("/")
    if "/" not in repo:
        return None
    import urllib.request
    req = urllib.request.Request(
        UPDATE_API.format(repo=repo),
        headers={"User-Agent": f"Thumb3D/{APP_VERSION}",
                 "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    tag = (data.get("tag_name") or data.get("name") or "").lstrip("vV")
    if not tag:
        return None

    # Direkte Adresse der Setup-Datei heraussuchen, damit der Knopf im
    # Programm gleich die richtige Datei laedt und nicht nur die Seite oeffnet.
    setup = ""
    for a in data.get("assets") or []:
        name = str(a.get("name") or "")
        if name.lower().endswith(".exe"):
            setup = a.get("browser_download_url") or ""
            break

    return {"version": tag,
            "url": data.get("html_url") or RELEASE_PAGE.format(repo=repo),
            "setup": setup,
            "notes": (data.get("body") or "").strip()}


# ------------------------------------------- Explorer-Kontextmenue (Win) ---

CTX_KEY = "Thumb3D.Vorschaubild"
CTX_LABEL = "Vorschaubild erzeugen (Thumb3D)"
CTX_EXTS = (".stl", ".3mf", ".obj", ".gcode", ".gco")


def exe_path() -> str | None:
    """Pfad der laufenden .exe - nur im gepackten Zustand sinnvoll."""
    return os.path.abspath(sys.executable) if getattr(sys, "frozen", False) else None


def _ctx_roots():
    roots = [fr"Software\Classes\SystemFileAssociations\{e}\shell\{CTX_KEY}"
             for e in CTX_EXTS]
    roots.append(fr"Software\Classes\Directory\shell\{CTX_KEY}")
    return roots


def ctx_installed() -> bool:
    if not IS_WINDOWS:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _ctx_roots()[0]):
            return True
    except OSError:
        return False


def ctx_install() -> None:
    import winreg
    exe = exe_path()
    if not exe:
        raise RuntimeError("Das geht nur mit der fertigen Thumb3D.exe.")
    for root in _ctx_roots():
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, root) as k:
            winreg.SetValueEx(k, "MUIVerb", 0, winreg.REG_SZ, CTX_LABEL)
            winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, exe)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, root + r"\command") as k:
            winreg.SetValueEx(k, None, 0, winreg.REG_SZ, f'"{exe}" "%1"')


def ctx_remove() -> None:
    import winreg
    for root in _ctx_roots():
        for sub in (root + r"\command", root):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except OSError:
                pass


# ------------------------------------------------------------ Bildhilfen ---

_MASK_CACHE: dict[tuple[int, int], Image.Image] = {}


def _mask(size: int, radius: int) -> Image.Image:
    key = (size, radius)
    m = _MASK_CACHE.get(key)
    if m is None:
        m = Image.new("L", (size * 4, size * 4), 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, size * 4 - 1, size * 4 - 1),
                                            radius=radius * 4, fill=255)
        m = m.resize((size, size), Image.LANCZOS)
        _MASK_CACHE[key] = m
    return m


def card_image(pil: Image.Image | None, size: int, card_bg: str,
               img_bg: str = None, radius: int = 10) -> Image.Image:
    """Thumbnail in eine abgerundete helle Flaeche setzen, auf Kartenfarbe gematcht."""
    img_bg = img_bg or C["tileimg"]
    base = Image.new("RGB", (size, size), card_bg)
    inner = Image.new("RGB", (size, size), img_bg)
    if pil is not None:
        im = pil.copy()
        im.thumbnail((size - 6, size - 6), Image.LANCZOS)
        inner.paste(im, ((size - im.width) // 2, (size - im.height) // 2),
                    im if im.mode == "RGBA" else None)
    base.paste(inner, (0, 0), _mask(size, radius))
    return base


def short_name(name: str, n: int = 30) -> str:
    if len(name) <= n:
        return name
    k = (n - 1) // 2
    return name[:k] + "…" + name[-(n - 1 - k):]


# --------------------------------------------------------------- Kachel ----

class Tile(tk.Canvas):
    def __init__(self, master, app):
        super().__init__(master, width=TILE_W, height=TILE_H, highlightthickness=0,
                         bd=0, bg=C["surface"])
        self.app = app
        self.path: str | None = None
        self.photo = None
        self._sel = False        # aktive Kachel (blauer Rahmen)
        self._chk = False        # Haekchen gesetzt
        self._hover = False
        self.f_name = tkfont.Font(family=FONT, size=9)
        self.f_badge = tkfont.Font(family=FONT, size=8)
        self._img_item = None
        self._name = ""
        self._badge = ""
        self.bind("<Button-1>", self._click)
        self.bind("<Double-Button-1>", self._dbl)
        self.bind("<Enter>", lambda e: (setattr(self, "_hover", True), self._draw()))
        self.bind("<Leave>", lambda e: (setattr(self, "_hover", False), self._draw()))
        if HAS_DND:
            try:
                self.drop_target_register(DND_FILES)
                self.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:
                pass

    CHK_BOX = (14, 14, 42, 42)      # Klickflaeche des Haekchens

    def _click(self, e):
        if not self.path:
            return
        x0, y0, x1, y1 = self.CHK_BOX
        if x0 <= e.x <= x1 and y0 <= e.y <= y1:
            self.app.toggle_check(self.path)
        else:
            self.app.on_tile_click(self.path, e)

    def _dbl(self, _e):
        if self.path:
            self.app.select_path(self.path)
            self.app.action_render()

    def _on_drop(self, event):
        if self.path:
            self.app.handle_drop(event.data, target=self.path)
        return "break"

    def set_path(self, path: str, sub: str):
        self.path = path
        self._name = os.path.basename(path)
        ext = os.path.splitext(path)[1].lstrip(".").upper()
        self._badge = f"{ext}  ·  {sub}" if sub else ext
        self.photo = None
        self._draw()

    def set_image(self, pil: Image.Image | None):
        if pil is None:
            self.photo = None
        else:
            self.photo = ImageTk.PhotoImage(card_image(pil, IMG_BOX, C["tile"]))
        self._draw()

    def set_selected(self, flag: bool):
        if flag != self._sel:
            self._sel = flag
            self._draw()

    def set_checked(self, flag: bool):
        if flag != self._chk:
            self._chk = flag
            self._draw()

    def _draw(self):
        self.delete("all")
        if not self.path:
            return
        if self._chk:
            outline, width = C["accent"], 2
        elif self._sel:
            outline, width = C["accent"], 1
        else:
            outline, width = (C["border2"] if self._hover else C["border"]), 1
        fill = C["surface2"] if (self._sel or self._chk) else C["tile"]
        draw_rr(self, 1, 1, TILE_W - 1, TILE_H - 1, 12,
                fill=fill, outline=outline, width=width)

        x0 = (TILE_W - IMG_BOX) // 2
        if self.photo is not None:
            self.create_image(x0, 12, image=self.photo, anchor="nw")
        else:
            draw_rr(self, x0, 12, x0 + IMG_BOX, 12 + IMG_BOX, 10,
                    fill=C["surface2"], outline="")
            self.create_text(TILE_W // 2, 12 + IMG_BOX // 2, text="?",
                             fill=C["faint"], font=(FONT, 20))

        # Haekchen oben links, immer sichtbar
        bx0, by0, bx1, by1 = 18, 18, 38, 38
        if self._chk:
            draw_rr(self, bx0, by0, bx1, by1, 5, fill=C["accent"], outline=C["accent"])
            self.create_line(bx0 + 4, by0 + 10, bx0 + 8, by0 + 14, bx0 + 15, by0 + 5,
                             fill=C["on_accent"], width=2,
                             capstyle="round", joinstyle="round")
        else:
            draw_rr(self, bx0, by0, bx1, by1, 5, fill="#ffffff",
                    outline=C["accent"] if self._hover else "#9aa3b2", width=1)

        self.create_text(TILE_W // 2, 174,
                         text=truncate(self._name, self.f_name, TILE_W - 20),
                         fill=C["text"], font=self.f_name)
        self.create_text(TILE_W // 2, 192,
                         text=truncate(self._badge, self.f_badge, TILE_W - 20),
                         fill=C["faint"], font=self.f_badge)


# ------------------------------------------------------------------ App ----

class App:
    def __init__(self, root: tk.Misc):
        self.root = root
        self.cfg = load_settings()

        self.all_files: list[str] = []
        self.filtered: list[str] = []
        self.root_dir = self.cfg.get("folder") or ""
        self.page = 0
        self.pool: list[Tile] = []
        self.current_path: str | None = None
        self.selection: set[str] = set()
        self.anchor: str | None = None
        self.preview_img: Image.Image | None = None
        self.preview_photo = None
        self.dirty = False

        self.q: queue.Queue = queue.Queue()
        self.busy = False
        self.cancel = threading.Event()
        self.undo_stack: list[UndoStep] = load_history()
        self.page_gen = 0
        self._resize_job = None
        self._cols = 0

        # Update-Zustand
        self.update_info: dict | None = None
        self.update_error = ""
        self.latest_version = ""

        ui.style_ttk(root)
        root.configure(bg=C["bg"])
        self._build()
        root.after(60, self._pump)
        root.protocol("WM_DELETE_WINDOW", self._on_close)

        if self.cfg.get("update_check", True):
            root.after(2500, self.start_update_check)

        args = [a for a in sys.argv[1:] if os.path.exists(a)]
        if args:
            root.after(150, lambda: self.open_paths(args))
        elif self.root_dir and os.path.isdir(self.root_dir):
            root.after(150, lambda: self.load_folder(self.root_dir))

    # ------------------------------------------------------------- Aufbau -
    def _build(self):
        r = self.root

        # ---------- Update-Hinweis (wird nur bei Bedarf eingeblendet)
        self.banner = tk.Frame(r, bg=C["accent"], highlightthickness=0)
        bi = tk.Frame(self.banner, bg=C["accent"])
        bi.pack(fill="x", padx=14, pady=9)
        tk.Label(bi, text="⬇", bg=C["accent"], fg=C["on_accent"],
                 font=(FONT, 15)).pack(side="left", padx=(0, 10))
        self.banner_lbl = tk.Label(bi, text="", bg=C["accent"], fg=C["on_accent"],
                                   font=(FONT + " Semibold", 11), anchor="w",
                                   justify="left")
        self.banner_lbl.pack(side="left")

        Button(bi, "✕", self.hide_banner, icon=True, width=28, height=28).pack(side="right")
        Button(bi, "Was ist neu?", self.open_release_page,
               height=28).pack(side="right", padx=(0, 6))
        self.banner_btn = Button(bi, "Jetzt herunterladen", self.download_update,
                                 height=28)
        self.banner_btn.pack(side="right", padx=(0, 10))

        # ---------- Kopfzeile
        top = tk.Frame(r, bg=C["bg"])
        top.pack(fill="x", padx=14, pady=(12, 6))
        self._first_row = top

        Button(top, "Ordner öffnen", self.pick_folder, kind="primary").pack(side="left")
        Button(top, "Datei öffnen", self.pick_files).pack(side="left", padx=(8, 0))
        Button(top, "↻", self.reload, icon=True, width=34).pack(side="left", padx=(8, 10))
        self.btn_undo = Button(top, "↶  Rückgängig", self.action_undo)
        self.btn_undo.pack(side="left", padx=(0, 6))
        self.btn_undo.set_enabled(False)
        Button(top, "Verlauf", self.show_history, height=34).pack(side="left", padx=(0, 12))

        self.v_rec = tk.BooleanVar(value=self.cfg["recursive"])
        CheckRow(top, "Unterordner", self.v_rec, command=self.reload,
                 width=118, bg=C["bg"]).pack(side="left")

        Button(top, "?", self.show_help, icon=True, width=34).pack(side="right")
        self.btn_gear = Button(top, "⚙", self.show_extras, icon=True, width=34)
        self.btn_gear.pack(side="right", padx=(8, 8))
        self.btn_all = Button(top, "Alle fehlenden rendern", self.action_batch_missing,
                              kind="primary")
        self.btn_all.pack(side="right", padx=(8, 10))
        self.btn_allf = Button(top, "Alle neu rendern", self.action_batch_all)
        self.btn_allf.pack(side="right")

        # ---------- Zeile 1: was gerendert wird
        opt = tk.Frame(r, bg=C["bg"])
        opt.pack(fill="x", padx=14, pady=(0, 6))

        def lab(parent, t, pad=(0, 5)):
            tk.Label(parent, text=t, bg=C["bg"], fg=C["muted"], font=(FONT, 9)).pack(
                side="left", padx=pad)

        lab(opt, "Größe")
        self.v_size = tk.StringVar(value=str(self.cfg["size"]))
        ttk.Combobox(opt, textvariable=self.v_size, width=6, state="readonly",
                     values=[str(x) for x in SIZES]).pack(side="left", padx=(0, 16))
        lab(opt, "Farbe")
        self.v_color = tk.StringVar(value=self.cfg["color"])
        ttk.Combobox(opt, textvariable=self.v_color, width=11, state="readonly",
                     values=list(PRESET_COLORS)).pack(side="left", padx=(0, 16))
        lab(opt, "Hintergrund")
        self.v_bg = tk.StringVar(value=self.cfg["background"])
        ttk.Combobox(opt, textvariable=self.v_bg, width=16, state="readonly",
                     values=list(BG_PRESETS)).pack(side="left", padx=(0, 16))
        self.v_shadow = tk.BooleanVar(value=self.cfg["shadow"])
        CheckRow(opt, "Schatten", self.v_shadow, width=100, bg=C["bg"]).pack(side="left")

        # ---------- Zeile 2: was in der Liste steht
        lst = tk.Frame(r, bg=C["bg"])
        lst.pack(fill="x", padx=14, pady=(0, 8))

        lab(lst, "Anzeigen")
        shown = set(self.cfg.get("show_types") or TYPE_NAMES)
        self.v_type: dict[str, tk.BooleanVar] = {}
        self.type_rows: dict[str, CheckRow] = {}
        for name, _exts, w in TYPE_GROUPS:
            var = tk.BooleanVar(value=name in shown)
            self.v_type[name] = var
            row = CheckRow(lst, name, var, command=self._types_changed,
                           width=w, bg=C["bg"])
            row.pack(side="left")
            self.type_rows[name] = row
        tk.Frame(lst, bg=C["bg"], width=16).pack(side="left")

        lab(lst, "Häkchen", (0, 6))
        Button(lst, "Alle", self.select_all, height=30, width=54).pack(side="left", padx=(0, 5))
        Button(lst, "Keine", self.clear_selection, height=30, width=62).pack(side="left")

        self.v_filter = tk.StringVar()
        Entry(lst, self.v_filter, "Dateiname filtern …", width=210,
              on_change=self._filter_changed).pack(side="right")

        self.btn_next = Button(lst, "▶", lambda: self.go_page(self.page + 1),
                               icon=True, width=32)
        self.btn_next.pack(side="right", padx=(6, 14))
        self.page_lbl = tk.Label(lst, text="", bg=C["bg"], fg=C["muted"],
                                 font=(FONT, 9), width=13, anchor="center")
        self.page_lbl.pack(side="right")
        self.btn_prev = Button(lst, "◀", lambda: self.go_page(self.page - 1),
                               icon=True, width=32)
        self.btn_prev.pack(side="right", padx=(0, 6))
        self.count_lbl = tk.Label(lst, text="", bg=C["bg"], fg=C["faint"], font=(FONT, 9))
        self.count_lbl.pack(side="right", padx=(0, 14))

        # ---------- Hauptbereich
        main = tk.Frame(r, bg=C["bg"])
        main.pack(fill="both", expand=True, padx=14, pady=(0, 6))

        left = tk.Frame(main, bg=C["surface"], highlightthickness=1,
                        highlightbackground=C["border"])
        left.pack(side="left", fill="both", expand=True)

        self.canvas = tk.Canvas(left, bg=C["surface"], highlightthickness=0)
        vs = ttk.Scrollbar(left, orient="vertical", command=self.canvas.yview,
                           style="Vertical.TScrollbar")
        self.canvas.configure(yscrollcommand=vs.set)
        vs.pack(side="right", fill="y", pady=4, padx=(0, 3))
        self.canvas.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)

        self.grid_frame = tk.Frame(self.canvas, bg=C["surface"])
        self.grid_win = self.canvas.create_window((0, 0), window=self.grid_frame, anchor="nw")
        self.grid_frame.bind("<Configure>",
                             lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._on_canvas_resize)
        for w in (self.canvas, self.grid_frame):
            w.bind("<MouseWheel>", self._wheel)
            w.bind("<Button-4>", self._wheel)
            w.bind("<Button-5>", self._wheel)

        self.empty = tk.Label(
            self.grid_frame, bg=C["surface"], fg=C["faint"], justify="center",
            font=(FONT, 10),
            text="\n\n\n\nNoch nichts geladen.\n\n"
                 "„Ordner öffnen“ für einen ganzen Ordner,\n"
                 "„Datei öffnen“ für einzelne Modelle –\n"
                 + ("oder Dateien einfach hier hinein ziehen." if HAS_DND else ""))
        self.empty.grid(row=0, column=0, padx=40, pady=40)

        self.side = tk.Frame(main, bg=C["surface"], width=326, highlightthickness=1,
                             highlightbackground=C["border"])
        self.side.pack(side="right", fill="y", padx=(12, 0))
        self.side.pack_propagate(False)
        self._build_side()

        # ---------- Statuszeile
        st = tk.Frame(r, bg=C["bg"])
        st.pack(fill="x", padx=16, pady=(0, 10))
        self.status = tk.Label(st, text="Bereit.", bg=C["bg"], fg=C["muted"],
                               font=(FONT, 9), anchor="w")
        self.status.pack(side="left")
        self.btn_cancel = Button(st, "Abbrechen", self.cancel.set, height=26)
        self.prog = ttk.Progressbar(st, style="Thin.Horizontal.TProgressbar", length=210)

        # ---------- Tastatur
        r.bind_all("<Control-a>", lambda e: (self.select_all(), "break")[1])
        r.bind_all("<Control-A>", lambda e: (self.select_all(), "break")[1])
        r.bind_all("<Control-z>", lambda e: (self.action_undo(), "break")[1])
        r.bind_all("<Control-Z>", lambda e: (self.action_undo(), "break")[1])
        r.bind_all("<Escape>", lambda e: self.clear_selection())

        # ---------- Drag & Drop auf das ganze Fenster
        if HAS_DND:
            for w in (self.canvas, self.grid_frame, self.empty):
                try:
                    w.drop_target_register(DND_FILES)
                    w.dnd_bind("<<Drop>>", lambda e: (self.handle_drop(e.data), "break")[1])
                except Exception:
                    pass

    def _sec(self, parent, text):
        tk.Label(parent, text=text.upper(), bg=C["surface"], fg=C["faint"],
                 font=(FONT + " Semibold", 8), anchor="w").pack(fill="x", pady=(12, 6))

    def _build_side(self):
        s = self.side
        pad = tk.Frame(s, bg=C["surface"])
        pad.pack(fill="both", expand=True, padx=14, pady=12)

        # Vorschau
        self.prev = tk.Canvas(pad, width=250, height=250, highlightthickness=0,
                              bd=0, bg=C["surface"])
        self.prev.pack()
        if HAS_DND:
            try:
                self.prev.drop_target_register(DND_FILES)
                self.prev.dnd_bind("<<Drop>>", lambda e: (self.handle_drop(e.data), "break")[1])
            except Exception:
                pass

        self.name_lbl = tk.Label(pad, text="Keine Datei ausgewählt", bg=C["surface"],
                                 fg=C["text"], font=(FONT + " Semibold", 10),
                                 wraplength=286, justify="left", anchor="w")
        self.name_lbl.pack(fill="x", pady=(10, 0))
        self.info_lbl = tk.Label(pad, text="Klicke links auf eine Kachel.", bg=C["surface"],
                                 fg=C["faint"], font=(FONT, 9), wraplength=286,
                                 justify="left", anchor="w")
        self.info_lbl.pack(fill="x")

        head = tk.Frame(pad, bg=C["surface"])
        head.pack(fill="x", pady=(12, 6))
        tk.Label(head, text="BILD", bg=C["surface"], fg=C["faint"],
                 font=(FONT + " Semibold", 8), anchor="w").pack(side="left")
        self.btn_discard = Button(head, "verwerfen", self.discard_image,
                                  kind="subtle", height=22)
        self.btn_discard.pack(side="right")
        self.btn_render = Button(pad, "Aus 3D-Modell rendern", self.action_render,
                                 width=286)
        self.btn_render.pack()
        row = tk.Frame(pad, bg=C["surface"])
        row.pack(pady=6)
        Button(row, "Eigenes Bild …", self.action_pick_image, width=139).pack(side="left")
        Button(row, "Zwischenablage", self.action_clipboard, width=139).pack(side="left", padx=(8, 0))

        self._sec(pad, "Ansicht drehen")
        rot = tk.Frame(pad, bg=C["surface"])
        rot.pack(fill="x")
        for txt, a, e in (("◀", -30, 0), ("▶", 30, 0), ("▲", 0, 12), ("▼", 0, -12)):
            Button(rot, txt, lambda a=a, e=e: self.rotate(a, e), icon=True, width=45,
                   height=30).pack(side="left", padx=(0, 6))
        Button(rot, "Reset", self.reset_view, width=71, height=30).pack(side="left")

        self.tgt_lbl = tk.Label(pad, text="SPEICHERN", bg=C["surface"], fg=C["faint"],
                                font=(FONT + " Semibold", 8), anchor="w")
        self.tgt_lbl.pack(fill="x", pady=(14, 6))

        self.v_png = tk.BooleanVar(value=self.cfg["save_png"])
        self.v_emb = tk.BooleanVar(value=self.cfg["save_embed"])
        self.v_fic = tk.BooleanVar(value=self.cfg["save_folder_icon"])
        self.cr_png = CheckRow(pad, "PNG daneben legen", self.v_png, width=286,
                               command=self._sync_targets)
        self.cr_png.pack()
        self.cr_emb = CheckRow(pad, "In die Datei einbetten", self.v_emb, width=286,
                               hint="3MF / GCODE", command=self._sync_targets)
        self.cr_emb.pack()
        self.cr_fic = CheckRow(pad, "Als Ordner-Vorschau", self.v_fic, width=286,
                               hint="Windows-Explorer", command=self._sync_targets)
        self.cr_fic.pack()

        self.btn_save = Button(pad, "Speichern", self.action_save, kind="primary",
                               width=286, height=38)
        self.btn_save.pack(pady=(10, 0))

        self.hint_lbl = tk.Label(pad, text="", bg=C["surface"], fg=C["warn"],
                                 font=(FONT, 8), wraplength=286, justify="left", anchor="w")
        self.hint_lbl.pack(fill="x", pady=(6, 0))

        self.draw_preview()
        self._sync_targets()

    # ------------------------------------------------------------ Helfer --
    def _wheel(self, e):
        d = 0
        if getattr(e, "delta", 0):
            d = -1 if e.delta > 0 else 1
        elif getattr(e, "num", 0) == 4:
            d = -1
        elif getattr(e, "num", 0) == 5:
            d = 1
        self.canvas.yview_scroll(d * 3, "units")

    def _on_canvas_resize(self, e):
        self.canvas.itemconfigure(self.grid_win, width=e.width)
        if self._resize_job:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(120, self._regrid)

    def _regrid(self):
        self._resize_job = None
        cols = max(1, (self.canvas.winfo_width() - 8) // (TILE_W + 10))
        if cols == self._cols:
            return
        self._cols = cols
        for i, t in enumerate(self.pool):
            if t.path:
                t.grid(row=i // cols, column=i % cols, padx=5, pady=5, sticky="n")

    def set_status(self, text: str, color=None):
        self.status.configure(text=text, fg=color or C["muted"])

    def render_kwargs(self) -> dict:
        return dict(size=int(self.v_size.get()),
                    azimuth=float(self.cfg["azimuth"]),
                    elevation=float(self.cfg["elevation"]),
                    color=PRESET_COLORS.get(self.v_color.get(), PRESET_COLORS["Orange"]),
                    background=self.v_bg.get(),
                    shadow=bool(self.v_shadow.get()),
                    supersample=int(self.cfg.get("quality", 3)))

    def store_cfg(self):
        self.cfg.update({
            "recursive": bool(self.v_rec.get()), "size": int(self.v_size.get()),
            "color": self.v_color.get(), "background": self.v_bg.get(),
            "shadow": bool(self.v_shadow.get()), "save_png": bool(self.v_png.get()),
            "save_embed": bool(self.v_emb.get()), "save_folder_icon": bool(self.v_fic.get()),
        })
        save_settings(self.cfg)

    def _on_close(self):
        self.cancel.set()
        try:
            self.store_cfg()
        except Exception:
            pass
        self.root.destroy()

    # -------------------------------------------------------- Drag & Drop -
    def handle_drop(self, data: str, target: str | None = None):
        try:
            paths = [p for p in self.root.tk.splitlist(data)]
        except Exception:
            paths = [data]
        paths = [p for p in paths if os.path.exists(p)]
        if not paths:
            return
        imgs = [p for p in paths if p.lower().endswith(IMAGE_EXT)]
        others = [p for p in paths if not p.lower().endswith(IMAGE_EXT)]

        if imgs and not others:
            dest = target or self.current_path
            if not dest:
                messagebox.showinfo(APP_NAME, "Zieh das Bild auf eine Kachel, damit klar ist,\n"
                                              "zu welcher 3D-Datei es gehören soll.")
                return
            if dest not in self.selection:
                self.selection.clear()
                self.selection.add(dest)
            self.select_path(dest)
            self.load_user_image(imgs[0])
            return
        if others:
            self.open_paths(others)

    # ------------------------------------------------------------- Ordner -
    def pick_folder(self):
        d = filedialog.askdirectory(title="Ordner mit 3D-Dateien wählen",
                                    initialdir=self.root_dir or os.path.expanduser("~"))
        if d:
            self.load_folder(d)

    def pick_files(self):
        fs = filedialog.askopenfilenames(
            title="3D-Datei(en) wählen",
            initialdir=self.root_dir or os.path.expanduser("~"),
            filetypes=[("3D-Dateien", "*.stl *.3mf *.obj *.gcode *.gco *.g"),
                       ("Alle Dateien", "*.*")])
        if fs:
            self.open_paths(list(fs))

    def open_paths(self, paths: list[str]):
        """Nimmt Dateien und/oder Ordner entgegen."""
        dirs = [p for p in paths if os.path.isdir(p)]
        files = [p for p in paths if os.path.isfile(p) and p.lower().endswith(SUPPORTED_ALL)]
        if dirs and not files:
            self.load_folder(dirs[0])
            return
        if not files:
            messagebox.showinfo(APP_NAME, "Darin waren keine STL-, 3MF-, OBJ- "
                                          "oder GCODE-Dateien.")
            return
        files.sort(key=lambda p: (os.path.dirname(p).lower(), os.path.basename(p).lower()))
        self.enable_types_for(files)
        self.all_files = files
        self.root_dir = os.path.dirname(files[0])
        self.root.title(f"{APP_NAME} – {len(files)} Datei(en) ausgewählt")
        self.empty.grid_remove()
        self.page = 0
        self._filter_changed()
        if len(files) == 1:
            self.select_path(files[0])
        self.set_status(f"{len(files)} Datei(en) geladen.")

    def reload(self):
        if self.root_dir and os.path.isdir(self.root_dir):
            self.load_folder(self.root_dir)

    def load_folder(self, folder: str):
        if self.busy:
            return
        self.cfg["folder"] = folder
        self.root_dir = folder
        self.store_cfg()
        self.root.title(f"{APP_NAME} – {folder}")

        self.all_files, self.filtered, self.page = [], [], 0
        self.current_path = None
        self.set_preview(None)
        self.name_lbl.configure(text="Keine Datei ausgewählt")
        self.info_lbl.configure(text="Klicke links auf eine Kachel.")
        self._sync_targets()
        self._clear_pool()
        self.empty.grid_remove()

        self.cancel.clear()
        self._start("Durchsuche Ordner …")
        rec, stop, q = bool(self.v_rec.get()), self.cancel, self.q

        def work():
            files, trunc = walk_files(folder, rec, stop,
                                      lambda n: q.put(("status", f"Durchsuche … {n} Dateien", None)))
            q.put(("scanned", files, trunc))

        threading.Thread(target=work, daemon=True).start()

    def _on_scanned(self, files, truncated):
        self.all_files = files
        self._stop("")
        if not files:
            self._clear_pool()
            self.empty.configure(text="\n\n\n\nIn diesem Ordner wurden keine 3D-Dateien "
                                      "gefunden.\nUnterstützt: STL, 3MF, OBJ, GCODE.")
            self.empty.grid()
            self.count_lbl.configure(text="")
            self.page_lbl.configure(text="")
            self.set_status("Keine Dateien gefunden.")
            return
        self.empty.grid_remove()
        self._filter_changed()
        self.set_status(f"{len(files)} Datei(en) gefunden."
                        + ("  (Obergrenze erreicht)" if truncated else ""))

    # -------------------------------------------------------- Filter/Seiten
    def active_types(self) -> list[str]:
        return [n for n in TYPE_NAMES if self.v_type[n].get()]

    def _types_changed(self):
        self.cfg["show_types"] = self.active_types()
        save_settings(self.cfg)
        self._filter_changed()

    def enable_types_for(self, paths: list[str]) -> None:
        """Wer eine Datei gezielt oeffnet, will sie auch sehen - notfalls das
        passende Haekchen wieder setzen."""
        changed = False
        for p in paths:
            g = groups_for(p)
            if g and not self.v_type[g].get():
                self.v_type[g].set(True)
                self.type_rows[g].refresh()
                changed = True
        if changed:
            self.cfg["show_types"] = self.active_types()
            save_settings(self.cfg)

    def _filter_changed(self):
        term = self.v_filter.get().strip().lower()
        exts = exts_for(self.active_types())
        out = [p for p in self.all_files if p.lower().endswith(exts)] if exts else []
        if term:
            out = [p for p in out if term in os.path.basename(p).lower()]
        self.filtered = out
        # Haekchen auf Dateien, die gerade nicht sichtbar sind, wieder entfernen
        self.selection &= set(self.filtered)
        self.page = 0
        self.show_page()

        if self.all_files and not out:
            if not exts:
                self.empty.configure(
                    text="\n\n\n\nEs ist kein Dateityp zum Anzeigen ausgewählt.\n"
                         "Setze oben ein Häkchen bei 3MF, STL, OBJ oder GCODE.")
            elif term:
                self.empty.configure(
                    text=f"\n\n\n\nKeine Datei enthält „{self.v_filter.get().strip()}“.\n"
                         "Leere das Suchfeld oben rechts, um wieder alle zu sehen.")
            else:
                names = ", ".join(self.active_types())
                self.empty.configure(
                    text=f"\n\n\n\nHier gibt es keine Dateien vom Typ {names}.\n"
                         "Setze oben ein weiteres Häkchen, um mehr zu sehen.")
            self.empty.grid()
        elif self.all_files:
            self.empty.grid_remove()

    def pages(self) -> int:
        return max(1, (len(self.filtered) + PAGE_SIZE - 1) // PAGE_SIZE)

    def go_page(self, p: int):
        p = max(0, min(self.pages() - 1, p))
        if p != self.page:
            self.page = p
            self.show_page()

    def _clear_pool(self):
        for t in self.pool:
            t.path = None
            t.delete("all")
            t.grid_remove()

    def show_page(self):
        self.page_gen += 1
        gen = self.page_gen
        start = self.page * PAGE_SIZE
        chunk = self.filtered[start:start + PAGE_SIZE]

        while len(self.pool) < len(chunk):
            self.pool.append(Tile(self.grid_frame, self))

        cols = max(1, ((self.canvas.winfo_width() or 900) - 8) // (TILE_W + 10))
        self._cols = cols
        for i, t in enumerate(self.pool):
            if i < len(chunk):
                p = chunk[i]
                d = os.path.dirname(p)
                sub = "" if os.path.normcase(d) == os.path.normcase(self.root_dir) \
                    else os.path.basename(d)
                t.set_path(p, sub)
                t.set_selected(p == self.current_path)
                t.set_checked(p in self.selection)
                t.grid(row=i // cols, column=i % cols, padx=5, pady=5, sticky="n")
            else:
                t.path = None
                t.delete("all")
                t.grid_remove()

        self.canvas.yview_moveto(0)
        tot, alln = len(self.filtered), len(self.all_files)
        self.count_lbl.configure(text=f"{tot} Datei(en)" + (f" von {alln}" if tot != alln else ""))
        self.page_lbl.configure(text=f"Seite {self.page + 1} / {self.pages()}")
        self.btn_prev.set_enabled(self.page > 0)
        self.btn_next.set_enabled(self.page < self.pages() - 1)

        suffix, q = self.cfg.get("png_suffix", ""), self.q

        def work():
            for idx, p in enumerate(chunk):
                img = None
                try:
                    sc = find_existing_thumb(p, suffix)
                    if sc:
                        img = open_image(sc)
                    elif p.lower().endswith(".3mf"):
                        img = mesh3d.read_3mf_thumbnail(p)
                    elif p.lower().endswith(SUPPORTED_GCODE):
                        img = mesh3d.extract_gcode_thumbnail(p)
                except Exception:
                    img = None
                if img is not None:
                    img.thumbnail((IMG_BOX, IMG_BOX), Image.LANCZOS)
                    q.put(("slot", (gen, idx), img))

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ Auswahl -
    #
    # Zwei getrennte Dinge:
    #   * self.current_path  - die aktive Kachel (blauer Rahmen). Ein Klick auf
    #                          eine Kachel setzt nur diese. Das geladene Bild
    #                          bleibt dabei IMMER stehen.
    #   * self.selection     - die angehakten Kacheln. Sind welche angehakt,
    #                          sind sie das Speicherziel; sonst die aktive Kachel.

    def targets(self) -> list[str]:
        if self.selection:
            return sorted(self.selection)
        return [self.current_path] if self.current_path else []

    def on_tile_click(self, path: str, event):
        ctrl = bool(getattr(event, "state", 0) & 0x0004)
        shift = bool(getattr(event, "state", 0) & 0x0001)
        if ctrl:
            self.toggle_check(path)
            return
        if shift and self.anchor in self.filtered and path in self.filtered:
            i0 = self.filtered.index(self.anchor)
            i1 = self.filtered.index(path)
            lo, hi = min(i0, i1), max(i0, i1)
            self.selection |= set(self.filtered[lo:hi + 1])
            self._set_current(path)
            return
        self.anchor = path
        self._set_current(path)

    def toggle_check(self, path: str):
        if path in self.selection:
            self.selection.discard(path)
        else:
            self.selection.add(path)
        self.anchor = path
        self._set_current(path)

    def select_path(self, path: str):
        """Kachel aktiv machen (ohne die Haekchen anzufassen)."""
        self.anchor = path
        self._set_current(path)

    def select_all(self):
        if not self.filtered:
            return
        self.selection = set(self.filtered)
        self._refresh_tiles()
        self._update_info()
        self._sync_targets()

    def clear_selection(self):
        if not self.selection:
            return
        self.selection.clear()
        self._refresh_tiles()
        self._update_info()
        self._sync_targets()

    def _refresh_tiles(self):
        for t in self.pool:
            if t.path:
                t.set_selected(t.path == self.current_path)
                t.set_checked(t.path in self.selection)

    def _update_info(self):
        n = len(self.selection)
        if n:
            self.name_lbl.configure(text=f"{n} Kachel(n) angehakt")
            names = [os.path.basename(p) for p in sorted(self.selection)[:3]]
            more = f"  … und {n - 3} weitere" if n > 3 else ""
            self.info_lbl.configure(text=", ".join(short_name(x, 20) for x in names) + more)
            return
        path = self.current_path
        if not path:
            self.name_lbl.configure(text="Keine Datei ausgewählt")
            self.info_lbl.configure(text="Kachel anklicken oder Häkchen setzen.")
            return
        self.name_lbl.configure(text=short_name(os.path.basename(path), 60))
        try:
            mb = os.path.getsize(path) / (1024 * 1024)
        except OSError:
            mb = 0.0
        try:
            rel = os.path.relpath(os.path.dirname(path),
                                  self.root_dir or os.path.dirname(path))
        except ValueError:
            rel = ""
        loc = "" if rel in (".", "") else rel + os.sep + "   "
        ext = os.path.splitext(path)[1].lstrip(".").upper()
        self.info_lbl.configure(text=f"{loc}{ext}  ·  {mb:.1f} MB")

    def _set_current(self, path: str):
        same = (self.current_path == path)
        self.current_path = path
        self._refresh_tiles()
        self._update_info()

        # Ein geladenes, noch nicht gespeichertes Bild bleibt stehen - man soll
        # in Ruhe aussuchen koennen, auf welche Dateien es soll.
        if not self.dirty and not same:
            img = None
            try:
                sc = find_existing_thumb(path, self.cfg.get("png_suffix", ""))
                if sc:
                    img = open_image(sc)
                elif path.lower().endswith(".3mf"):
                    img = mesh3d.read_3mf_thumbnail(path)
                elif path.lower().endswith(SUPPORTED_GCODE):
                    img = mesh3d.extract_gcode_thumbnail(path)
            except Exception:
                img = None
            self.set_preview(img, dirty=False)
        self._sync_targets()

    def discard_image(self):
        """Geladenes Bild verwerfen und wieder das Bild der aktiven Datei zeigen."""
        self.dirty = False
        p = self.current_path
        img = None
        if p:
            try:
                sc = find_existing_thumb(p, self.cfg.get("png_suffix", ""))
                if sc:
                    img = open_image(sc)
                elif p.lower().endswith(".3mf"):
                    img = mesh3d.read_3mf_thumbnail(p)
                elif p.lower().endswith(SUPPORTED_GCODE):
                    img = mesh3d.extract_gcode_thumbnail(p)
            except Exception:
                img = None
        self.set_preview(img, dirty=False)
        self.set_status("Bild verworfen.")
        self._sync_targets()

    def _sync_targets(self):
        """Speicherziele an die Auswahl anpassen."""
        sel = self.targets()
        self.btn_discard.set_enabled(self.dirty)
        if not sel:
            self.tgt_lbl.configure(text="SPEICHERN", fg=C["faint"])
            for cr in (self.cr_png, self.cr_emb, self.cr_fic):
                cr.set_enabled(False)
            self.btn_save.set_enabled(False)
            self.btn_save.set_text("Speichern")
            self.hint_lbl.configure(text="")
            return

        n = len(sel)
        if self.selection:
            self.tgt_lbl.configure(
                text=f"SPEICHERN FÜR:  {n} ANGEHAKTE DATEI{'EN' if n > 1 else ''}",
                fg=C["accent2"])
            self.btn_save.set_text(f"Für {n} Datei{'en' if n > 1 else ''} speichern")
        else:
            self.tgt_lbl.configure(
                text=f"SPEICHERN FÜR:  {short_name(os.path.basename(sel[0]), 28)}",
                fg=C["muted"])
            self.btn_save.set_text("Speichern")

        n_embed = sum(1 for p in sel if can_embed(p))
        self.cr_png.set_enabled(True)
        self.cr_fic.set_enabled(True)
        if n_embed == n:
            self.cr_emb.set_enabled(True, hint="3MF / GCODE")
        elif n_embed == 0:
            hint = (f"in {os.path.splitext(sel[0])[1].lstrip('.').upper()} nicht möglich"
                    if n == 1 else "hier nicht möglich")
            self.cr_emb.set_enabled(False, hint=hint)
        else:
            self.cr_emb.set_enabled(True, hint=f"nur {n_embed} von {n} möglich")
        self.btn_save.set_enabled(not self.busy)

        only_embed = self.v_emb.get() and not self.v_png.get() and not self.v_fic.get()
        if only_embed and n_embed == 0:
            self.hint_lbl.configure(
                text="Achtung: In diese Dateien lässt sich kein Bild einbetten "
                     "(nur 3MF und GCODE können das). Hake „PNG daneben legen“ an, "
                     "sonst wird nichts gespeichert.")
        elif only_embed and n_embed < n:
            self.hint_lbl.configure(
                text=f"Hinweis: nur {n_embed} der {n} Dateien können ein Bild einbetten. "
                     f"Für den Rest bräuchtest du „PNG daneben legen“.")
        else:
            self.hint_lbl.configure(text="")

    def load_user_image(self, path: str):
        try:
            img = mesh3d.prepare_user_image(path, int(self.v_size.get()), "cover",
                                            self.v_bg.get())
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Bild konnte nicht geladen werden:\n{e}")
            return
        self.set_preview(img, dirty=True)
        self.full_img = open_image(path)
        self.set_status("Bild geladen. Es bleibt stehen – hake jetzt die Kacheln an, "
                        "die es bekommen sollen, und klicke auf „Speichern“.", C["warn"])
        self._sync_targets()

    def set_preview(self, img: Image.Image | None, dirty: bool = False):
        self.preview_img = img
        self.full_img = None      # ungeschnittenes Original (nur bei eigenem Bild)
        self.dirty = dirty and img is not None
        self.draw_preview()
        if hasattr(self, "btn_discard"):
            self.btn_discard.set_enabled(self.dirty)

    def draw_preview(self):
        cv = self.prev
        cv.delete("all")
        S = 250
        if self.preview_img is None:
            draw_rr(cv, 1, 1, S - 1, S - 1, 12, fill=C["surface2"], outline=C["border"])
            cv.create_text(S // 2, S // 2 - 6, text="kein Vorschaubild",
                           fill=C["faint"], font=(FONT, 10))
            if HAS_DND:
                cv.create_text(S // 2, S // 2 + 14, text="Bild hierher ziehen",
                               fill=C["faint"], font=(FONT, 8))
            return
        self.preview_photo = ImageTk.PhotoImage(
            card_image(self.preview_img, S - 2, C["surface"], radius=12))
        cv.create_image(1, 1, image=self.preview_photo, anchor="nw")
        if self.dirty:
            draw_rr(cv, 10, 10, 132, 34, 9, fill=C["warn"], outline="")
            cv.create_text(71, 22, text="noch nicht gespeichert",
                           fill="#241a05", font=(FONT + " Semibold", 8))

    def _tile_for(self, path: str) -> Tile | None:
        for t in self.pool:
            if t.path == path:
                return t
        return None

    # ------------------------------------------------------------ Aktionen -
    def rotate(self, d_az: float, d_el: float):
        self.cfg["azimuth"] = (self.cfg["azimuth"] + d_az) % 360
        self.cfg["elevation"] = max(-85.0, min(85.0, self.cfg["elevation"] + d_el))
        save_settings(self.cfg)
        if self.current_path and self.current_path.lower().endswith(SUPPORTED_MESH):
            self.action_render()
        else:
            self.set_status(f"Ansicht: {self.cfg['azimuth']:.0f}° / {self.cfg['elevation']:.0f}°")

    def reset_view(self):
        self.cfg["azimuth"], self.cfg["elevation"] = 35.0, 25.0
        save_settings(self.cfg)
        if self.current_path:
            self.action_render()

    def _need_sel(self) -> bool:
        if not self.targets():
            messagebox.showinfo(APP_NAME, "Bitte zuerst links eine Kachel anklicken "
                                          "oder Häkchen setzen.")
            return False
        return True

    def action_render(self):
        if self.busy or not self._need_sel():
            return
        path = self.current_path
        if not path.lower().endswith(SUPPORTED_MESH):
            messagebox.showinfo(APP_NAME, "Aus dieser Datei lässt sich nichts rendern.\n"
                                          "Nimm „Eigenes Bild …“ oder die Zwischenablage.")
            return
        self.store_cfg()
        kw, q = self.render_kwargs(), self.q
        self._start(f"Rendere {os.path.basename(path)} …")

        def work():
            try:
                q.put(("preview", path, mesh3d.render_file(path, **kw)))
                q.put(("done", "Fertig gerendert – jetzt auf „Speichern“ klicken.", None))
            except MemoryError:
                q.put(("error", "Die Datei ist zu groß für den Arbeitsspeicher.", None))
            except Exception as e:
                q.put(("error", f"{os.path.basename(path)}: {e}", None))

        threading.Thread(target=work, daemon=True).start()

    def action_pick_image(self):
        # Bewusst ohne Kachelauswahl moeglich: erst das Bild holen,
        # danach in Ruhe die Kacheln anhaken.
        start = os.path.dirname(self.current_path) if self.current_path \
            else (self.cfg.get("last_image_dir") or self.root_dir or os.path.expanduser("~"))
        f = filedialog.askopenfilename(
            title="Bild wählen",
            filetypes=[("Bilder", "*.png *.jpg *.jpeg *.bmp *.webp *.gif *.tif *.tiff"),
                       ("Alle Dateien", "*.*")],
            initialdir=start)
        if f:
            self.cfg["last_image_dir"] = os.path.dirname(f)
            save_settings(self.cfg)
            self.load_user_image(f)

    def action_clipboard(self):
        try:
            from PIL import ImageGrab
            data = ImageGrab.grabclipboard()
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Zwischenablage nicht lesbar:\n{e}")
            return
        img = None
        if isinstance(data, list) and data:
            img = open_image(data[0])
        elif isinstance(data, Image.Image):
            img = data.convert("RGBA")
        if img is None:
            messagebox.showinfo(APP_NAME, "In der Zwischenablage ist kein Bild.")
            return
        size = int(self.v_size.get())
        r = max(size / img.width, size / img.height)
        img = img.resize((max(1, round(img.width * r)), max(1, round(img.height * r))),
                         Image.LANCZOS)
        l, t = (img.width - size) // 2, (img.height - size) // 2
        full = img
        self.set_preview(img.crop((l, t, l + size, t + size)), dirty=True)
        self.full_img = full
        self.set_status("Bild aus Zwischenablage übernommen – jetzt „Speichern“.", C["warn"])

    def action_save(self):
        if not self._need_sel():
            return
        if self.preview_img is None:
            messagebox.showinfo(APP_NAME, "Es gibt noch kein Vorschaubild.\n"
                                          "Erst rendern oder ein eigenes Bild wählen.")
            return
        targets = self.targets()
        do_png, do_emb, do_fic = self.v_png.get(), self.v_emb.get(), self.v_fic.get()
        n = len(targets)

        if not (do_png or do_emb or do_fic):
            messagebox.showinfo(APP_NAME, "Kreuze unten mindestens ein Speicherziel an.")
            return
        if self.busy:
            return

        n_embed = sum(1 for p in targets if can_embed(p))
        if do_emb and not do_png and not do_fic and n_embed == 0:
            if n == 1:
                ext = os.path.splitext(targets[0])[1].lstrip(".").upper()
                frage = (f"In eine {ext}-Datei lässt sich kein Bild einbetten – das Format "
                         f"sieht dafür keinen Platz vor.\n\nSoll das Bild stattdessen als PNG "
                         f"neben {os.path.basename(targets[0])} gelegt werden?")
            else:
                frage = (f"Keine der {n} ausgewählten Dateien kann ein Bild einbetten "
                         f"(nur 3MF und GCODE können das).\n\n"
                         f"Sollen stattdessen PNG-Dateien danebengelegt werden?")
            if messagebox.askyesno(APP_NAME, frage):
                self.v_png.set(True)
                self.cr_png.refresh()
                do_png = True
            else:
                return

        if n > 20 and not messagebox.askyesno(
                APP_NAME, f"Das Bild wird für {n} Dateien übernommen. Weitermachen?"):
            return

        self.store_cfg()
        suffix = self.cfg.get("png_suffix", "")
        img = self.preview_img.copy()
        full = self.full_img.copy() if self.full_img is not None else None
        q, stop = self.q, self.cancel
        self.cancel.clear()
        self._start("Speichere …", total=n)

        # Das Schreiben laeuft im Hintergrund: 3MF-Dateien werden komplett neu
        # gepackt, und Explorer, Slicer oder Virenscanner koennen die Datei kurz
        # sperren. Im Hauptthread wuerde das Fenster dabei einfrieren.
        step = UndoStep(f"Speichern für {n} Datei(en)")

        def work():
            all_done, all_errs, folders, touched = [], [], set(), []
            for i, p in enumerate(targets, 1):
                if stop.is_set():
                    break
                d = os.path.dirname(p)
                done, errs = apply_image(p, img, suffix, do_png, do_emb,
                                         do_fic and d not in folders, stash=step.stash,
                                         embed_img=full)
                if do_fic:
                    folders.add(d)
                all_done += done
                all_errs += [f"{os.path.basename(p)} – {e}" for e in errs]
                if done:
                    touched.append(p)
                    small = img.copy()
                    small.thumbnail((IMG_BOX, IMG_BOX), Image.LANCZOS)
                    q.put(("tilepath", p, small))
                q.put(("progress", f"Speichere {i} / {n} …", i))
            shell_refresh(touched)
            q.put(("undo", step, bool(all_done)))
            q.put(("saved", (all_done, all_errs, targets), None))

        threading.Thread(target=work, daemon=True).start()

    def _on_saved(self, all_done, all_errs, targets):
        n = len(targets)
        self._stop("")
        if all_errs:
            messagebox.showerror(APP_NAME, "\n".join(all_errs[:12]))
        if all_done:
            self.dirty = False
            self.draw_preview()
            kinds = ", ".join(sorted(set(all_done)))
            ziel = f"{n} Dateien" if n > 1 else os.path.basename(targets[0])
            self.set_status(f"Gespeichert für {ziel}: {kinds}", C["good"])
        else:
            self.set_status("Nichts gespeichert.", C["bad"])
        self._sync_targets()

    # -------------------------------------------------------------- Batch -
    def action_batch_missing(self):
        self._batch(True)

    def action_batch_all(self):
        if messagebox.askyesno(APP_NAME, "Wirklich für ALLE angezeigten Dateien neu rendern?\n"
                                         "Vorhandene Vorschaubilder werden überschrieben."):
            self._batch(False)

    def _batch(self, only_missing: bool):
        if self.busy or not self.filtered:
            return
        self.store_cfg()
        targets = (bool(self.v_png.get()), bool(self.v_emb.get()), bool(self.v_fic.get()))
        if not any(targets):
            messagebox.showinfo(APP_NAME, "Kreuze rechts mindestens ein Speicherziel an.")
            return
        files = [p for p in self.filtered if p.lower().endswith(SUPPORTED_MESH)]
        if not files:
            messagebox.showinfo(APP_NAME, "In der Auswahl sind keine renderbaren Dateien.")
            return
        if targets == (False, True, False) and not any(can_embed(p) for p in files):
            messagebox.showinfo(APP_NAME, "Nur „In die Datei einbetten“ ist angekreuzt, aber "
                                          "keine der Dateien ist ein 3MF oder GCODE.\n"
                                          "So würde nichts gespeichert.")
            return

        kw, suffix, q, stop = self.render_kwargs(), self.cfg.get("png_suffix", ""), \
            self.q, self.cancel
        self.cancel.clear()
        step = UndoStep("Stapel-Rendern")
        self._start("Suche Dateien ohne Vorschaubild …", total=len(files))

        def work():
            todo = files
            if only_missing:
                todo = []
                for i, p in enumerate(files):
                    if stop.is_set():
                        break
                    if not find_existing_thumb(p, suffix):
                        todo.append(p)
                    if i % 200 == 0:
                        q.put(("status", f"Prüfe … {i}/{len(files)}", None))
            if not todo:
                q.put(("done", "Alle Dateien haben schon ein Vorschaubild.", None))
                return
            q.put(("total", "", len(todo)))
            ok = err = 0
            folders, touched = set(), []
            for i, p in enumerate(todo, 1):
                if stop.is_set():
                    break
                try:
                    img = mesh3d.render_file(p, **kw)
                    d = os.path.dirname(p)
                    _, e2 = apply_image(p, img, suffix, targets[0], targets[1],
                                        targets[2] and d not in folders, stash=step.stash)
                    if targets[2]:
                        folders.add(d)
                    ok += 0 if e2 else 1
                    err += 1 if e2 else 0
                    touched.append(p)
                    small = img.copy()
                    small.thumbnail((IMG_BOX, IMG_BOX), Image.LANCZOS)
                    q.put(("tilepath", p, small))
                except Exception:
                    err += 1
                q.put(("progress", f"{i} / {len(todo)}  ·  "
                                   f"{short_name(os.path.basename(p), 40)}", i))
                if len(touched) >= 40:
                    shell_refresh(touched)
                    touched = []
            shell_refresh(touched)
            tail = f"{ok} gerendert" + (f", {err} fehlgeschlagen" if err else "")
            q.put(("undo", step, ok > 0))
            q.put(("done", tail + (" (abgebrochen)" if stop.is_set() else "") + ".", None))

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------ Thread-Bruecke -
    def _start(self, msg: str, total: int | None = None):
        self.busy = True
        self.btn_undo.set_enabled(False)
        for b in (self.btn_all, self.btn_allf, self.btn_save, self.btn_render):
            b.set_enabled(False)
        self.set_status(msg)
        self.prog.configure(maximum=total or 100, value=0,
                            mode="determinate" if total else "indeterminate")
        self.prog.pack(side="right", padx=(10, 0))
        self.btn_cancel.pack(side="right", padx=(10, 0))
        if not total:
            self.prog.start(30)

    def _stop(self, msg: str):
        self.busy = False
        self._update_undo()
        for b in (self.btn_all, self.btn_allf):
            b.set_enabled(True)
        self.btn_render.set_enabled(True)
        self.btn_save.set_enabled(bool(self.targets()))
        try:
            self.prog.stop()
        except Exception:
            pass
        self.prog.pack_forget()
        self.btn_cancel.pack_forget()
        if msg:
            self.set_status(msg)

    def _pump(self):
        try:
            for _ in range(200):
                kind, a, b = self.q.get_nowait()
                if kind == "slot":
                    gen, idx = a
                    if gen == self.page_gen and idx < len(self.pool):
                        self.pool[idx].set_image(b)
                elif kind == "tilepath":
                    t = self._tile_for(a)
                    if t:
                        t.set_image(b)
                elif kind == "preview":
                    self.set_preview(b, dirty=True)
                elif kind == "status":
                    self.set_status(a)
                elif kind == "total":
                    self.prog.configure(mode="determinate", maximum=max(1, b), value=0)
                elif kind == "progress":
                    self.set_status(a)
                    self.prog.configure(value=b)
                elif kind == "scanned":
                    self._on_scanned(a, b)
                elif kind == "saved":
                    self._on_saved(*a)
                elif kind == "undo":
                    self._push_undo(a, b)
                elif kind == "undone":
                    self._on_undone(*a)
                elif kind == "update":
                    self._on_update(a, b)
                elif kind == "done":
                    self._stop(a)
                elif kind == "error":
                    self._stop("Fehler: " + a)
                    messagebox.showerror(APP_NAME, a)
        except queue.Empty:
            pass
        except Exception:
            pass
        self.root.after(60, self._pump)

    # -------------------------------------------------------------- Update -
    def start_update_check(self, manual: bool = False):
        repo = (self.cfg.get("update_repo") or "").strip()
        if not repo:
            if manual:
                messagebox.showinfo(APP_NAME,
                                    "Es ist kein GitHub-Repository hinterlegt.\n\n"
                                    "Trage es im Zahnrad-Dialog ein, zum Beispiel\n"
                                    "  meuwi/Thumb3D")
            return
        if manual:
            self.set_status("Suche nach Updates …")
        q = self.q

        def work():
            try:
                info = check_update(repo)
            except Exception as e:
                info = {"error": str(e)}
            q.put(("update", info, manual))

        threading.Thread(target=work, daemon=True).start()

    def _on_update(self, info, manual):
        self.update_error = ""
        if not info:
            self.update_error = "Es wurde noch keine Version veröffentlicht."
            if manual:
                self.set_status("Keine Release-Informationen gefunden.", C["warn"])
            return
        if "error" in info:
            self.update_error = str(info["error"])
            if manual:
                messagebox.showwarning(APP_NAME,
                                       "Die Update-Prüfung hat nicht geklappt:\n"
                                       f"{info['error']}\n\n"
                                       "Prüfe die Internetverbindung und den "
                                       "Repository-Namen im Zahnrad-Dialog.")
            return

        self.latest_version = info["version"]
        if is_newer(info["version"], APP_VERSION):
            self.update_info = info
            self.show_banner()
            self.mark_update_pending(True)
            self.set_status(f"Update verfügbar: Version {info['version']}"
                            "  –  oben auf „Jetzt herunterladen“", C["good"])
        else:
            self.update_info = None
            self.mark_update_pending(False)
            if manual:
                messagebox.showinfo(APP_NAME,
                                    f"Thumb3D {APP_VERSION} ist aktuell.\n"
                                    f"Neueste veröffentlichte Version: {info['version']}")
                self.set_status("Kein Update verfügbar. Du hast die neueste Version.")

    def show_banner(self):
        """Blendet den Update-Hinweis ganz oben ein."""
        info = getattr(self, "update_info", None)
        if not info:
            return
        self.banner_lbl.configure(
            text=f"Version {info['version']} ist da – du hast {APP_VERSION}.")
        self.banner.pack(fill="x", padx=14, pady=(10, 0), before=self._first_row)

    def hide_banner(self):
        """Nur bis zum nächsten Start - beim nächsten Öffnen kommt der
        Hinweis wieder, solange das Update nicht installiert ist."""
        self.banner.pack_forget()
        if getattr(self, "update_info", None):
            self.set_status("Der Update-Hinweis ist wieder über das Zahnrad "
                            "erreichbar.", C["muted"])

    def mark_update_pending(self, pending: bool):
        """Zahnrad einfärben, solange ein Update offen ist."""
        btn = getattr(self, "btn_gear", None)
        if not btn:
            return
        btn.kind = "primary" if pending else "ghost"
        btn._draw()

    def download_update(self):
        """Laedt die Setup-Datei direkt, falls sie am Release haengt."""
        info = getattr(self, "update_info", None) or {}
        url = info.get("setup") or info.get("url") or ""
        if not url:
            return
        self._open_url(url)
        if info.get("setup"):
            messagebox.showinfo(
                APP_NAME,
                f"Der Download von Thumb3D {info.get('version', '')} läuft im "
                "Browser.\n\n"
                "Danach:\n"
                "1. Rechtsklick auf die heruntergeladene Datei → Eigenschaften\n"
                "2. Unten „Zulassen“ anhaken → OK\n"
                "3. Doppelklick – die neue Version installiert sich über die alte.\n\n"
                "Deine Einstellungen und der Rückgängig-Verlauf bleiben erhalten.\n"
                "Thumb3D sollte dabei geschlossen sein.")

    def open_release_page(self):
        info = getattr(self, "update_info", None) or {}
        url = info.get("url") or RELEASE_PAGE.format(
            repo=(self.cfg.get("update_repo") or "").strip())
        self._open_url(url)

    def _open_url(self, url: str):
        try:
            webbrowser.open(url)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Browser lässt sich nicht öffnen:\n{e}")

    # ---------------------------------------------------------- Rückgängig -
    def _push_undo(self, step: UndoStep, keep: bool):
        if not keep or not step.entries:
            shutil.rmtree(step.dir, ignore_errors=True)
            return
        self.undo_stack.append(step)
        self.undo_stack = prune_history(self.undo_stack)
        save_history(self.undo_stack)
        self._update_undo()

    def _update_undo(self):
        n = len(self.undo_stack)
        self.btn_undo.set_text(f"↶  Rückgängig ({n})" if n else "↶  Rückgängig")
        self.btn_undo.set_enabled(n > 0 and not self.busy)

    def _blocked_by(self, step: UndoStep) -> list[UndoStep]:
        """Neuere Schritte, die dieselben Dateien angefasst haben."""
        try:
            i = self.undo_stack.index(step)
        except ValueError:
            return []
        mine = {os.path.normcase(p) for p in step.files}
        return [s for s in self.undo_stack[i + 1:]
                if mine & {os.path.normcase(p) for p in s.files}]

    def action_undo(self):
        if self.undo_stack:
            self.revert_step(self.undo_stack[-1])

    def revert_step(self, step: UndoStep, parent=None):
        if self.busy:
            return
        blockers = self._blocked_by(step)
        if blockers:
            messagebox.showinfo(
                APP_NAME,
                f"Dieser Vorgang lässt sich noch nicht zurücknehmen: "
                f"{len(blockers)} neuere(r) Vorgang/Vorgänge hat/haben dieselben "
                f"Dateien noch einmal geändert.\n\n"
                f"Nimm erst den neueren zurück (z. B. „{blockers[-1].when_text()} – "
                f"{blockers[-1].label}“).", parent=parent or self.root)
            return
        n = len(step.entries)
        if not messagebox.askyesno(
                APP_NAME,
                f"Diesen Vorgang rückgängig machen?\n\n"
                f"{step.when_text()} – {step.label}\n"
                f"{n} Datei(en) werden auf den Stand von vorher zurückgesetzt."
                + ("\n\nHinweis: einige Dateien waren zu groß für eine Sicherung "
                   "und bleiben, wie sie sind." if step.skipped else ""),
                parent=parent or self.root):
            return
        try:
            self.undo_stack.remove(step)
        except ValueError:
            pass
        save_history(self.undo_stack)
        if parent is not None:
            try:
                parent.destroy()
            except Exception:
                pass
        self._start("Mache rückgängig …")
        q = self.q

        def work():
            ok, errs = step.revert()
            shell_refresh(step.files)
            q.put(("undone", (ok, errs), None))

        threading.Thread(target=work, daemon=True).start()

    # -------------------------------------------------------------- Verlauf -
    def show_history(self, parent=None):
        win = tk.Toplevel(self.root)
        win.title("Verlauf – Rückgängig")
        win.configure(bg=C["surface"])
        win.transient(self.root)
        try:
            win.grab_set()
        except tk.TclError:
            pass

        pad = tk.Frame(win, bg=C["surface"])
        pad.pack(fill="both", expand=True, padx=18, pady=16)

        tk.Label(pad, text="Gespeicherte Vorgänge", bg=C["surface"], fg=C["text"],
                 font=(FONT + " Semibold", 12), anchor="w").pack(fill="x")
        tk.Label(pad, bg=C["surface"], fg=C["muted"], font=(FONT, 9), justify="left",
                 anchor="w", wraplength=560,
                 text="Neueste zuerst. Ein Vorgang lässt sich zurücknehmen, sobald kein "
                      "neuerer Vorgang dieselben Dateien noch einmal geändert hat.\n"
                      f"Der Verlauf bleibt erhalten, bis er {MAX_UNDO_DAYS} Tage alt ist, "
                      f"mehr als {MAX_UNDO} Einträge hat oder mehr als "
                      f"{human_size(MAX_UNDO_BYTES)} belegt."
                 ).pack(fill="x", pady=(4, 12))

        box = tk.Frame(pad, bg=C["surface2"], highlightthickness=1,
                       highlightbackground=C["border"])
        box.pack(fill="both", expand=True)
        cv = tk.Canvas(box, bg=C["surface2"], highlightthickness=0, width=580, height=300)
        sb = ttk.Scrollbar(box, orient="vertical", command=cv.yview,
                           style="Vertical.TScrollbar")
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(cv, bg=C["surface2"])
        cv.create_window((0, 0), window=inner, anchor="nw", width=566)
        inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
        cv.bind("<MouseWheel>", lambda e: cv.yview_scroll(-1 if e.delta > 0 else 1, "units"))

        if not self.undo_stack:
            tk.Label(inner, text="\nNoch keine gespeicherten Vorgänge.\n", bg=C["surface2"],
                     fg=C["faint"], font=(FONT, 10)).pack()

        for step in reversed(self.undo_stack):
            row = tk.Frame(inner, bg=C["surface2"])
            row.pack(fill="x", padx=10, pady=6)
            txt = tk.Frame(row, bg=C["surface2"])
            txt.pack(side="left", fill="x", expand=True)
            tk.Label(txt, text=f"{step.when_text()}   ·   {step.label}", bg=C["surface2"],
                     fg=C["text"], font=(FONT, 10), anchor="w").pack(fill="x")
            files = step.files
            vorschau = ", ".join(short_name(os.path.basename(p), 22) for p in files[:2])
            rest = f"  … +{len(files) - 2}" if len(files) > 2 else ""
            tk.Label(txt, text=f"{len(files)} Datei(en):  {vorschau}{rest}",
                     bg=C["surface2"], fg=C["faint"], font=(FONT, 8),
                     anchor="w").pack(fill="x")
            blocked = self._blocked_by(step)
            b = Button(row, "Rückgängig", lambda s=step, w=win: self.revert_step(s, w),
                       height=28, width=112)
            b.pack(side="right", padx=(10, 0))
            if blocked:
                b.set_enabled(False)
            tk.Frame(inner, bg=C["border"], height=1).pack(fill="x", padx=6)

        foot = tk.Frame(pad, bg=C["surface"])
        foot.pack(fill="x", pady=(12, 0))
        tk.Label(foot, text=f"Belegter Platz: {human_size(history_size())}",
                 bg=C["surface"], fg=C["muted"], font=(FONT, 9)).pack(side="left")
        Button(foot, "Schließen", win.destroy, width=110).pack(side="right")
        Button(foot, "Verlauf löschen", lambda: self._wipe_history(win),
               width=145).pack(side="right", padx=(0, 10))

        win.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_width()) // 2
        win.geometry(f"+{max(0, x)}+{self.root.winfo_rooty() + 110}")

    def _wipe_history(self, win=None):
        if not messagebox.askyesno(
                APP_NAME, "Den kompletten Rückgängig-Verlauf löschen?\n\n"
                          "Die Sicherungskopien werden entfernt – bereits gespeicherte "
                          "Vorschaubilder bleiben natürlich, wie sie sind.",
                parent=win or self.root):
            return
        self.undo_stack = []
        clear_history()
        self._update_undo()
        self.set_status("Rückgängig-Verlauf gelöscht.")
        if win is not None:
            try:
                win.destroy()
            except Exception:
                pass

    def _on_undone(self, ok, errs):
        self._stop("")
        save_history(self.undo_stack)
        self._update_undo()
        if errs:
            messagebox.showerror(APP_NAME, "Nicht alles konnte zurückgesetzt werden:\n"
                                 + "\n".join(errs[:10]))
        self.set_status(f"{ok} Datei(en) zurückgesetzt.", C["good"] if ok else C["muted"])
        self.show_page()
        if self.current_path:
            cur = self.current_path
            self.current_path = None
            self._set_current(cur)

    # -------------------------------------------------------------- Extras -
    def show_extras(self):
        win = tk.Toplevel(self.root)
        win.title("Einstellungen")
        win.configure(bg=C["surface"])
        win.resizable(False, False)
        win.transient(self.root)
        try:
            win.grab_set()
        except tk.TclError:
            pass

        pad = tk.Frame(win, bg=C["surface"])
        pad.pack(padx=22, pady=18)

        # ---------------------------------------------------------- Updates
        tk.Label(pad, text="Updates", bg=C["surface"], fg=C["text"],
                 font=(FONT + " Semibold", 12), anchor="w").pack(fill="x")

        # Wartet ein Update? Dann steht das hier ganz oben und auffaellig.
        if self.update_info:
            box = tk.Frame(pad, bg=C["accent"])
            box.pack(fill="x", pady=(8, 4))
            inner = tk.Frame(box, bg=C["accent"])
            inner.pack(fill="x", padx=12, pady=10)
            tk.Label(inner, bg=C["accent"], fg=C["on_accent"], anchor="w",
                     font=(FONT + " Semibold", 11),
                     text=f"⬇  Version {self.update_info['version']} ist verfügbar"
                     ).pack(fill="x")
            tk.Label(inner, bg=C["accent"], fg=C["on_accent"], anchor="w",
                     font=(FONT, 9),
                     text=f"Installiert ist {APP_VERSION}. Die neue Version "
                          "installiert sich über die alte."
                     ).pack(fill="x", pady=(2, 8))
            rowd = tk.Frame(inner, bg=C["accent"])
            rowd.pack(fill="x")
            Button(rowd, "Jetzt herunterladen",
                   lambda: (win.destroy(), self.download_update()),
                   height=30).pack(side="left")
            Button(rowd, "Was ist neu?", self.open_release_page,
                   height=30).pack(side="left", padx=(8, 0))
        else:
            state = "Stand: unbekannt."
            if self.latest_version:
                state = (f"Neueste veröffentlichte Version: {self.latest_version} – "
                         f"du hast {APP_VERSION}. Alles aktuell.")
            elif self.update_error:
                state = f"Letzte Prüfung ohne Ergebnis: {self.update_error}"
            tk.Label(pad, text=state, bg=C["surface"], fg=C["muted"],
                     font=(FONT, 9), anchor="w", wraplength=430,
                     justify="left").pack(fill="x", pady=(8, 2))

        tk.Label(pad, bg=C["surface"], fg=C["muted"], font=(FONT, 9), justify="left",
                 anchor="w", wraplength=430,
                 text="Thumb3D sieht bei jedem Start bei GitHub nach, ob eine neuere "
                      "Version veröffentlicht wurde, und zeigt sie oben im Fenster an. "
                      "Heruntergeladen oder installiert wird nichts von allein.\n"
                      "Ohne eingetragenes Repository nimmt das Programm keine "
                      "Verbindung ins Internet auf."
                 ).pack(fill="x", pady=(6, 8))

        rowu = tk.Frame(pad, bg=C["surface"])
        rowu.pack(fill="x")
        tk.Label(rowu, text="Repository", bg=C["surface"], fg=C["muted"],
                 font=(FONT, 9)).pack(side="left", padx=(0, 8))
        self.v_repo = tk.StringVar(value=self.cfg.get("update_repo", ""))
        Entry(rowu, self.v_repo, "z. B. meuwi/Thumb3D", width=250).pack(side="left")

        self.v_upd = tk.BooleanVar(value=bool(self.cfg.get("update_check", True)))
        CheckRow(pad, "Beim Start nach Updates suchen", self.v_upd, width=430).pack(
            fill="x", pady=(6, 6))

        rowu2 = tk.Frame(pad, bg=C["surface"])
        rowu2.pack(fill="x", pady=(0, 4))

        def save_upd(and_check=False):
            self.cfg["update_repo"] = self.v_repo.get().strip()
            self.cfg["update_check"] = bool(self.v_upd.get())
            save_settings(self.cfg)
            self.set_status("Update-Einstellungen gespeichert.")
            if and_check:
                self.start_update_check(manual=True)

        Button(rowu2, "Übernehmen", lambda: save_upd(False), width=130).pack(side="left")
        Button(rowu2, "Jetzt nach Update suchen", lambda: save_upd(True),
               kind="primary", width=210).pack(side="left", padx=(10, 0))

        tk.Frame(pad, bg=C["border"], height=1).pack(fill="x", pady=16)

        tk.Label(pad, text="Explorer-Rechtsklick", bg=C["surface"], fg=C["text"],
                 font=(FONT + " Semibold", 12), anchor="w").pack(fill="x")
        tk.Label(pad, bg=C["surface"], fg=C["muted"], font=(FONT, 9), justify="left",
                 anchor="w", wraplength=430,
                 text="Fügt im Windows-Explorer den Eintrag „Vorschaubild erzeugen "
                      "(Thumb3D)“ hinzu – für STL-, 3MF-, OBJ- und GCODE-Dateien sowie "
                      "für Ordner. Ein Rechtsklick öffnet die Datei dann direkt hier.\n"
                      "Der Eintrag wird nur für dein Benutzerkonto gesetzt "
                      "(HKEY_CURRENT_USER), Administratorrechte sind nicht nötig."
                 ).pack(fill="x", pady=(6, 14))

        state = tk.Label(pad, text="", bg=C["surface"], fg=C["muted"], font=(FONT, 9),
                         anchor="w")
        state.pack(fill="x", pady=(0, 10))

        row = tk.Frame(pad, bg=C["surface"])
        row.pack(fill="x")

        def refresh():
            if not IS_WINDOWS:
                state.configure(text="Nur unter Windows verfügbar.", fg=C["faint"])
                b_add.set_enabled(False)
                b_del.set_enabled(False)
                return
            if not exe_path():
                state.configure(text="Nur mit der fertigen Thumb3D.exe möglich, "
                                     "nicht beim Start aus dem Quelltext.", fg=C["warn"])
                b_add.set_enabled(False)
                b_del.set_enabled(False)
                return
            on = ctx_installed()
            state.configure(text="Status: " + ("eingerichtet ✓" if on else "nicht eingerichtet"),
                            fg=C["good"] if on else C["muted"])
            b_add.set_enabled(not on)
            b_del.set_enabled(on)

        def add():
            try:
                ctx_install()
                self.set_status("Explorer-Eintrag hinzugefügt.", C["good"])
            except Exception as e:
                messagebox.showerror(APP_NAME, str(e), parent=win)
            refresh()

        def rem():
            try:
                ctx_remove()
                self.set_status("Explorer-Eintrag entfernt.", C["muted"])
            except Exception as e:
                messagebox.showerror(APP_NAME, str(e), parent=win)
            refresh()

        b_add = Button(row, "Eintrag hinzufügen", add, kind="primary", width=175)
        b_add.pack(side="left")
        b_del = Button(row, "Eintrag entfernen", rem, width=165)
        b_del.pack(side="left", padx=(10, 0))
        Button(row, "Schließen", win.destroy, width=110).pack(side="right")
        refresh()

        win.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - win.winfo_width()) // 2
        y = self.root.winfo_rooty() + 140
        win.geometry(f"+{max(0, x)}+{max(0, y)}")

    # --------------------------------------------------------------- Hilfe -
    def show_help(self):
        dnd = ("\n• Drag & Drop: 3D-Dateien ins Fenster ziehen zum Öffnen. Ein Bild direkt\n"
               "  auf eine Kachel ziehen weist es genau dieser Datei zu.\n") if HAS_DND else "\n"
        messagebox.showinfo(
            f"{APP_NAME} {APP_VERSION}",
            "EINZELNE DATEI MIT EIGENEM BILD VERSEHEN\n"
            "1. Kachel anklicken – rechts steht dann „SPEICHERN FÜR: <Dateiname>“.\n"
            "2. „Eigenes Bild …“ (oder Zwischenablage, oder Bild auf die Kachel ziehen).\n"
            "3. Unten ankreuzen, wohin, und auf „Speichern“.\n\n"
            "EIN BILD FÜR MEHRERE DATEIEN\n"
            "Ein geladenes Bild bleibt rechts stehen, bis du es speicherst oder\n"
            "auf „verwerfen“ klickst – du kannst also in Ruhe aussuchen.\n"
            "Setze in den Kacheln oben links die Häkchen; angehakte Dateien sind\n"
            "das Ziel, der Knopf heißt dann „Für N Dateien speichern“.\n"
            "Ohne Häkchen gilt einfach die angeklickte Kachel.\n"
            "Schneller: „Alle anhaken“ / „Häkchen leeren“, Strg+Klick, Umschalt+Klick\n"
            "für einen Bereich, Strg+A für alles, Esc leert die Häkchen.\n\n"
            "WOHIN DAS BILD KANN\n"
            "• PNG daneben legen – aus modell.stl wird modell.png im selben Ordner.\n"
            "  Geht bei jedem Dateityp.\n"
            "• In die Datei einbetten – nur 3MF und GCODE haben dafür Platz vorgesehen.\n"
            "  Bei STL und OBJ ist das technisch nicht möglich, die Option ist dann grau.\n"
            "• Als Ordner-Vorschau – der Explorer zeigt das Bild als Symbol des Ordners.\n"
            "  Wirkt manchmal erst nach F5 oder Explorer-Neustart.\n\n"
            "DATEITYPEN AUS- UND EINBLENDEN\n"
            "In der Leiste „Anzeigen“ hat jeder Typ ein eigenes Häkchen: 3MF, STL,\n"
            "OBJ, GCODE. Nimm einfach das Häkchen weg, was dich nicht interessiert –\n"
            "die Auswahl bleibt gespeichert, auch nach dem Neustart.\n"
            "STL kann kein Bild einbetten; PNG daneben legen und Ordner-Vorschau\n"
            "funktionieren aber. Wer STL nur beim Drucken braucht, blendet es aus.\n"
            "Öffnest du gezielt eine Datei eines ausgeblendeten Typs, setzt sich das\n"
            "Häkchen von selbst wieder – sonst würdest du nichts sehen.\n\n"
            "3MF UND DER EXPLORER\n"
            "Bei 3MF werden alle Stellen beschrieben, an denen ein Vorschaubild liegen\n"
            "kann: das Paket-Vorschaubild, das Plattenbild (Metadata/plate_1.png) und\n"
            "die MakerWorld-Titelbilder (Auxiliaries/.thumbnails). Der Explorer merkt\n"
            "sich Miniaturansichten aber gern; wenn das alte Bild kleben bleibt: F5,\n"
            "Ordner neu öffnen, oder Ansicht einmal auf „Details“ und zurück auf\n"
            "„Große Symbole“.\n\n"
            "RÜCKGÄNGIG\n"
            "Der Knopf oben links (oder Strg+Z) setzt den letzten Speichervorgang\n"
            "komplett zurück – auch einen ganzen Stapellauf. Dafür wird vor jedem\n"
            "Überschreiben eine Sicherungskopie angelegt.\n"
            "Der Verlauf überlebt das Schließen des Programms: über „Verlauf“ kommst\n"
            "du auch morgen noch an das heran, was du gestern gespeichert hast.\n"
            "Aufgehoben wird bis 90 Tage / 60 Vorgänge / 3 GB, danach fällt das\n"
            "Älteste weg. Im Verlauf lässt sich alles auch von Hand löschen.\n\n"
            "MEHRERE AUF EINMAL\n"
            "„Alle fehlenden rendern“ arbeitet alle gerade angezeigten Dateien ab –\n"
            "also alle Seiten, und bei gesetztem Filter nur die Treffer.\n\n"
            "UPDATES\n"
            "Beim Start sieht Thumb3D nach, ob es eine neuere Version gibt. Falls ja,\n"
            "steht ganz oben ein blauer Balken mit „Jetzt herunterladen“, und das\n"
            "Zahnrad leuchtet blau, bis das Update installiert ist. Das ✕ blendet den\n"
            "Balken nur bis zum nächsten Start aus.\n"
            + dnd +
            "\nGroße Ordner: unten mit ◀ ▶ blättern, oben rechts nach Namen filtern.")


def main():
    root = TkinterDnD.Tk() if HAS_DND else tk.Tk()
    root.title(APP_NAME)
    root.geometry("1300x880")
    root.minsize(1140, 720)
    try:
        icon = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))),
                            "app.ico")
        if os.path.isfile(icon):
            root.iconbitmap(icon)
    except Exception:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc()
        try:
            messagebox.showerror(APP_NAME, traceback.format_exc())
        except Exception:
            pass
