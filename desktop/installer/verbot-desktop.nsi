; Verbot 全量便携安装包（NSIS）
;
; 打包内容：桌面壳（内嵌前端）+ Java 后端 + JRE + Python 运行时 + MySQL + Redis + 启动器。
; 安装后目标机不需要 Docker / JDK / Python / MySQL / Redis，双击快捷方式即可拉起全套服务。
; 用户数据（数据库、Redis AOF、日志、密钥）落在 %LOCALAPPDATA%\Verbot\data，卸载不删除。
;
; 编译：
;   makensis /DSTAGE=<portable-stage> /DREPO_ROOT=<repo> /DAPP_VERSION=0.1.0 verbot-desktop.nsi

Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"

!ifndef STAGE
  !error "STAGE is required: makensis /DSTAGE=<portable-stage> ..."
!endif
!ifndef REPO_ROOT
  !error "REPO_ROOT is required: makensis /DREPO_ROOT=<repo> ..."
!endif
!ifndef APP_VERSION
  !define APP_VERSION "0.1.0"
!endif

Name "Verbot"
OutFile "${REPO_ROOT}\release\Verbot-Setup-${APP_VERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\Verbot"
InstallDirRegKey HKCU "Software\Verbot" "InstallDir"
RequestExecutionLevel user
Icon "${REPO_ROOT}\desktop\src-tauri\icons\icon.ico"
UninstallIcon "${REPO_ROOT}\desktop\src-tauri\icons\icon.ico"

SetCompressor /SOLID lzma
SetCompressorDictSize 64
SetOverwrite on
AllowSkipFiles off

!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\launcher\start.vbs"
!define MUI_FINISHPAGE_RUN_TEXT "立即启动 Verbot"
!define MUI_FINISHPAGE_RUN_NOTCHECKED
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

;: 约 1.3GB，按 KB 预留空间
Section "Install"
  AddSize 1340000
  ; 覆盖安装：先按旧目录里的 stop.ps1 正常停服，再兜底按进程名强杀，避免文件占用。
  ReadRegStr $0 HKCU "Software\Verbot" "InstallDir"
  ${If} $0 != ""
  ${AndIf} ${FileExists} "$0\launcher\stop.ps1"
    nsExec::ExecToLog 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$0\launcher\stop.ps1"'
  ${EndIf}
  nsExec::ExecToLog 'taskkill /F /IM verbot-desktop.exe'
  Sleep 1200

  SetOutPath "$INSTDIR"
  ; 覆盖安装：先清掉旧的 Python 应用目录，避免旧 .py 源码/旧字节码残留
  ; （新包只带 .pyc；若保留旧 .py，Python 会优先加载源码，等于又跑回旧版本）。
  RMDir /r "$INSTDIR\ai-python\app"
  File /r "${STAGE}\*.*"

  CreateDirectory "$SMPROGRAMS\Verbot"
  Delete "$SMPROGRAMS\Verbot\Verbot.lnk"
  Delete "$SMPROGRAMS\Verbot\Verbot Desktop.lnk"
  Delete "$DESKTOP\Verbot.lnk"
  Delete "$DESKTOP\Verbot Desktop.lnk"
  CreateShortCut "$SMPROGRAMS\Verbot\Verbot.lnk" "$SYSDIR\wscript.exe" '"$INSTDIR\launcher\start.vbs"' "$INSTDIR\app\verbot-desktop.exe" 0 SW_SHOWNORMAL "" "Verbot"
  CreateShortCut "$DESKTOP\Verbot.lnk" "$SYSDIR\wscript.exe" '"$INSTDIR\launcher\start.vbs"' "$INSTDIR\app\verbot-desktop.exe" 0 SW_SHOWNORMAL "" "Verbot"
  CreateShortCut "$SMPROGRAMS\Verbot\卸载 Verbot.lnk" "$INSTDIR\uninstall.exe"

  WriteUninstaller "$INSTDIR\uninstall.exe"

  WriteRegStr HKCU "Software\Verbot" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Verbot" "DisplayName" "Verbot"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Verbot" "DisplayIcon" "$INSTDIR\app\verbot-desktop.exe,0"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Verbot" "UninstallString" "$INSTDIR\uninstall.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Verbot" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Verbot" "Publisher" "Verbot"
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Verbot" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Verbot" "NoRepair" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Verbot" "EstimatedSize" 1340000
SectionEnd

Section "Uninstall"
  ; 先停全套服务，否则 mysqld / redis 占用文件会导致删除失败。
  ${If} ${FileExists} "$INSTDIR\launcher\stop.ps1"
    nsExec::ExecToLog 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\launcher\stop.ps1"'
  ${EndIf}
  nsExec::ExecToLog 'taskkill /F /IM verbot-desktop.exe'
  Sleep 1200

  Delete "$SMPROGRAMS\Verbot\Verbot.lnk"
  Delete "$SMPROGRAMS\Verbot\卸载 Verbot.lnk"
  RMDir "$SMPROGRAMS\Verbot"
  Delete "$DESKTOP\Verbot.lnk"
  Delete "$DESKTOP\Verbot Desktop.lnk"

  RMDir /r "$INSTDIR"

  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Verbot"
  DeleteRegKey HKCU "Software\Verbot"
  ; 用户数据目录 %LOCALAPPDATA%\Verbot\data 保留（含数据库与密钥），由用户自行清理。
SectionEnd
