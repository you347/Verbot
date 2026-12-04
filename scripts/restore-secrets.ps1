# =============================================================================
# Verbot 密钥恢复（DPAPI CurrentUser；必须 -Confirm）
# -----------------------------------------------------------------------------
# 用法：
#   .\scripts\restore-secrets.ps1 -BackupFile database\backup\secrets\secrets-xxx.dpapi
#   .\scripts\restore-secrets.ps1 -BackupFile ... -Confirm
# 语义：默认只预演；-Confirm 才解密并写入 deploy/.env；旧文件改名为
#       deploy/.env.pre-restore-secrets-<时间戳>（不删除）。
# =============================================================================
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [string]$EnvFile,
    [switch]$Confirm
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

$RepoRoot = Split-Path -Parent $PSScriptRoot
if (-not $EnvFile) { $EnvFile = Join-Path $RepoRoot 'deploy/.env' }
$BackupFile = (Resolve-Path -LiteralPath $BackupFile).Path
$EnvFile = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($EnvFile)

Write-Host '[secrets] 恢复计划：'
Write-Host ("  密文 : {0}" -f $BackupFile)
Write-Host ("  目标 : {0}" -f $EnvFile)
if (-not $Confirm) {
    Write-Host '[secrets] 未传 -Confirm：仅预演，未修改任何文件。' -ForegroundColor Yellow
    exit 2
}

Add-Type -AssemblyName System.Security
$entropy = [System.Text.Encoding]::UTF8.GetBytes('verbot-secrets-v1')
$cipher = [System.IO.File]::ReadAllBytes($BackupFile)
$plain = [System.Security.Cryptography.ProtectedData]::Unprotect(
    $cipher, $entropy, [System.Security.Cryptography.DataProtectionScope]::CurrentUser)

if (Test-Path -LiteralPath $EnvFile -PathType Leaf) {
    $aside = "$EnvFile.pre-restore-secrets-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
    Move-Item -LiteralPath $EnvFile -Destination $aside
    Write-Host ("[secrets] 旧 env 已改名：{0}" -f $aside) -ForegroundColor Yellow
}
$parent = Split-Path -Parent $EnvFile
if ($parent -and -not (Test-Path -LiteralPath $parent -PathType Container)) {
    New-Item -ItemType Directory -Path $parent -Force | Out-Null
}
[System.IO.File]::WriteAllBytes($EnvFile, $plain)
Write-Host ("[secrets] 已恢复：{0}" -f $EnvFile) -ForegroundColor Green
Write-Host '[secrets] 请核对 deploy/.env 权限，并重启 compose app 使密钥生效。'