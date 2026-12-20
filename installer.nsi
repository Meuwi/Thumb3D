;--------------------------------------------------------------------------
; Thumb3D - Installer
;
; Installiert pro Benutzer nach %LOCALAPPDATA%\Programs\Thumb3D.
; Dadurch braucht die Installation keine Administratorrechte und es gibt
; keine UAC-Abfrage. Eine erneute Installation aktualisiert die vorhandene.
;--------------------------------------------------------------------------

Unicode true
Target amd64-unicode

!define APPNAME     "Thumb3D"
!define APPVERSION  "2.2"
!define PUBLISHER   "meuwi"
!define EXENAME     "Thumb3D.exe"
!define REGKEY      "Software\Microsoft\Windows\CurrentVersion\Uninstall\Thumb3D"
!define SETTINGSKEY "Software\Thumb3D"

Name "${APPNAME} ${APPVERSION}"
OutFile "dist\Thumb3D_Setup_${APPVERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\${APPNAME}"
InstallDirRegKey HKCU "${SETTINGSKEY}" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
ShowInstDetails hide
ShowUnInstDetails hide

VIProductVersion "2.2.0.0"
VIAddVersionKey /LANG=1031 "ProductName"     "${APPNAME}"
VIAddVersionKey /LANG=1031 "FileDescription" "${APPNAME} Setup"
VIAddVersionKey /LANG=1031 "FileVersion"     "${APPVERSION}"
VIAddVersionKey /LANG=1031 "ProductVersion"  "${APPVERSION}"
VIAddVersionKey /LANG=1031 "CompanyName"     "${PUBLISHER}"

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"

!define MUI_ICON "app.ico"
!define MUI_UNICON "app.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEFINISHPAGE_BITMAP "wizard.bmp"
!define MUI_UNWELCOMEFINISHPAGE_BITMAP "wizard.bmp"
!define MUI_HEADERIMAGE
!define MUI_HEADERIMAGE_BITMAP "header.bmp"
!define MUI_HEADERIMAGE_RIGHT
!define MUI_WELCOMEPAGE_TITLE "Thumb3D ${APPVERSION} installieren"
!define MUI_WELCOMEPAGE_TEXT "Thumb3D legt Vorschaubilder für deine 3D-Druckdateien an – gerendert aus dem Modell oder aus einem eigenen Bild.$\r$\n$\r$\nDas Programm wird für dein Benutzerkonto installiert, Administratorrechte sind nicht nötig.$\r$\n$\r$\nIst bereits eine ältere Version vorhanden, wird sie einfach ersetzt. Einstellungen und Rückgängig-Verlauf bleiben erhalten.$\r$\n$\r$\nKlicke auf Weiter, um fortzufahren."
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXENAME}"
!define MUI_FINISHPAGE_RUN_TEXT "${APPNAME} jetzt starten"
!define MUI_FINISHPAGE_SHOWREADME "$INSTDIR\LIESMICH.txt"
!define MUI_FINISHPAGE_SHOWREADME_TEXT "LIESMICH anzeigen"
!define MUI_FINISHPAGE_SHOWREADME_NOTCHECKED

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "German"

Var UPGRADE

;--------------------------------------------------------------------------
; Laeuft Thumb3D gerade? Dann bitten wir hoeflich, es zu schliessen.
;--------------------------------------------------------------------------
!macro EnsureClosed UN
Function ${UN}EnsureClosed
  check_loop:
    nsExec::ExecToStack 'cmd /c tasklist /FI "IMAGENAME eq ${EXENAME}" /NH | find /I "${EXENAME}"'
    Pop $0
    Pop $1
    ${If} $0 != 0
      Return
    ${EndIf}
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION \
      "${APPNAME} läuft gerade noch.$\r$\n$\r$\nBitte das Programm schließen und dann auf „Wiederholen“ klicken." \
      IDRETRY check_loop
    Abort "Installation abgebrochen: ${APPNAME} läuft noch."
FunctionEnd
!macroend
!insertmacro EnsureClosed ""
!insertmacro EnsureClosed "un."

Function .onInit
  StrCpy $UPGRADE "0"
  ReadRegStr $0 HKCU "${SETTINGSKEY}" "InstallDir"
  ${If} $0 != ""
  ${AndIf} ${FileExists} "$0\${EXENAME}"
    StrCpy $INSTDIR $0
    StrCpy $UPGRADE "1"
  ${EndIf}
