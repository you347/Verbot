<#
.SYNOPSIS
    SE-1：一次性生成稳定的 API_KEY_SECRET，写入 gitignored 本地文件（值不打印）。

.DESCRIPTION
    Java 用 API_KEY_SECRET 对 api_keys.encrypted_key 做 AES-256-GCM 加解密。
    当机器没有该密钥时，scripts/verify-runtime.ps1 过去会注入「进程内随机密钥」，
    每次重启都变化：加密时与解密时密钥不一致 -> GCM 认证失败 -> 50001「API Key 解密失败」。
    本脚本提供稳定供给路径：生成 32 字节随机密钥 -> Base64 -> scripts/.api-key-secret.local
    （已 gitignore）。verify-runtime.ps1 读取优先级：env > 该文件 > 随机兜底（响亮告警）。

    本脚本【不】修改用户环境变量；是否把该值设为持久用户环境变量由用户裁决：
      [Environment]::SetEnvironmentVariable('API_KEY_SECRET', (Get-Content 'scripts/.api-key-secret.local' -Raw).Trim(), 'User')

.NOTES
    - 密钥值绝不 echo 到 stdout / 报告 / 日志；
    - 已有 env 或已有文件时不覆盖（覆盖会让既有加密行更难恢复）；
    - 固定密钥后，此前用随机密钥加密的 api_keys 行需要重新录入 Key（重建行）。
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

$SecretFile = Join-Path $PSScriptRoot '.api-key-secret.local'

if (-not [string]::IsNullOrWhiteSpace($env:API_KEY_SECRET)) {
    Write-Host '[SKIP] 当前会话已存在 API_KEY_SECRET（值不显示，不覆盖、不改写任何文件）。'
    Write-Host '       如需确认与运行中的 Java 是否同一密钥，对比 Java 启动日志的 keyFp。'
    exit 0
}

if (Test-Path -LiteralPath $SecretFile) {
    Write-Host "[SKIP] 已存在稳定密钥文件：$SecretFile（值不显示，不覆盖）。"
    Write-Host '       若要把该文件设为持久用户环境变量（示例，值不经过 stdout）：'
    Write-Host "       [Environment]::SetEnvironmentVariable('API_KEY_SECRET', (Get-Content -LiteralPath '$SecretFile' -Raw).Trim(), 'User')"
    exit 0
}

$secretBytes = New-Object byte[] 32
[System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($secretBytes)
$secretValue = [Convert]::ToBase64String($secretBytes)
[System.IO.File]::WriteAllText($SecretFile, $secretValue)
$secretValue = $null
$secretBytes = $null

# 权限收紧：去掉继承，仅当前用户可完全控制（失败不阻断，仅提示）
try {
    $me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    icacls $SecretFile /inheritance:r /grant:r "${me}:F" | Out-Null
} catch {
    Write-Host "[WARN] 收紧文件权限失败：$($_.Exception.Message)" -ForegroundColor DarkYellow
}

Write-Host "[OK] 已生成稳定 API_KEY_SECRET 到：$SecretFile（已 gitignore，值不显示）。"
Write-Host '     后续路径（二选一，由用户裁决）：'
Write-Host '     A) 保持现状：scripts/verify-runtime.ps1 会优先读取该文件（稳定，跨重启一致）；'
Write-Host '     B) 设为持久用户环境变量（示例，值不经过 stdout）：'
Write-Host "        [Environment]::SetEnvironmentVariable('API_KEY_SECRET', (Get-Content -LiteralPath '$SecretFile' -Raw).Trim(), 'User')"
Write-Host '     注意：固定密钥后，此前用随机密钥加密的 api_keys 行需重新录入 Key（重建行）。'
exit 0