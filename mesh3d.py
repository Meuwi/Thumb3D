"""
mesh3d.py - Laden von 3D-Dateien (STL / 3MF / OBJ) und Rendern von Vorschaubildern.

Kein OpenGL noetig: der Renderer ist ein reiner Software-Renderer auf Basis von
Pillow + NumPy und laeuft damit auf jedem Windows-PC ohne Treiber-Gefrickel.
"""

from __future__ import annotations

import io
import math
import os
import re
import struct
import time
import zipfile
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

SUPPORTED_MESH = (".stl", ".3mf", ".obj")
SUPPORTED_GCODE = (".gcode", ".gco", ".g")
SUPPORTED_ALL = SUPPORTED_MESH + SUPPORTED_GCODE

# Ab dieser Dreiecksanzahl wird ausgeduennt (sonst dauert es ewig).
MAX_TRIANGLES = 1_500_000


class MeshError(Exception):
    pass


# ---------------------------------------------------------------- Laden -----

def load_mesh(path: str) -> np.ndarray:
    """Gibt ein Array (N, 3, 3) float32 zurueck: N Dreiecke a 3 Punkte a xyz."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".stl":
        tris = _load_stl(path)
    elif ext == ".3mf":
        tris = _load_3mf(path)
    elif ext == ".obj":
        tris = _load_obj(path)
    else:
        raise MeshError(f"Format {ext} wird nicht unterstuetzt.")

    if tris is None or len(tris) == 0:
        raise MeshError("Die Datei enthaelt keine Geometrie.")

    if len(tris) > MAX_TRIANGLES:
        idx = np.linspace(0, len(tris) - 1, MAX_TRIANGLES).astype(np.int64)
        tris = tris[idx]
    return tris


def _load_stl(path: str) -> np.ndarray:
    size = os.path.getsize(path)
    with open(path, "rb") as fh:
        head = fh.read(84)
        if len(head) < 84:
            raise MeshError("STL-Datei ist zu kurz / beschaedigt.")
        count = struct.unpack("<I", head[80:84])[0]
        expected = 84 + count * 50
        is_binary = abs(expected - size) <= 2 and count > 0
        if not is_binary:
            # Heuristik ueber den Dateianfang
            if head[:6].lower().lstrip().startswith(b"solid"):
                fh.seek(0)
                return _parse_ascii_stl(fh.read().decode("utf-8", "ignore"))
            if count == 0:
                raise MeshError("STL enthaelt 0 Dreiecke.")
        fh.seek(84)
        raw = np.frombuffer(fh.read(count * 50), dtype=np.uint8)

    if raw.size < count * 50:
        count = raw.size // 50
        raw = raw[: count * 50]
    if count == 0:
        raise MeshError("STL enthaelt 0 Dreiecke.")
    raw = raw.reshape(count, 50)
    verts = raw[:, 12:48].copy().view("<f4").reshape(count, 3, 3)
    return np.ascontiguousarray(verts, dtype=np.float32)


def _parse_ascii_stl(text: str) -> np.ndarray:
    nums = re.findall(r"vertex\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)", text)
    if not nums:
        raise MeshError("Keine Vertices in der ASCII-STL gefunden.")
    arr = np.array(nums, dtype=np.float32)
    n = len(arr) // 3
    return arr[: n * 3].reshape(n, 3, 3)


def _load_obj(path: str) -> np.ndarray:
    verts: list[tuple[float, float, float]] = []
    faces: list[tuple[int, int, int]] = []
    with open(path, "r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if line.startswith("v "):
                p = line.split()
                verts.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                parts = line.split()[1:]
                idx = []
                for p in parts:
                    tok = p.split("/")[0]
                    if not tok:
                        continue
                    i = int(tok)
                    idx.append(i - 1 if i > 0 else len(verts) + i)
                for k in range(1, len(idx) - 1):
                    faces.append((idx[0], idx[k], idx[k + 1]))
    if not faces:
        raise MeshError("OBJ enthaelt keine Flaechen.")
    v = np.array(verts, dtype=np.float32)
    f = np.array(faces, dtype=np.int64)
    return v[f]


_NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"


def _load_3mf(path: str) -> np.ndarray:
    with zipfile.ZipFile(path) as zf:
        model_names = [n for n in zf.namelist() if n.lower().endswith(".model")]
        if not model_names:
            raise MeshError("Keine .model-Datei im 3MF gefunden.")
        # Hauptmodell bevorzugen
        model_names.sort(key=lambda n: (0 if "3dmodel" in n.lower() else 1, len(n)))
        chunks: list[np.ndarray] = []
        for name in model_names:
            try:
                chunks.extend(_parse_3mf_model(zf.read(name)))
            except Exception:
                continue
            if chunks:
                break
    if not chunks:
        raise MeshError("3MF enthaelt keine lesbare Geometrie.")
    return np.concatenate(chunks, axis=0).astype(np.float32)


def _parse_3mf_model(data: bytes) -> list[np.ndarray]:
    root = ET.fromstring(data)
    tag = root.tag
    ns = tag[: tag.index("}") + 1] if "}" in tag else ""

    objects: dict[str, dict] = {}
    for obj in root.iter(f"{ns}object"):
        oid = obj.get("id")
        mesh = obj.find(f"{ns}mesh")
        entry: dict = {"tris": None, "components": []}
        if mesh is not None:
            vs = mesh.find(f"{ns}vertices")
            ts = mesh.find(f"{ns}triangles")
            if vs is not None and ts is not None:
                vlist = [
                    (float(v.get("x", 0)), float(v.get("y", 0)), float(v.get("z", 0)))
                    for v in vs
                ]
                tlist = [
                    (int(t.get("v1")), int(t.get("v2")), int(t.get("v3"))) for t in ts
                ]
                if vlist and tlist:
                    va = np.array(vlist, dtype=np.float32)
                    ta = np.array(tlist, dtype=np.int64)
                    ta = ta[(ta >= 0).all(axis=1) & (ta < len(va)).all(axis=1)]
                    if len(ta):
                        entry["tris"] = va[ta]
        comps = obj.find(f"{ns}components")
        if comps is not None:
            for c in comps:
                entry["components"].append((c.get("objectid"), _mat(c.get("transform"))))
        objects[oid] = entry

    build = root.find(f"{ns}build")
    items = []
    if build is not None:
        for it in build:
            items.append((it.get("objectid"), _mat(it.get("transform"))))
    if not items:
        items = [(oid, np.eye(4, dtype=np.float32)) for oid in objects]

    out: list[np.ndarray] = []

    def emit(oid, mat, depth=0):
        if depth > 8 or oid not in objects:
            return
        e = objects[oid]
        if e["tris"] is not None:
            out.append(_apply(e["tris"], mat))
        for cid, cmat in e["components"]:
            emit(cid, mat @ cmat, depth + 1)

    for oid, mat in items:
        emit(oid, mat)
    return out


def _mat(s: str | None) -> np.ndarray:
    m = np.eye(4, dtype=np.float32)
    if not s:
        return m
    v = [float(x) for x in s.replace(",", " ").split()]
    if len(v) != 12:
        return m
    m[:3, :3] = np.array(v[:9], dtype=np.float32).reshape(3, 3).T
    m[:3, 3] = v[9:12]
    return m


def _apply(tris: np.ndarray, mat: np.ndarray) -> np.ndarray:
    flat = tris.reshape(-1, 3)
    out = flat @ mat[:3, :3].T + mat[:3, 3]
    return out.reshape(tris.shape).astype(np.float32)


# ------------------------------------------------------------- Rendern -----

PRESET_COLORS = {
    "Orange":      (243, 146, 55),
    "Hellgrau":    (208, 212, 218),
    "Anthrazit":   (108, 116, 128),
    "Blau":        (86, 141, 220),
    "Gruen":       (98, 186, 128),
    "Rot":         (214, 92, 88),
    "Gold":        (214, 175, 88),
    "Tuerkis":     (80, 190, 196),
    "Violett":     (154, 122, 214),
}

BG_PRESETS = {
    "Hell (Verlauf)":  ((250, 251, 253), (223, 228, 236)),
    "Dunkel (Verlauf)": ((52, 57, 66), (26, 29, 35)),
    "Weiss":           ((255, 255, 255), (255, 255, 255)),
    "Transparent":     (None, None),
}


def render_mesh(
    tris: np.ndarray,
    size: int = 512,
    azimuth: float = 35.0,
    elevation: float = 25.0,
    color: tuple[int, int, int] = PRESET_COLORS["Orange"],
    background: str = "Hell (Verlauf)",
    shadow: bool = True,
    supersample: int = 3,
    margin: float = 0.10,
) -> Image.Image:
    """Rendert das Mesh und gibt ein quadratisches RGBA-Bild zurueck."""
    ss = max(1, min(4, int(supersample)))
    # Bei sehr vielen Dreiecken die Qualitaetsstufe automatisch senken,
    # sonst dauert ein einzelnes Vorschaubild Minuten.
    n_tris = len(tris)
    if n_tris > 800_000:
        ss = 1
    elif n_tris > 300_000:
        ss = min(ss, 2)
    S = size * ss

    # --- Kamerabasis (Z ist oben) ---
    az = math.radians(azimuth)
    el = math.radians(max(-89.0, min(89.0, elevation)))
    d = np.array([math.cos(el) * math.cos(az),
                  math.cos(el) * math.sin(az),
                  math.sin(el)], dtype=np.float64)
    world_up = np.array([0.0, 0.0, 1.0])
    if abs(np.dot(d, world_up)) > 0.999:
        world_up = np.array([0.0, 1.0, 0.0])
    right = np.cross(world_up, d)
    right /= np.linalg.norm(right)
    camup = np.cross(d, right)

    pts = tris.reshape(-1, 3).astype(np.float64)
    center = (pts.min(axis=0) + pts.max(axis=0)) / 2.0
    local = pts - center

    x = local @ right
    y = local @ camup
    z = local @ d  # groesser = naeher an der Kamera

    span = max(x.max() - x.min(), y.max() - y.min(), 1e-9)
    scale = (S * (1.0 - 2 * margin)) / span
    px = x * scale + S / 2.0
    py = S / 2.0 - y * scale

    px = px.reshape(-1, 3)
    py = py.reshape(-1, 3)
    zz = z.reshape(-1, 3)

    # --- Normalen + Rueckseiten entfernen ---
    v0, v1, v2 = tris[:, 0].astype(np.float64), tris[:, 1].astype(np.float64), tris[:, 2].astype(np.float64)
    n = np.cross(v1 - v0, v2 - v0)
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    ln[ln == 0] = 1.0
    n = n / ln

    facing = n @ d
    front = facing > 0.0
    if front.sum() < len(tris) * 0.02:      # Normalen kaputt -> alles zeichnen
        front = np.ones(len(tris), dtype=bool)
        two_sided = True
    else:
        two_sided = False

    px, py, zz, n, facing = px[front], py[front], zz[front], n[front], facing[front]
    if two_sided:
        n = n * np.sign(facing)[:, None]

    # --- Beleuchtung (Lambert + Rim + Ambient Occlusion von oben) ---
    key = 0.50 * right + 0.55 * camup + 0.70 * d
    key /= np.linalg.norm(key)
    fill = -0.65 * right - 0.10 * camup + 0.55 * d
    fill /= np.linalg.norm(fill)

    lam = np.clip(n @ key, 0, 1)
    lam2 = np.clip(n @ fill, 0, 1)
    up = np.clip(n[:, 2], -1, 1) * 0.5 + 0.5     # oben heller
    rim = np.clip(1.0 - np.abs(facing), 0, 1) ** 3

    inten = 0.26 + 0.55 * lam + 0.16 * lam2 + 0.22 * up
    spec = np.clip(n @ key, 0, 1) ** 42 * 0.28

    base = np.array(color, dtype=np.float64)
    cols = base[None, :] * inten[:, None]
    cols += 255.0 * spec[:, None]
    cols += np.array([235, 240, 250])[None, :] * (rim * 0.30)[:, None]
    cols = np.clip(cols, 0, 255).astype(np.uint8)

    # --- Maler-Algorithmus: hinten zuerst ---
    order = np.argsort(zz.min(axis=1), kind="stable")

    layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    drw = ImageDraw.Draw(layer)
    xs = px.astype(np.float32)
    ys = py.astype(np.float32)
    for i in order:
        c = cols[i]
        drw.polygon(
            [(xs[i, 0], ys[i, 0]), (xs[i, 1], ys[i, 1]), (xs[i, 2], ys[i, 2])],
            fill=(int(c[0]), int(c[1]), int(c[2]), 255),
            outline=(int(c[0]), int(c[1]), int(c[2]), 255),
        )

    # --- Hintergrund ---
    top, bottom = BG_PRESETS.get(background, BG_PRESETS["Hell (Verlauf)"])
    if top is None:
        canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    else:
        canvas = _gradient(S, top, bottom)

    # --- weicher Schlagschatten ---
    if shadow and top is not None:
        alpha = layer.split()[3]
        blur = alpha.filter(ImageFilter.GaussianBlur(S * 0.030))
        sh = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        sh.putalpha(blur.point(lambda v: int(v * 0.38)))
        canvas.alpha_composite(sh, (int(S * 0.012), int(S * 0.022)))

    canvas.alpha_composite(layer)
    if ss > 1:
        canvas = canvas.resize((size, size), Image.LANCZOS)
    return canvas


def _gradient(s: int, top, bottom) -> Image.Image:
    t = np.linspace(0.0, 1.0, s)[:, None]
    col = np.array(top, dtype=np.float64)[None, :] * (1 - t) + \
          np.array(bottom, dtype=np.float64)[None, :] * t
    arr = np.repeat(col[:, None, :], s, axis=1).astype(np.uint8)
    img = Image.fromarray(arr, "RGB").convert("RGBA")
    return img


def render_file(path: str, **kw) -> Image.Image:
    ext = os.path.splitext(path)[1].lower()
    if ext in SUPPORTED_GCODE:
        img = extract_gcode_thumbnail(path)
        if img is None:
            raise MeshError("In dieser GCODE-Datei ist kein Vorschaubild enthalten.")
        size = kw.get("size", 512)
        return _fit_square(img, size, kw.get("background", "Hell (Verlauf)"))
    return render_mesh(load_mesh(path), **kw)


def _fit_square(img: Image.Image, size: int, background: str) -> Image.Image:
    img = img.convert("RGBA")
    img.thumbnail((size, size), Image.LANCZOS)
    top, bottom = BG_PRESETS.get(background, BG_PRESETS["Hell (Verlauf)"])
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0)) if top is None else _gradient(size, top, bottom)
    canvas.alpha_composite(img, ((size - img.width) // 2, (size - img.height) // 2))
    return canvas


# ------------------------------------------------- eigenes Bild aufbereiten -

def prepare_user_image(path: str, size: int = 512, mode: str = "cover",
                       background: str = "Hell (Verlauf)") -> Image.Image:
    """Bringt ein beliebiges Bild auf ein quadratisches Thumbnail-Format."""
    img = Image.open(path)
    img = img.convert("RGBA")
    if mode == "cover":
        r = max(size / img.width, size / img.height)
        new = img.resize((max(1, round(img.width * r)), max(1, round(img.height * r))), Image.LANCZOS)
        left = (new.width - size) // 2
        topc = (new.height - size) // 2
        return new.crop((left, topc, left + size, topc + size))
    return _fit_square(img, size, background)


# ---------------------------------------------------- 3MF-Thumbnail schreiben

_THUMB_REL = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail"
_THUMB_PATH = "Metadata/thumbnail.png"

# Titelbilder eines MakerWorld-Projekts (Auxiliaries/.thumbnails). Die Groessen
# stammen aus einer Original-Datei von Bambu Studio / MakerWorld. Windows
# zeigt in der Vorschau nur herunter-, nie hochskaliert: ein 240x180-Bild
# bleibt also klein. Deshalb wird jedes Bild mindestens in der Original-
# groesse geschrieben. Der Explorer zeigt thumbnail_3mf (240x180) in der
# Vorschau und vergroessert nie - deshalb alle drei auf 680x510.
COVER_SIZES = {
    "thumbnail_3mf": (680, 510),
    "thumbnail_middle": (680, 510),
    "thumbnail_small": (680, 510),
}


def _cover_size(name: str, old: tuple[int, int]) -> tuple[int, int]:
    """Soll-Groesse eines Titelbilds; gross genug, nie kleiner als das alte."""
    key = os.path.splitext(os.path.basename(name).lower())[0]
    w, h = COVER_SIZES.get(key, old)
    return max(w, old[0]), max(h, old[1])


def _png_bytes(img: Image.Image, size: int | None = None) -> bytes:
    im = img.convert("RGBA")
    if size:
        im = im.resize((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _edge_color(im: Image.Image) -> tuple[int, int, int, int]:
    """Mittelwert der vier Eckpunkte - taugt als Fuellfarbe beim Einpassen."""
    rgba = im.convert("RGBA")
    w, h = rgba.size
    pts = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    cols = [rgba.getpixel(p) for p in pts]
    return tuple(sum(c[i] for c in cols) // len(cols) for i in range(4))  # type: ignore


def _fit_bytes(img: Image.Image, w: int, h: int, ext: str = ".png") -> bytes:
    """Bild mittig in ein w x h grosses Feld einpassen - ohne zu verzerren.

    Die Plattenbilder der Slicer sind quadratisch, die Titelbilder fuer
    MakerWorld dagegen 4:3. Einfaches Skalieren wuerde sie in die Breite
    ziehen, deshalb wird der Rest mit der Randfarbe des Bildes aufgefuellt.
    """
    src = img.convert("RGBA")
    if src.size == (w, h):
        fitted = src
    else:
        scale = min(w / src.width, h / src.height)
        nw = max(1, round(src.width * scale))
        nh = max(1, round(src.height * scale))
        fitted = Image.new("RGBA", (w, h), _edge_color(src))
        fitted.paste(src.resize((nw, nh), Image.LANCZOS),
                     ((w - nw) // 2, (h - nh) // 2))

    buf = io.BytesIO()
    if ext.lower() in (".jpg", ".jpeg"):
        bg = Image.new("RGB", fitted.size, (255, 255, 255))
        bg.paste(fitted, mask=fitted.split()[3])
        bg.save(buf, "JPEG", quality=92)
    else:
        fitted.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _is_cover(name: str) -> bool:
    """Projekt-Titelbild (MakerWorld) - aber nicht das kleine Listenbild."""
    low = name.lower()
    return "/.thumbnails/" in low and "small" not in os.path.basename(low)


def _at_least(w: int, h: int, min_edge: int) -> tuple[int, int]:
    """Seitenverhaeltnis behalten, laengere Kante auf min_edge bringen."""
    longest = max(w, h)
    if longest >= min_edge or longest <= 0:
        return w, h
    f = min_edge / longest
    return max(1, round(w * f)), max(1, round(h * f))


def replace_file(tmp: str, path: str, tries: int = 12) -> None:
    """os.replace mit Geduld - Explorer/Slicer/Virenscanner halten Dateien kurz fest."""
    last = None
    for i in range(tries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError as e:
            last = e
            time.sleep(0.25 * (i + 1))
    try:
        os.remove(tmp)
    except OSError:
        pass
    raise PermissionError(
        "Die Datei ist gerade durch ein anderes Programm gesperrt "
        "(Explorer-Vorschau, Slicer oder Virenscanner). Bitte kurz warten "
        "und noch einmal versuchen."
    ) from last


def embed_3mf_thumbnail(path: str, img: Image.Image) -> None:
    """Schreibt das Bild in die 3MF-Datei (in-place).

    Eine 3MF-Datei kann das Vorschaubild an mehreren Stellen fuehren, und
    verschiedene Programme schauen an verschiedenen Stellen nach:

    * `Metadata/thumbnail.png` - Paket-Thumbnail nach OPC-Standard
    * `Metadata/plate_*.png`   - Plattenbilder; die liest die
      Explorer-Erweiterung von Bambu Studio / Orca Slicer
    * `Auxiliaries/.thumbnails/thumbnail_*.png` - Titelbild eines
      Bambu-Studio-Projekts, das fuer MakerWorld vorbereitet wurde. Ist so
      eines vorhanden, zeigt der Windows-Explorer genau dieses an.
    * das Ziel der Thumbnail-Beziehung in `_rels/.rels` - je nach Datei zeigt
      die auf eine der obigen Dateien

    Alle Stellen werden ersetzt. Wird nur eine davon vergessen, sieht man im
    Explorer weiter das alte Bild.
    """
    with zipfile.ZipFile(path) as zf:
        items = [(i, zf.read(i.filename)) for i in zf.infolist() if not i.is_dir()]

    data = {name: blob for (info, blob) in items for name in [info.filename]}

    def find(name: str) -> str | None:
        low = name.lower()
        return next((n for n in data if n.lower() == low), None)

    # --- Welche Bilder muessen ersetzt werden? ----------------------------
    targets: set[str] = {_THUMB_PATH}

    # Plattenbilder der Slicer (plate_1.png, plate_1_small.png, ...).
    # plate_no_light_*, top_* und pick_* sind Interna von Bambu Studio und
    # bleiben unangetastet - die duerfen nicht ueberschrieben werden.
    plate_re = re.compile(r"(?:^|/)plate[_-]?(\d+)(_small)?\.png$", re.I)
    plates = [n for n in data if plate_re.search(n)]
    targets.update(plates)

    # Titelbilder eines MakerWorld-Projekts
    covers = [n for n in data
              if "/.thumbnails/" in n.lower()
              and n.lower().endswith((".png", ".jpg", ".jpeg"))]
    targets.update(covers)

    # Ziel der Thumbnail-Beziehung, falls die woanders hinzeigt
    rels_name = find("_rels/.rels")
    rels_txt = data[rels_name].decode("utf-8", "ignore") if rels_name else ""
    for m in re.finditer(r"<Relationship\b[^>]*>", rels_txt, re.I):
        tag = m.group(0)
        if _THUMB_REL.lower() not in tag.lower():
            continue
        t = re.search(r'Target\s*=\s*"([^"]+)"', tag, re.I)
        if t:
            real = find(t.group(1).lstrip("/"))
            if real:
                targets.add(real)

    # Plattenbilder nur dann erfinden, wenn die Datei ueberhaupt kein
    # Vorschaubild mitbringt - sonst legen wir Bambu Studio etwas hin,
    # was nicht zu seinen Platten passt.
    if not plates and not covers:
        targets.update(("Metadata/plate_1.png", "Metadata/plate_1_small.png"))

    # --- Ersetzen, jeweils in der Groesse des alten Bildes ----------------
    default_size = {"metadata/plate_1_small.png": (128, 128)}
    for name in sorted(targets):
        ext = os.path.splitext(name)[1] or ".png"
        w = h = 512
        old_blob = data.get(name)
        if old_blob:
            try:
                with Image.open(io.BytesIO(old_blob)) as old:
                    w = max(16, min(4096, old.width))
                    h = max(16, min(4096, old.height))
            except Exception:
                pass
        elif name.lower() in default_size:
            w, h = default_size[name.lower()]

        # Titelbilder in den Original-Groessen von MakerWorld schreiben.
        if "/.thumbnails/" in name.lower():
            w, h = _cover_size(name, (w, h))

        data[name] = _fit_bytes(img, w, h, ext)

    # [Content_Types].xml
    ct_name = next((n for n in data if n.lower() == "[content_types].xml"), "[Content_Types].xml")
    ct = data.get(ct_name, b'<?xml version="1.0" encoding="UTF-8"?>\n'
                           b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"></Types>')
    ct_txt = ct.decode("utf-8", "ignore")
    if 'Extension="png"' not in ct_txt:
        ct_txt = ct_txt.replace(
            "</Types>",
            '<Default Extension="png" ContentType="image/png" /></Types>', 1)
    data[ct_name] = ct_txt.encode("utf-8")

    # _rels/.rels - eine Thumbnail-Beziehung muss da sein; zeigt sie schon
    # irgendwohin, bleibt sie stehen (das Ziel haben wir oben mit ersetzt).
    rels_name = rels_name or "_rels/.rels"
    rels = data.get(rels_name, b'<?xml version="1.0" encoding="UTF-8"?>\n'
                               b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                               b'</Relationships>')
    rels_txt = rels.decode("utf-8", "ignore")
    if _THUMB_REL.lower() not in rels_txt.lower():
        rels_txt = rels_txt.replace(
            "</Relationships>",
            f'<Relationship Id="rel-thumb" Type="{_THUMB_REL}" Target="/{_THUMB_PATH}" />'
            "</Relationships>", 1)
    data[rels_name] = rels_txt.encode("utf-8")

    tmp = path + ".tmp3mf"
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zo:
        for name, blob in data.items():
            zo.writestr(name, blob)
    replace_file(tmp, path)


def read_3mf_thumbnail(path: str) -> Image.Image | None:
    """In der Reihenfolge, in der Windows und die Slicer nachschauen."""
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            aux = [n for n in names
                   if "/.thumbnails/" in n.lower()
                   and n.lower().endswith((".png", ".jpg", ".jpeg"))]
            aux.sort(key=lambda n: 0 if "_3mf" in n.lower() else 1)
            plate = [n for n in names
                     if re.search(r"(?:^|/)plate[_-]?\d+\.png$", n, re.I)]
            thumb = [n for n in names if n.lower().endswith("thumbnail.png")]
            for n in aux + plate + thumb:
                try:
                    with Image.open(io.BytesIO(zf.read(n))) as im:
                        im.load()
                        return im.convert("RGBA")
                except Exception:
                    continue
    except Exception:
        pass
    return None


# --------------------------------------------------- GCODE-Thumbnails -------

def extract_gcode_thumbnail(path: str) -> Image.Image | None:
    import base64
    best = None
    best_px = -1
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            chunk = fh.read(4_000_000)
    except Exception:
        return None
    for m in re.finditer(r"thumbnail(?:\s+\w+)?\s+begin\s+(\d+)[xX](\d+)\s+\d+(.*?)thumbnail(?:\s+\w+)?\s+end",
                         chunk, re.S | re.I):
        w, h = int(m.group(1)), int(m.group(2))
        b64 = re.sub(r"[^A-Za-z0-9+/=]", "", m.group(3).replace(";", ""))
        try:
            img = Image.open(io.BytesIO(base64.b64decode(b64)))
            img.load()
        except Exception:
            continue
        if w * h > best_px:
            best, best_px = img.convert("RGBA"), w * h
    return best


def embed_gcode_thumbnail(path: str, img: Image.Image, sizes=(32, 220, 400)) -> None:
    """Schreibt PrusaSlicer-kompatible Thumbnails in den Kopf der GCODE-Datei."""
    import base64
    blocks = []
    for s in sizes:
        im = img.convert("RGBA").resize((s, s), Image.LANCZOS)
        b = io.BytesIO()
        im.save(b, "PNG", optimize=True)
        enc = base64.b64encode(b.getvalue()).decode("ascii")
        lines = [f"; thumbnail begin {s}x{s} {len(enc)}"]
        lines += [f"; {enc[i:i+78]}" for i in range(0, len(enc), 78)]
        lines.append("; thumbnail end")
        blocks.append("\n".join(lines))
    header = "\n".join(blocks) + "\n"

    with open(path, "r", encoding="utf-8", errors="ignore") as fh:
        body = fh.read()
    body = re.sub(r"; thumbnail(?:\s+\w+)?\s+begin.*?thumbnail(?:\s+\w+)?\s+end\s*\n",
                  "", body, flags=re.S | re.I)
    tmp = path + ".tmpgc"
    with open(tmp, "w", encoding="utf-8", errors="ignore", newline="\n") as fh:
        fh.write(header + body)
    replace_file(tmp, path)
