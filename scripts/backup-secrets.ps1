# =============================================================================
# Verbot 密钥独立加密备份（W8 单机部署补口）
# -----------------------------------------------------------------------------
# 只备份 deploy/.env（JWT/内部键/Redis/API Key/LLM Key），不进入普通数据备份。
# 加密：Windows DPAPI CurrentUser（无需口令，换机/换用户不可解密）：
#   明文 → ProtectedData.Protect(entropy="verbot-secrets-v1", CurrentUser)
#   输出 secrets-<yyyyMMdd-HHmmss>.dpapi + manifest.json（仅 sha256/时间/用户，不含值）
# 安全：不打印任何密钥；输出目录默认 database/backup/secrets（gitignore 下）。
# 恢复：scripts/restore-secrets.ps1 -BackupFile <file> -Confirm
# =============================================================================
[CmdletBinding()]
param(
    [string]$EnvFile,
    [string]$OutDir
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

$RepoRoot = Split-Path -Parent $PSScriptRoot
if (-not $EnvFile) { $EnvFile = Join-Path $RepoRoot 'deploy/.env' }
if (-not $OutDir) { $OutDir = Join-Path $RepoRoot 'database/backup/secrets' }
$EnvFile = (Resolve-Path -LiteralPath $EnvFile).Path
if (-not (Test-Path -LiteralPath $OutDir -PathType Container)) {
    New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
}

Add-Type -AssemblyName System.Security
$plain = [System.IO.File]::ReadAllBytes($EnvFile)
$entropy = [System.Text.Encoding]::UTF8.GetBytes('verbot-secrets-v1')
$cipher = [System.Security.Cryptography.ProtectedData]::Protect(
    $plain, $entropy, [System.Security.Cryptography.DataProtectionScope]::CurrentUser)

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$outFile = Join-Path $OutDir ("secrets-$stamp.dpapi")
[System.IO.File]::WriteAllBytes($outFile, $cipher)

$sha = [System.Security.Cryptography.SHA256]::Create()
$fingerprint = [BitConverter]::ToString($sha.ComputeHash($plain)).Replace('-', '').ToLowerInvariant()
$manifest = [ordered]@{
    created_at = (Get-Date).ToString('o')
    source     = $EnvFile
    cipher     = 'DPAPI-CurrentUser'
    entropy    = 'verbot-secrets-v1'
    file       = [System.IO.Path]::GetFileName($outFile)
    bytes      = $cipher.Length
    plain_sha256 = $fingerprint   # 不可逆指纹，用于核对是否同一份 .env
}
$manifestPath = Join-Path $OutDir ("secrets-$stamp.manifest.json")
($manifest | ConvertTo-Json -Depth 4) | Set-Content -LiteralPath $manifestPath -Encoding UTF8

Write-Host ("[secrets] 已加密备份：{0}" -f $outFile) -ForegroundColor Green
Write-Host ("[secrets] manifest：{0}" -f $manifestPath) -ForegroundColor Green
Write-Host ("[secrets] 指纹：{0}" -f $fingerprint.Substring(0, 16))
Write-Host '[secrets] 注意：DPAPI CurrentUser 只能由当前 Windows 用户解密；请连同 manifest 离线保管。'