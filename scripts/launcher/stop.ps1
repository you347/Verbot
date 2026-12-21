# Verbot 便携全栈停止器（卸载/排障用）
$ErrorActionPreference = 'SilentlyContinue'
$Root = Split-Path -Parent $PSScriptRoot
$RootPrefix = $Root.TrimEnd('\') + '\'
$Data = Join-Path $env:LOCALAPPDATA 'Verbot\data'
$ConfigFile = Join-Path $Data 'config.env'
$cfg = @{}
if (Test-Path $ConfigFile) {
    foreach ($line in Get-Content $ConfigFile) {
        $t = $line.Trim()
        if (-not $t -or $t.StartsWith('#')) { continue }
        $i = $t.IndexOf('=')
        if ($i -gt 0) { $cfg[$t.Substring(0, $i).Trim()] = $t.Substring($i + 1).Trim() }
    }
}

# 目标端口取 start.ps1 实际落盘的 PORT_*；缺失/非法时回退默认端口。
function Get-ConfigPort([string]$Name, [int]$Default) {
    $parsed = 0
    $raw = [string]$cfg["PORT_$Name"]
    if ([int]::TryParse($raw, [ref]$parsed) -and $parsed -gt 0 -and $parsed -le 65535) { return $parsed }
    return $Default
}

# 与 start.ps1 的 Test-OwnProcess 一致：可执行文件必须位于本安装目录内（带分隔符前缀，避免同名前缀误判）。
function Test-OwnProcess([int]$ProcessId) {
    if (-not $ProcessId) { return $false }
    $proc = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    if (-not $proc) { return $false }
    try {
        $path = [string]$proc.Path
        if (-not $path) { return $false }
        return $path.StartsWith($RootPrefix, [System.StringComparison]::OrdinalIgnoreCase)
    } catch { return $false }
}

function Get-ListenerIds([int]$Port) {
    $ids = @()
    foreach ($conn in @(Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)) {
        $procId = [int]$conn.OwningProcess
        if ($procId -gt 0 -and $ids -notcontains $procId) { $ids += $procId }
    }
    return $ids
}

# 只结束监听指定端口且属于本安装目录的进程；外部程序一律跳过，绝不按端口误杀。
function Stop-OwnedListener([int]$Port, [string]$Name) {
    foreach ($procId in (Get-ListenerIds $Port)) {
        if (Test-OwnProcess $procId) {
            Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
            Write-Host "[stop] 已停止 $Name（PID $procId，端口 $Port）"
        } else {
            Write-Host "[skip] 端口 $Port 上的 $Name 监听进程 PID $procId 不属于本安装目录，已跳过"
        }
    }
}

function Test-HasOwnedListener([int]$Port) {
    foreach ($procId in (Get-ListenerIds $Port)) {
        if (Test-OwnProcess $procId) { return $true }
    }
    return $false
}

$javaPort = Get-ConfigPort 'JAVA' 8082
$pythonPort = Get-ConfigPort 'PYTHON' 8000
$redisPort = Get-ConfigPort 'REDIS' 6380
$mysqlPort = Get-ConfigPort 'MYSQL' 3307

Stop-OwnedListener $pythonPort 'Python AI 服务'
Stop-OwnedListener $javaPort 'Java 后端'

# Redis / MySQL：仅当端口上的监听进程属于本安装目录时，才用客户端发往实际端口优雅关闭，再兜底强杀。
$redisCli = Join-Path $Root 'runtime\redis\redis-cli.exe'
if ((Test-Path $redisCli) -and $cfg['REDIS_PASSWORD'] -and (Test-HasOwnedListener $redisPort)) {
    & $redisCli -h 127.0.0.1 -p $redisPort -a $cfg['REDIS_PASSWORD'] shutdown nosave 2>$null | Out-Null
    Start-Sleep -Milliseconds 800
}
Stop-OwnedListener $redisPort 'Redis'

$mysqlAdmin = Join-Path $Root 'runtime\mysql\bin\mysqladmin.exe'
if ((Test-Path $mysqlAdmin) -and $cfg['MYSQL_PASSWORD'] -and (Test-HasOwnedListener $mysqlPort)) {
    & $mysqlAdmin '--user=verbot' "--password=$($cfg['MYSQL_PASSWORD'])" '--host=127.0.0.1' "--port=$mysqlPort" shutdown 2>$null | Out-Null
    Start-Sleep -Milliseconds 800
}
Stop-OwnedListener $mysqlPort 'MySQL'
