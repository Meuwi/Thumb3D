"""Erzeugt app.ico, wizard.bmp und header.bmp aus einem gerenderten Modell."""
import numpy as np
from PIL import Image, ImageDraw
import mesh3d


def cube_tris():
    v = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
    f = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
         (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    return v[np.array(f)].astype(np.float32)


def render(size, bg="Transparent"):
    return mesh3d.render_mesh(cube_tris(), size=size, background=bg, shadow=False,
                              color=mesh3d.PRESET_COLORS["Blau"], margin=0.12)


def rounded(img, radius):
    m = Image.new("L", img.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, img.width - 1, img.height - 1),
                                        radius=radius, fill=255)
    out = img.copy()
    out.putalpha(m)
    return out


big = render(256, "Dunkel (Verlauf)")
rounded(big, 48).save("app.ico", sizes=[(256, 256), (128, 128), (64, 64), (48, 48),
                                        (32, 32), (16, 16)])

w = Image.new("RGB", (164, 314), (21, 24, 30))
w.paste(render(150, "Dunkel (Verlauf)").convert("RGB"), (7, 60))
w.save("wizard.bmp")

h = Image.new("RGB", (150, 57), (255, 255, 255))
h.paste(render(48, "Weiss").convert("RGB"), (96, 4))
h.save("header.bmp")
print("assets ok")
