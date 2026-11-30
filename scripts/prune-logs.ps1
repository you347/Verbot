# =============================================================================
# Verbot 日志清理脚本（W6）
# -----------------------------------------------------------------------------
# 用途   ：按 -Days 删除 .run/logs 下过期的「轮转」日志备份
#          （Java 文本 java.[n].log、Java JSON java-json.[n].log、Python ai.jsonl.[n]）。
# 安全语义：
#   1. 默认 dry-run，只打印计划，不删除任何文件；
#   2. 必须显式 -Confirm 才执行 Remove-Item；
#   3. 活动日志（java.log / java-json.log / ai.jsonl / ai.log）永不在删除范围；
#   4. 只处理指定目录下的文件，不递归、不删目录；
#   5. 任一条删除失败 -> 汇总并 exit 1，便于计划任务告警。
#
# 用法：
#   .\scripts\prune-logs.ps1                          # 预演，保留 14 天
#   .\scripts\prune-logs.ps1 -Days 7                  # 预演，保留 7 天
#   .\scripts\prune-logs.ps1 -Days 7 -Confirm         # 真正删除
#   .\scripts\prune-logs.ps1 -Patterns '*.log' -Confirm  # 额外清理外部脚本日志（活动文件仍受保护）
#
# 退出码：0 = dry-run 或全部成功；1 = 有删除失败；2 = 参数/目录错误。
# =============================================================================
[CmdletBinding()]
param(
    # 保留天数：早于 now - Days 的轮转文件才会被删除
    [ValidateRange(1, 3650)]
    [int]$Days = 14,

    # 日志目录；留空 = 仓库根/.run/logs
    [string]$LogDir = '',

    # 轮转文件匹配模式（PowerShell -like 通配符，支持 [0-9] 字符类）
    [string[]]$Patterns = @('java.[0-9]*.log', 'java-json.[0-9]*.log', 'ai.jsonl.[0-9]*'),

    # 必须显式传入才会真正删除（默认只预演）
    [switch]$Confirm
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# 活动日志白名单：即使模式命中也不删除
$ActiveNames = @('java.log', 'java-json.log', 'ai.jsonl', 'ai.log')

$repoRoot = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($LogDir)) {
    $logPath = Join-Path $repoRoot '.run/logs'
}
else {
    $logPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($LogDir)
}

Write-Host '=== Verbot 日志清理 ===' -ForegroundColor Cyan
Write-Host ("模式    : {0}" -f ($Patterns -join ', '))
Write-Host ("保留    : 最近 {0} 天（早于该时间的轮转文件才会清理）" -f $Days)
Write-Host ("目录    : {0}" -f $logPath)
Write-Host ("动作    : {0}" -f $(if ($Confirm) { '删除（已传 -Confirm）' } else { 'DRY-RUN（不删除）' }))

if (-not (Test-Path -LiteralPath $logPath -PathType Container)) {
    Write-Host ("[ERROR] 日志目录不存在：{0}" -f $logPath) -ForegroundColor Red
    exit 2
}

$cutoff = (Get-Date).AddDays(-$Days)
Write-Host ("阈值    : 最后写入早于 {0:yyyy-MM-dd HH:mm:ss}" -f $cutoff)
Write-Host ''

$candidates = @()
$activeSkipped = @()
$freshKept = 0

foreach ($file in (Get-ChildItem -LiteralPath $logPath -File -ErrorAction Stop)) {
    if ($ActiveNames -contains $file.Name) {
        $activeSkipped += $file.Name
        continue
    }

    $matched = $false
    foreach ($pattern in $Patterns) {
        if ($file.Name -like $pattern) {
            $matched = $true
            break
        }
    }
    if (-not $matched) {
        continue
    }

    if ($file.LastWriteTime -lt $cutoff) {
        $candidates += $file
    }
    else {
        $freshKept++
    }
}

$totalBytes = 0
if ($candidates.Count -gt 0) {
    $totalBytes = ($candidates | Measure-Object -Property Length -Sum).Sum
}
$totalMb = [math]::Round(($totalBytes / 1MB), 2)

Write-Host ("活动文件（跳过）: {0}" -f $(if ($activeSkipped.Count -gt 0) { $activeSkipped -join ', ' } else { '无' }))
Write-Host ("未到期（保留）  : {0} 个" -f $freshKept)
Write-Host ("待清理          : {0} 个，共 {1} MB" -f $candidates.Count, $totalMb)
Write-Host ''

if ($candidates.Count -eq 0) {
    Write-Host '[OK] 没有需要清理的过期轮转文件。' -ForegroundColor Green
    exit 0
}

$planRows = $candidates |
    Sort-Object LastWriteTime |
    Select-Object @{ n = '文件'; e = { $_.FullName } },
                  @{ n = '最后写入'; e = { $_.LastWriteTime.ToString('yyyy-MM-dd HH:mm:ss') } },
                  @{ n = '大小KB'; e = { [math]::Round($_.Length / 1KB, 1) } }

$planRows | Format-Table -AutoSize | Out-String -Width 220 | Write-Host

if (-not $Confirm) {
    Write-Host '[DRY-RUN] 未删除任何文件。确认执行请追加 -Confirm。' -ForegroundColor Yellow
    exit 0
}

$deleted = 0
$failed = @()
foreach ($file in $candidates) {
    try {
        Remove-Item -LiteralPath $file.FullName -Force -ErrorAction Stop
        $deleted++
        Write-Host ("[DELETED] {0}" -f $file.FullName) -ForegroundColor DarkGray
    }
    catch {
        $failed += [pscustomobject]@{ Path = $file.FullName; Error = $_.Exception.Message }
        Write-Warning ("删除失败：{0} -> {1}" -f $file.FullName, $_.Exception.Message)
    }
}

Write-Host ''
Write-Host ("完成：成功 {0} 个，失败 {1} 个，释放约 {2} MB。" -f $deleted, $failed.Count, $totalMb)

if ($failed.Count -gt 0) {
    $failed | Format-Table -AutoSize | Out-String -Width 220 | Write-Host
    exit 1
}

exit 0