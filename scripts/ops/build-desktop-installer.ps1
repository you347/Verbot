# 重建 Verbot Desktop 的 NSIS 安装包（含快捷方式与图标）。
param(
    [string]$Version = "0.1.0"
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "../..")).Path
$Msi = Join-Path $RepoRoot "desktop/src-tauri/target/release/verbot-desktop.exe"
if (-not (Test-Path $Msi)) { throw "未找到桌面二进制：$Msi（先运行 cargo build --release）" }

$Candidates = @(
    (Join-Path $RepoRoot ".run/nsis-portable/nsis-3.13/makensis.exe"),
    "${env:ProgramFiles(x86)}\NSIS\makensis.exe",
    "$env:ProgramFiles\NSIS\makensis.exe"
)
$MakeNsis = $Candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $MakeNsis) { throw "未找到 makensis（可解压 NSIS 到 .run/nsis-portable）" }

New-Item -ItemType Directory -Force -Path (Join-Path $RepoRoot "release") | Out-Null
& $MakeNsis "/DREPO_ROOT=$RepoRoot" "/DAPP_VERSION=$Version" (Join-Path $RepoRoot "desktop/installer/verbot-desktop.nsi")
if ($LASTEXITCODE -ne 0) { throw "makensis 失败" }
Write-Host "已生成：$RepoRoot\release\VerbotDesktop-Setup-$Version.exe"