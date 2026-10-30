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
      MySQL(3307) / Redis(6380, RedisInsight 8002) / FastAPI(8000)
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
    # 只探 IPv4 回环会漏判：Vite 绑定 host:'localhost' 时只监听 ::1，
    # 于是 127.0.0.1 连不上但浏览器能打开。两个回环地址都试一遍；
    # 注意 TcpClient 无参构造固定是 IPv4 家族，连 ::1 必须显式指定 IPv6。
    foreach ($addr in @($TargetHost, '::1')) {
        $family = if ($addr.Contains(':')) {
            [System.Net.Sockets.AddressFamily]::InterNetworkV6
        }
        else {
            [System.Net.Sockets.AddressFamily]::InterNetwork
        }
        $client = New-Object System.Net.Sockets.TcpClient -ArgumentList $family
        try {
            $iar = $client.BeginConnect($addr, $Port, $null, $null)
            if ($iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)) {
                $client.EndConnect($iar)
                return $true
            }
        }
        catch { }
        finally { $client.Close() }
    }
    return $false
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
    # docker compose 把「Container xxx Running」这类进度写到 stderr。
    # 本脚本 $ErrorActionPreference='Stop'，一旦调用方把输出重定向到管道（2>&1 或 |），
    # 这些 stderr 会被当作异常直接中断，于是一个「容器已在运行」的正常状态看起来像故障。
    # 这里显式合并两条流并降级为普通文本输出。
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & docker compose -f $ComposeFile @ComposeArgs 2>&1 | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) {
                Write-Host $_.Exception.Message
            }
            else {
                Write-Host $_
            }
        }
    }
    finally {
        $ErrorActionPreference = $prev
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[错误] docker compose $($ComposeArgs -join ' ') 执行失败。" -ForegroundColor Red
        exit 1
    }
}

function Show-Ports {
    Write-Head '端口可用性'
    $targets = @(
        @{ Name = 'MySQL';        Port = 3307; Note = 'Java / Python 数据访问' },
        @{ Name = 'Redis';        Port = 6380; Note = 'Agent 实时状态（Python 写 / Java 读）' },
        @{ Name = 'RedisInsight'; Port = 8002; Note = '浏览器打开可视化界面' },
        @{ Name = 'SpringBoot';   Port = 8082; Note = 'Java 后端（stack.ps1 start 或 mvn spring-boot:run）' },
        @{ Name = 'FastAPI';      Port = 8000; Note = 'Python 服务（stack.ps1 start -WithAi）' },
        @{ Name = 'Vue';          Port = 5175; Note = '前端开发服务器' }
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
        $mysqlOk = Test-Port -Port 3307
        $redisOk = Test-Port -Port 6380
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