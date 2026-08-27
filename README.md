# Thumb3D

**Vorschaubilder für 3D-Druckdateien** – gerendert aus dem Modell oder aus einem eigenen Bild.

Wer viele STL- und 3MF-Dateien sammelt, sieht im Explorer nur graue Symbole und kryptische Dateinamen. Thumb3D erzeugt zu jeder Datei ein Vorschaubild und legt es dorthin, wo man es braucht.

## Was es kann

- **Automatisch rendern** aus STL, 3MF und OBJ. Reiner Software-Renderer – keine Grafikkarte, kein OpenGL. 300.000 Dreiecke in etwa zwei Sekunden.
- **Eigenes Bild verwenden** – Foto vom fertigen Druck, Screenshot aus dem Slicer, Zwischenablage oder Drag & Drop auf die Kachel.
- **Ein Bild für viele Dateien** – Häkchen in den Kacheln setzen, einmal speichern. Praktisch, wenn ein Modell aus vielen Teilen besteht.
- **Stapelverarbeitung** über ganze Ordner samt Unterordnern.
- **Rückgängig** – jeder Speichervorgang lässt sich zurücknehmen, auch Tage später.
- **Dateitypen ein- und ausblenden** – je ein Häkchen für 3MF, STL, OBJ und GCODE, die Auswahl bleibt gespeichert.
- **Update-Hinweis beim Start** mit Direkt-Download der neuen Version.

## Wo das Bild landet

| Ziel | Ergebnis |
|---|---|
| PNG daneben legen | Aus `drache.stl` wird `drache.png`. Geht bei jedem Dateityp. |
| In die Datei einbetten | Bild steckt in der Datei und reist mit. Nur 3MF und GCODE. Bei 3MF wird auch das Plattenbild ersetzt, das Bambu Studio, Orca und der Explorer anzeigen. |
| Als Ordner-Vorschau | Der Explorer zeigt das Bild als Symbol des ganzen Ordners. |

## Installation

1. Neueste Version unter [Releases](https://github.com/Meuwi/Thumb3D/releases/latest) herunterladen
2. **Vor dem Start:** Rechtsklick auf die Datei → *Eigenschaften* → unten *Zulassen* anhaken → OK. Sonst meldet sich Windows SmartScreen, weil das Programm noch nicht bekannt genug ist. Falls die Meldung doch kommt: *Weitere Informationen* → *Trotzdem ausführen*.
3. Doppelklick, dem Assistenten folgen.

Installiert wird nach `%LOCALAPPDATA%\Programs\Thumb3D`, **ohne Administratorrechte**. Ein Update installiert sich einfach über die vorhandene Version; Einstellungen und Rückgängig-Verlauf bleiben erhalten.

## Systemvoraussetzungen

Windows 10 oder 11, 64 Bit. Sonst nichts – kein Python, keine Bibliotheken.

## Datenschutz

Thumb3D arbeitet vollständig lokal. Die einzige Netzwerkverbindung ist die Update-Prüfung, die hier nach der neuesten Versionsnummer fragt.
