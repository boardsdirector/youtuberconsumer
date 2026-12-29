; Installer for one Windows user, without administrator rights. It carries the app itself (small)
; and downloads the parts (Python, GTK, ffmpeg) from the GitHub release, checked by SHA-256.
; Built by packaging/build.sh, which passes the names, versions and checksum.
Unicode true
Target amd64-unicode
SetCompressor /SOLID lzma
!include MUI2.nsh
!include LogicLib.nsh
!include WinVer.nsh
!include x64.nsh
!addplugindir /amd64-unicode "${NSCURL}"

Name "${NAME}"
OutFile "${OUT}"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\${SLUG}"
BrandingText "${NAME} ${VERSION}"
ShowInstDetails nevershow
VIProductVersion "${VERSION}.0"
VIAddVersionKey ProductName "${NAME}"
VIAddVersionKey FileDescription "${NAME} installer"
VIAddVersionKey FileVersion "${VERSION}"
VIAddVersionKey ProductVersion "${VERSION}"
VIAddVersionKey LegalCopyright ""

!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\${SLUG}"
!define MUI_ICON "${STAGE}/icon.ico"
!define MUI_UNICON "${STAGE}/icon.ico"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${STAGE}/side.bmp"
!define MUI_WELCOMEPAGE_TITLE "Install ${NAME}"
!define MUI_WELCOMEPAGE_TEXT "Saves YouTube videos and audio on this computer.$\r$\n$\r$\nThe installer downloads about ${PARTS_MB} MB and the app uses about 450 MB of disk space. It is installed only for you, so no administrator password is needed.$\r$\n$\r$\nClick Install to start."
!define MUI_FINISHPAGE_RUN
!define MUI_FINISHPAGE_RUN_FUNCTION Launch
!define MUI_ABORTWARNING
!define MUI_CUSTOMFUNCTION_ABORT CleanUp
!define MUI_WELCOMEPAGE_TITLE_3LINES
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE English

Function .onInit
  ${IfNot} ${AtLeastWin10}
    MessageBox MB_ICONSTOP "${NAME} needs Windows 10 or 11." /SD IDOK
    SetErrorLevel 2
    Quit
  ${EndIf}
FunctionEnd

Function CleanUp
  RMDir /r "$INSTDIR\runtime.new"
FunctionEnd

Function Launch
  SetOutPath "$INSTDIR\app"
  Exec '"$INSTDIR\runtime\bin\pythonw.exe" "$INSTDIR\app\run.pyw"'
FunctionEnd

; A running copy keeps its files locked, and replacing half of them would break it.
!macro CheckClosed
  retry:
  ${If} ${FileExists} "$INSTDIR\runtime\bin\pythonw.exe"
    ClearErrors
    FileOpen $0 "$INSTDIR\runtime\bin\pythonw.exe" a
    ${If} ${Errors}
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Close ${NAME} first, then click Retry." /SD IDCANCEL IDRETRY retry
      Abort "${NAME} is still open."
    ${EndIf}
    FileClose $0
  ${EndIf}
!macroend

Section
  !insertmacro CheckClosed
  SetOutPath "$INSTDIR"

  ; Parts already here from an earlier version don't need downloading again.
  StrCpy $1 ""
  ClearErrors
  FileOpen $0 "$INSTDIR\runtime\runtime-version.txt" r
  ${IfNot} ${Errors}
    FileRead $0 $1
    FileClose $0
  ${EndIf}
  ${If} $1 != "${RUNTIME}"
    InitPluginsDir
    DetailPrint "Downloading the app's parts (${PARTS_MB} MB)"
    NScurl::http GET "${PARTS_URL}" "$PLUGINSDIR\parts.7z" /INSIST /RESUME /CANCEL /TIMEOUT 2m /END
    Pop $0
    ${If} $0 != "OK"
      MessageBox MB_ICONSTOP "The download didn't work: $0$\r$\n$\r$\nCheck the internet connection, then run the installer again." /SD IDOK
      SetErrorLevel 3
      Abort "Download failed: $0"
    ${EndIf}
    NScurl::sha256 -file "$PLUGINSDIR\parts.7z"
    Pop $0
    ${If} $0 != "${PARTS_SHA256}"
      MessageBox MB_ICONSTOP "The download arrived damaged, so nothing was installed. Run the installer again." /SD IDOK
      SetErrorLevel 4
      Abort "Damaged download"
    ${EndIf}
    DetailPrint "Unpacking"
    RMDir /r "$INSTDIR\runtime.new"
    File "/oname=$PLUGINSDIR\7zr.exe" "${SEVENZIP}"
    nsExec::Exec '"$PLUGINSDIR\7zr.exe" x -y "-o$INSTDIR\runtime.new" "$PLUGINSDIR\parts.7z"'
    Pop $0
    ${If} $0 != 0
      RMDir /r "$INSTDIR\runtime.new"
      MessageBox MB_ICONSTOP "Unpacking didn't work. Is the disk full?" /SD IDOK
      SetErrorLevel 5
      Abort "Unpacking failed: $0"
    ${EndIf}
    RMDir /r "$INSTDIR\runtime"
    Rename "$INSTDIR\runtime.new" "$INSTDIR\runtime"
  ${EndIf}

  DetailPrint "Installing the app"
  RMDir /r "$INSTDIR\app"
  File /r "${STAGE}/app"
  File "${STAGE}/icon.ico"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  SetOutPath "$INSTDIR\app"                 ; the shortcut starts here
  CreateShortcut "$SMPROGRAMS\${NAME}.lnk" "$INSTDIR\runtime\bin\pythonw.exe" '"$INSTDIR\app\run.pyw"' "$INSTDIR\icon.ico"
  CreateShortcut "$DESKTOP\${NAME}.lnk" "$INSTDIR\runtime\bin\pythonw.exe" '"$INSTDIR\app\run.pyw"' "$INSTDIR\icon.ico"

  WriteRegStr HKCU "${UNKEY}" DisplayName "${NAME}"
  WriteRegStr HKCU "${UNKEY}" DisplayVersion "${VERSION}"
  WriteRegStr HKCU "${UNKEY}" Publisher "${OWNER}"
  WriteRegStr HKCU "${UNKEY}" URLInfoAbout "${REPO_URL}"
  WriteRegStr HKCU "${UNKEY}" DisplayIcon "$INSTDIR\icon.ico"
  WriteRegStr HKCU "${UNKEY}" InstallLocation "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" UninstallString '"$INSTDIR\uninstall.exe"'
  WriteRegStr HKCU "${UNKEY}" QuietUninstallString '"$INSTDIR\uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNKEY}" EstimatedSize 450000
  WriteRegDWORD HKCU "${UNKEY}" NoModify 1
  WriteRegDWORD HKCU "${UNKEY}" NoRepair 1
SectionEnd

; Removes the app, its engine and settings. Downloaded videos are never touched.
Section Uninstall
  !insertmacro CheckClosed
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\runtime.new"
  RMDir /r "$INSTDIR\app"
  Delete "$INSTDIR\icon.ico"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  RMDir /r "$LOCALAPPDATA\${SLUG}\engine"
  RMDir /r "$LOCALAPPDATA\${SLUG}\engine.new"
  RMDir /r "$LOCALAPPDATA\${SLUG}\engine.old"
  Delete "$LOCALAPPDATA\${SLUG}\settings.json"
  RMDir "$LOCALAPPDATA\${SLUG}"
  Delete "$SMPROGRAMS\${NAME}.lnk"
  Delete "$DESKTOP\${NAME}.lnk"
  DeleteRegKey HKCU "${UNKEY}"
SectionEnd