FunctionEnd

;--------------------------------------------------------------------------
Section "Programm" SecMain
  SectionIn RO
  Call EnsureClosed

  SetOutPath "$INSTDIR"
  SetOverwrite on
  File "dist\${EXENAME}"
  File "LIESMICH.txt"
  File "app.ico"

  ; Verknuepfungen
  CreateDirectory "$SMPROGRAMS\${APPNAME}"
  CreateShortcut "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk" "$INSTDIR\${EXENAME}" "" "$INSTDIR\${EXENAME}" 0
  CreateShortcut "$SMPROGRAMS\${APPNAME}\${APPNAME} deinstallieren.lnk" "$INSTDIR\uninstall.exe"
  CreateShortcut "$DESKTOP\${APPNAME}.lnk" "$INSTDIR\${EXENAME}" "" "$INSTDIR\${EXENAME}" 0

  ; Merker fuer das naechste Update
  WriteRegStr HKCU "${SETTINGSKEY}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${SETTINGSKEY}" "Version" "${APPVERSION}"

  ; Eintrag in "Apps & Features"
  WriteRegStr   HKCU "${REGKEY}" "DisplayName"     "${APPNAME}"
  WriteRegStr   HKCU "${REGKEY}" "DisplayVersion"  "${APPVERSION}"
  WriteRegStr   HKCU "${REGKEY}" "Publisher"       "${PUBLISHER}"
  WriteRegStr   HKCU "${REGKEY}" "DisplayIcon"     "$INSTDIR\${EXENAME}"
  WriteRegStr   HKCU "${REGKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr   HKCU "${REGKEY}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegStr   HKCU "${REGKEY}" "QuietUninstallString" '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKCU "${REGKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${REGKEY}" "NoRepair" 1

  WriteUninstaller "$INSTDIR\uninstall.exe"

  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${REGKEY}" "EstimatedSize" "$0"
SectionEnd

;--------------------------------------------------------------------------
Section "Uninstall"
  Call un.EnsureClosed

  Delete "$INSTDIR\${EXENAME}"
  Delete "$INSTDIR\LIESMICH.txt"
  Delete "$INSTDIR\app.ico"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"

  Delete "$SMPROGRAMS\${APPNAME}\${APPNAME}.lnk"
  Delete "$SMPROGRAMS\${APPNAME}\${APPNAME} deinstallieren.lnk"
  RMDir  "$SMPROGRAMS\${APPNAME}"
  Delete "$DESKTOP\${APPNAME}.lnk"

  ; Explorer-Rechtsklick wieder entfernen, falls eingerichtet
  DeleteRegKey HKCU "Software\Classes\SystemFileAssociations\.stl\shell\Thumb3D.Vorschaubild"
  DeleteRegKey HKCU "Software\Classes\SystemFileAssociations\.3mf\shell\Thumb3D.Vorschaubild"
  DeleteRegKey HKCU "Software\Classes\SystemFileAssociations\.obj\shell\Thumb3D.Vorschaubild"
  DeleteRegKey HKCU "Software\Classes\SystemFileAssociations\.gcode\shell\Thumb3D.Vorschaubild"
  DeleteRegKey HKCU "Software\Classes\SystemFileAssociations\.gco\shell\Thumb3D.Vorschaubild"
  DeleteRegKey HKCU "Software\Classes\Directory\shell\Thumb3D.Vorschaubild"

  DeleteRegKey HKCU "${REGKEY}"
  DeleteRegKey HKCU "${SETTINGSKEY}"

  ; Einstellungen und Rueckgaengig-Verlauf nur auf Wunsch loeschen
  IfSilent done
  MessageBox MB_YESNO|MB_ICONQUESTION \
    "Sollen auch die Einstellungen und der Rückgängig-Verlauf gelöscht werden?$\r$\n$\r$\n\
Das betrifft nur den Ordner %APPDATA%\Thumb3D.$\r$\n\
Deine 3D-Dateien und Vorschaubilder bleiben in jedem Fall unangetastet." \
    IDNO done
  RMDir /r "$APPDATA\${APPNAME}"
  done:
SectionEnd
