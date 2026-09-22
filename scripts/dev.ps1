<#
.SYNOPSIS
    Verbot 本地开发服务管理脚本

.DESCRIPTION
    统一管理 MySQL 8.0 与 Redis Stack 两个本地依赖服务，
    并在 status / check 时输出各服务端口的可用性。

.PARAMETER Action
    start   启动依赖服务（MySQL + Redis）
    stop    停止依赖服务（保留数据）
    restart 重启依赖服务
    status  查看容器状态与端口可用性
    check   仅检查端口占用情况
    logs    跟踪容器日志（Ctrl+C 退出）
    reset   停止并删除数据卷（危险：会清空数据库）

.EXAMPLE
    .\dev.ps1 start
    .\dev.ps1 status
    .\dev.ps1 check

.NOTES
    P0-P3 阶段本地常驻服务共 3 个：
      MySQL(3306) / Redis(6379, RedisInsight 8001) / FastAPI(8000)
    Mosquitto 按架构决策暂不启用，待 P5 恢复硬件。
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('start', 'stop', 'restart', 'status', 'check', 'logs', 'reset')]
    [string]$Action = 'status',

    [Parameter()]
    [switch]$Recreate
)

$ErrorActionPreference = 'Stop'
$ComposeFile = Join-Path $PSScriptRoot 'docker-compose.yml'
$TimeoutSec  = 90

function Write-Head($text) {
    Write-Host ''
    Write-Host "=== $text ===" -ForegroundColor Cyan
}

function Test-Port {
    param(
        [string]$TargetHost = '127.0.0.1',
        [int]$Port,
        [int]$TimeoutMs = 800
    )
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($TargetHost, $Port, $null, $null)
        $ok = $iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)
        if ($ok) { $client.EndConnect($iar) }
        return $ok
    }
    catch { return $false }
    finally { $client.Close() }
}

function Assert-Docker {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        Write-Host '[错误] 未检测到 docker 命令，请先安装 Docker Desktop。' -ForegroundColor Red
        exit 1
    }
    docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host '[错误] Docker 守护进程未运行，请先启动 Docker Desktop 并等待其就绪。' -ForegroundColor Red
        Write-Host '        启动后可执行 docker info 验证。' -ForegroundColor DarkGray
        exit 1
    }
}

function Invoke-Compose {
    param([string[]]$ComposeArgs)
    & docker compose -f $ComposeFile @ComposeArgs
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[错误] docker compose $($ComposeArgs -join ' ') 执行失败。" -ForegroundColor Red
        exit 1
    }
}

function Show-Ports {
    Write-Head '端口可用性'
    $targets = @(
        @{ Name = 'MySQL';        Port = 3306; Note = 'Java / Python 数据访问' },
        @{ Name = 'Redis';        Port = 6379; Note = 'Agent 实时状态（Python 写 / Java 读）' },
        @{ Name = 'RedisInsight'; Port = 8001; Note = '浏览器打开可视化界面' },
        @{ Name = 'SpringBoot';   Port = 8080; Note = 'Java 后端（需 IDE 或 mvnw 启动）' },
        @{ Name = 'FastAPI';      Port = 8000; Note = 'Python 服务（需先 conda activate verbot）' },
        @{ Name = 'Vue';          Port = 5173; Note = '前端开发服务器' }
    )
    foreach ($t in $targets) {
        $ok = Test-Port -Port $t.Port
        $mark = if ($ok) { '[ 已监听 ]' } else { '[ 未启动 ]' }
        $color = if ($ok) { 'Green' } else { 'DarkGray' }
        Write-Host ("{0} {1,-6} {2,-13} {3}" -f $mark, $t.Port, $t.Name, $t.Note) -ForegroundColor $color
    }
}

function Wait-Healthy {
    Write-Head "等待依赖服务就绪（最多 $TimeoutSec 秒）"
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        $mysqlOk = Test-Port -Port 3306
        $redisOk = Test-Port -Port 6379
        if ($mysqlOk -and $redisOk) {
            Write-Host 'MySQL 与 Redis 均已就绪。' -ForegroundColor Green
            return
        }
        Write-Host ("  等待中... MySQL:{0} Redis:{1}" -f $mysqlOk, $redisOk) -ForegroundColor DarkGray
        Start-Sleep -Seconds 3
    }
    Write-Host '[警告] 等待超时，请执行 .\dev.ps1 logs 查看容器日志。' -ForegroundColor Yellow
}

switch ($Action) {
    'start' {
        Assert-Docker
        Write-Head '启动依赖服务'
        $args = @('up', '-d')
        if ($Recreate) { $args += '--force-recreate' }
        Invoke-Compose -ComposeArgs $args
        Wait-Healthy
        Invoke-Compose -ComposeArgs @('ps')
        Show-Ports
    }
    'stop' {
        Assert-Docker
        Write-Head '停止依赖服务（数据保留）'
        Invoke-Compose -ComposeArgs @('down')
        Show-Ports
    }
    'restart' {
        Assert-Docker
        Write-Head '重启依赖服务'
        Invoke-Compose -ComposeArgs @('restart')
        Wait-Healthy
        Show-Ports
    }
    'status' {
        Assert-Docker
        Write-Head '容器状态'
        Invoke-Compose -ComposeArgs @('ps')
        Show-Ports
    }
    'check' {
        Show-Ports
    }
    'logs' {
        Assert-Docker
        Invoke-Compose -ComposeArgs @('logs', '-f', '--tail', '50')
    }
    'reset' {
        Assert-Docker
        Write-Host '[警告] 此操作会删除 MySQL 与 Redis 的全部数据卷！' -ForegroundColor Yellow
        $answer = Read-Host '确认请输入 yes'
        if ($answer -ne 'yes') {
            Write-Host '已取消。' -ForegroundColor DarkGray
            exit 0
        }
        Invoke-Compose -ComposeArgs @('down', '-v')
        Write-Host '数据卷已删除。下次 start 会重新执行 database/ 下的初始化脚本。' -ForegroundColor Green
    }
}