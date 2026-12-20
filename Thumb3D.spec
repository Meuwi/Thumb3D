# PyInstaller-Bauanleitung fuer Thumb3D (eine einzelne .exe, ohne Konsole)
from PyInstaller.utils.hooks import collect_all

dnd_datas, dnd_bins, dnd_hidden = collect_all('tkinterdnd2')

a = Analysis(
    ['thumb3d_app.py'],
    pathex=[],
    binaries=dnd_bins,
    datas=dnd_datas + [('app.ico', '.')],
    hiddenimports=dnd_hidden,
    excludes=['matplotlib', 'scipy', 'pandas', 'IPython', 'pytest', 'PyQt5',
              'PyQt6', 'PySide2', 'PySide6', 'numpy.tests', 'unittest'],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name='Thumb3D',
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon='app.ico',
)
