Unicode true
!include "MUI2.nsh"

!ifndef REPO_ROOT
  !error "REPO_ROOT is required: makensis /DREPO_ROOT=<repo> desktop/installer/verbot-desktop.nsi"
!endif
!ifndef APP_VERSION
  !define APP_VERSION "0.1.0"
!endif

Name "Verbot"
OutFile "${REPO_ROOT}\release\VerbotDesktop-Setup-${APP_VERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\Verbot Desktop"
RequestExecutionLevel user
Icon "${REPO_ROOT}\desktop\src-tauri\icons\icon.ico"
UninstallIcon "${REPO_ROOT}\desktop\src-tauri\icons\icon.ico"
!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

Section "Install"
  ; 覆盖安装时先结束旧进程，避免文件占用导致静默安装等待/挂起。
  nsExec::ExecToLog 'taskkill /F /IM verbot-desktop.exe'
  Sleep 800
  SetOutPath "$INSTDIR"
  SetOverwrite on
  AllowSkipFiles off
  File "/oname=verbot-desktop.exe" "${REPO_ROOT}\desktop\src-tauri\target\release\verbot-desktop.exe"
  File "/oname=README.txt" "${REPO_ROOT}\desktop\installer\README.txt"
  WriteUninstaller "$INSTDIR\uninstall.exe"

  ; 桌面/开始菜单统一为 Verbot.lnk；图标显式指向新 exe，避免旧快捷方式缓存。
  Delete "$DESKTOP\Verbot.lnk"
  Delete "$DESKTOP\Verbot Desktop.lnk"
  CreateShortCut "$DESKTOP\Verbot.lnk" "$INSTDIR\verbot-desktop.exe" "" "$INSTDIR\verbot-desktop.exe" 0 SW_SHOWNORMAL "" "Verbot"

  CreateDirectory "$SMPROGRAMS\Verbot"
  Delete "$SMPROGRAMS\Verbot\Verbot Desktop.lnk"
  Delete "$SMPROGRAMS\Verbot\Verbot.lnk"
  CreateShortCut "$SMPROGRAMS\Verbot\Verbot.lnk" "$INSTDIR\verbot-desktop.exe" "" "$INSTDIR\verbot-desktop.exe" 0 SW_SHOWNORMAL "" "Verbot"

  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VerbotDesktop" "DisplayName" "Verbot"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VerbotDesktop" "DisplayIcon" "$INSTDIR\verbot-desktop.exe,0"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VerbotDesktop" "UninstallString" "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VerbotDesktop" "DisplayVersion" "${APP_VERSION}"
SectionEnd

Section "Uninstall"
  Delete "$INSTDIR\verbot-desktop.exe"
  Delete "$INSTDIR\README.txt"
  Delete "$INSTDIR\uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$SMPROGRAMS\Verbot\Verbot.lnk"
  Delete "$SMPROGRAMS\Verbot\Verbot Desktop.lnk"
  RMDir "$SMPROGRAMS\Verbot"
  Delete "$DESKTOP\Verbot.lnk"
  Delete "$DESKTOP\Verbot Desktop.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\VerbotDesktop"
SectionEnd