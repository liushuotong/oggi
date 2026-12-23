; Build with installer.py, which emits exact install and uninstall file lists.
Unicode true
RequestExecutionLevel user
ManifestDPIAware true
SetCompressor zlib
Name "oggi"
OutFile "${OUTPUT}"
Icon "${MARK}"
UninstallIcon "${MARK}"
InstallDir "$LOCALAPPDATA\Programs\oggi"
!include MUI2.nsh
!include x64.nsh
!define APPKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\oggi"
!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\oggi-desktop.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "SimpChinese"

LangString busy ${LANG_ENGLISH} "An installation or files already exist. Uninstall oggi or move those files before installing."
LangString busy ${LANG_SIMPCHINESE} "检测到已有安装或同名文件，请先卸载旧版或移走已有文件。"
LangString wrongArch ${LANG_ENGLISH} "oggi requires 64-bit Windows."
LangString wrongArch ${LANG_SIMPCHINESE} "oggi 需要 64 位 Windows。"

Function .onInit
    ${IfNot} ${RunningX64}
        MessageBox MB_OK|MB_ICONSTOP "$(wrongArch)" /SD IDOK
        Abort
    ${EndIf}
    ; Ignore /D overrides. Only a fresh application directory is eligible.
    SetShellVarContext current
    StrCpy $INSTDIR "$LOCALAPPDATA\Programs\oggi"
    ReadRegStr $0 HKCU "${APPKEY}" "UninstallString"
    StrCmp $0 "" 0 occupied
    IfFileExists "$INSTDIR\*.*" occupied
    IfFileExists "$SMPROGRAMS\oggi.lnk" occupied
    IfFileExists "$DESKTOP\oggi.lnk" occupied
    Return
occupied:
    MessageBox MB_OK|MB_ICONSTOP "$(busy)" /SD IDOK
    Abort
FunctionEnd

Section "oggi"
    SetShellVarContext current
    SetOverwrite off
    !include "${FILES}"
    SetOutPath "$INSTDIR"
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    CreateShortcut "$SMPROGRAMS\oggi.lnk" "$INSTDIR\oggi-desktop.exe"
    CreateShortcut "$DESKTOP\oggi.lnk" "$INSTDIR\oggi-desktop.exe"
    WriteRegStr HKCU "${APPKEY}" "DisplayName" "oggi"
    WriteRegStr HKCU "${APPKEY}" "DisplayVersion" "${VERSION}"
    WriteRegStr HKCU "${APPKEY}" "DisplayIcon" "$INSTDIR\oggi-desktop.exe"
    WriteRegStr HKCU "${APPKEY}" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "${APPKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
    WriteRegDWORD HKCU "${APPKEY}" "NoModify" 1
    WriteRegDWORD HKCU "${APPKEY}" "NoRepair" 1
SectionEnd

Section "Uninstall"
    SetShellVarContext current
    StrCmp $INSTDIR "$LOCALAPPDATA\Programs\oggi" 0 refuse
    ReadRegStr $0 HKCU "${APPKEY}" "InstallLocation"
    StrCmp $0 $INSTDIR 0 refuse
    ; No recursive removal. Extra files and all user configuration survive.
    !include "${REMOVE}"
    Delete "$SMPROGRAMS\oggi.lnk"
    Delete "$DESKTOP\oggi.lnk"
    Delete "$INSTDIR\Uninstall.exe"
    DeleteRegKey HKCU "${APPKEY}"
    RMDir "$INSTDIR"
    Goto done
refuse:
    Abort
done:
SectionEnd
