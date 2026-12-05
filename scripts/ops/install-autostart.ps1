# 注册/卸载登录自启（Windows 计划任务）。默认 dry-run；-Confirm 才写系统。
param(
    [string]$TaskName = "Verbot-Autostart",
    [string]$EnvFile = "deploy/.env",
    [switch]$StartKwey,
    [switch]$StartDayMind,
    [string]$KweyVault = "",
    [switch]$DayMindBuild,
    [switch]$Confirm,
    [switch]$Remove
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "../..")).Path
$startScript = Join-Path $RepoRoot "scripts/ops/start-all.ps1"

if ($Remove) {
    if (-not $Confirm) { Write-Host "[dry-run] 将删除计划任务 $TaskName"; exit 2 }
    schtasks /Delete /TN $TaskName /F
    exit $LASTEXITCODE
}

$args = "-NoProfile -ExecutionPolicy Bypass -File `"$startScript`" -EnvFile `"$EnvFile`""
if ($StartKwey) { $args += " -StartKwey" }
if ($StartDayMind) { $args += " -StartDayMind" }
if ($KweyVault) { $args += " -KweyVault `"$KweyVault`"" }
if ($DayMindBuild) { $args += " -DayMindBuild" }
$action = "powershell.exe $args"

if (-not $Confirm) {
    Write-Host "[dry-run] 将注册登录自启：$TaskName"
    Write-Host "[dry-run] 命令：$action"
    exit 2
}
schtasks /Create /TN $TaskName /SC ONLOGON /TR $action /RL LIMITED /F
exit $LASTEXITCODE