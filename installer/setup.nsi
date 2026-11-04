# -*- coding: utf-8 -*-
Unicode true
RequestExecutionLevel user
ManifestDPIAware true
SetCompressor zlib
SetDatablockOptimize off
Name "声桥"
OutFile "${OUTPUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\TkTranslator"
InstallDirRegKey HKCU "Software\TkTranslator" "InstallDir"
BrandingText "声桥 VoiceBridge · 实时语音翻译"
SetFont "Microsoft YaHei UI" 9
ShowInstDetails nevershow
ShowUninstDetails nevershow
VIProductVersion "0.9.2.0"
VIAddVersionKey /LANG=2052 "ProductName" "声桥"
VIAddVersionKey /LANG=2052 "FileDescription" "声桥安装程序"
VIAddVersionKey /LANG=2052 "FileVersion" "0.9.2"
VIAddVersionKey /LANG=2052 "LegalCopyright" "第三方组件版权见安装目录中的 licenses"
!include "MUI2.nsh"
!include "x64.nsh"
!include "WinVer.nsh"
!define MUI_ICON "${APP_ICON}"
!define MUI_UNICON "${APP_ICON}"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "安装声桥"
!define MUI_WELCOMEPAGE_TEXT "安装后会自动创建桌面和开始菜单快捷方式。$\r$\n$\r$\n运行环境与声音模型随软件提供，无需另外安装 Python。$\r$\n$\r$\n第一次使用时，请创建自己的声音，并配置 AI 服务。"
!define MUI_FINISHPAGE_TITLE "声桥已安装"
!define MUI_FINISHPAGE_TEXT "桌面快捷方式已创建。以后双击“声桥”即可打开。"
!define MUI_FINISHPAGE_RUN "$INSTDIR\TkTranslator.exe"
!define MUI_FINISHPAGE_RUN_TEXT "现在打开声桥"
!insertmacro MUI_PAGE_WELCOME
!define MUI_DIRECTORYPAGE_TEXT_TOP "请选择声桥的安装位置（默认已填好，也可以改到别的盘或文件夹）。"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

!macro CheckClosed
    System::Call 'kernel32::OpenMutexW(i 0x100000, i 0, w "Local\TkTranslator.Application")p.r0'
    ${If} $0 <> 0
        System::Call 'kernel32::CloseHandle(p r0)'
        IfSilent +2
        MessageBox MB_OK|MB_ICONINFORMATION "请先关闭声桥，再进行安装或卸载。"
        SetErrorLevel 2
        Abort
    ${EndIf}
!macroend

Function .onInit
    ${IfNot} ${IsNativeAMD64}
        MessageBox MB_OK|MB_ICONSTOP "此安装包需要 Intel/AMD 64 位 Windows 10 或 11。" /SD IDOK
        SetErrorLevel 3
        Abort
    ${EndIf}
    ${IfNot} ${AtLeastWin10}
        MessageBox MB_OK|MB_ICONSTOP "此安装包需要 Windows 10 或 11。" /SD IDOK
        SetErrorLevel 3
        Abort
    ${EndIf}
    !insertmacro CheckClosed
FunctionEnd

Section "声桥" Main
    SetShellVarContext current
    SetOverwrite on
    ClearErrors
    !include "${INSTALL_FILES}"
    IfErrors 0 +4
        MessageBox MB_OK|MB_ICONSTOP "安装文件写入失败，请检查剩余空间或重新安装。" /SD IDOK
        SetErrorLevel 4
        Abort
    SetOutPath "$INSTDIR"
    WriteUninstaller "$INSTDIR\Uninstall.exe"
    Delete "$INSTDIR\员工测试使用说明.md"
    Delete "$INSTDIR\先看这里.txt"
    Delete "$DESKTOP\同声传译.lnk"
    Delete "$SMPROGRAMS\同声传译\同声传译.lnk"
    Delete "$SMPROGRAMS\同声传译\卸载同声传译.lnk"
    RMDir "$SMPROGRAMS\同声传译"
    CreateShortcut "$DESKTOP\声桥.lnk" "$INSTDIR\TkTranslator.exe" "" "$INSTDIR\assets\voicebridge.ico"
    CreateDirectory "$SMPROGRAMS\声桥"
    CreateShortcut "$SMPROGRAMS\声桥\声桥.lnk" "$INSTDIR\TkTranslator.exe" "" "$INSTDIR\assets\voicebridge.ico"
    CreateShortcut "$SMPROGRAMS\声桥\卸载声桥.lnk" "$INSTDIR\Uninstall.exe"
    WriteRegStr HKCU "Software\TkTranslator" "InstallDir" "$INSTDIR"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TkTranslator" "DisplayName" "声桥"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TkTranslator" "DisplayVersion" "0.9.2"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TkTranslator" "InstallLocation" "$INSTDIR"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TkTranslator" "DisplayIcon" "$INSTDIR\TkTranslator.exe"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TkTranslator" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TkTranslator" "QuietUninstallString" '$\"$INSTDIR\Uninstall.exe$\" /S'
    WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TkTranslator" "NoModify" 1
    WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TkTranslator" "NoRepair" 1
    WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TkTranslator" "EstimatedSize" ${PAYLOAD_KB}
SectionEnd

Function un.onInit
    !insertmacro CheckClosed
FunctionEnd

Section "Uninstall"
    SetShellVarContext current
    !include "${UNINSTALL_FILES}"
    Delete "$INSTDIR\Uninstall.exe"
    RMDir "$INSTDIR"
    Delete "$DESKTOP\声桥.lnk"
    Delete "$SMPROGRAMS\声桥\声桥.lnk"
    Delete "$SMPROGRAMS\声桥\卸载声桥.lnk"
    RMDir "$SMPROGRAMS\声桥"
    DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\TkTranslator"
    DeleteRegValue HKCU "Software\TkTranslator" "InstallDir"
    DeleteRegKey /ifempty HKCU "Software\TkTranslator"
    ; Employee voices and logs live outside INSTDIR and are intentionally retained.
SectionEnd
