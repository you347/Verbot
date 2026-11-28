<#
.SYNOPSIS
    Verbot 本地开发服务管理脚本

.DESCRIPTION
    统一管理 MySQL 8.0 与 Redis Stack 两个本地依赖服务，
    并在 status / check 时输出各服务端口的可用性。
    依赖就绪后还会执行 database/migrations 下尚未应用的迁移，
    避免出现「代码是新的、库是旧的」这类 500。

.PARAMETER Action
    start   启动依赖服务（MySQL + Redis），并应用待执行的数据库迁移
    stop    停止依赖服务（保留数据）
    restart 重启依赖服务，并应用待执行的数据库迁移
    status  查看容器状态与端口可用性
    check   仅检查端口占用情况
    logs    跟踪容器日志（Ctrl+C 退出）
    reset   停止并删除数据卷（危险：会清空数据库）
    migrate 只应用待执行的数据库迁移（不改动容器状态）

.EXAMPLE
    .\dev.ps1 start
    .\dev.ps1 status
    .\dev.ps1 check
    .\dev.ps1 migrate

.NOTES
    P0-P3 阶段本地常驻服务共 3 个：
      MySQL(3307) / Redis(6380, RedisInsight 8002) / FastAPI(8000)
    Mosquitto 按架构决策暂不启用，待 P5 恢复硬件。
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('start', 'stop', 'restart', 'status', 'check', 'logs', 'reset', 'migrate')]
    [string]$Action = 'status',

    [Parameter()]
    [switch]$Recreate
)

$ErrorActionPreference = 'Stop'
$ComposeFile    = Join-Path $PSScriptRoot 'docker-compose.yml'
$TimeoutSec     = 90
$MigrationsDir  = Join-Path $PSScriptRoot '..\database\migrations'
$MysqlContainer = 'verbot-mysql'
$MysqlDatabase  = 'verbot'
$MysqlPassword  = 'verbot123'

# migrations 里有若干「一次性」语句（ALTER TABLE ADD COLUMN 在 MySQL 8 不支持 IF NOT EXISTS）。
# 重跑时它们会报下列「对象已存在」错误，视为早已应用 —— 首次接入登记表时，
# 历史迁移正是靠这个口径自动对齐的。其余错误一律按失败处理。
$DuplicateObjectCodes = @('1050', '1060', '1061', '1062', '1091', '1826', '3822')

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
    # compose 的 redis 使用 ${REDIS_PASSWORD:?}：未设置时任何 compose 子命令都会失败。
    # 先给出可读提示，避免只看到一长串 interpolation 错误。
    if (-not $env:REDIS_PASSWORD) {
        Write-Host '[提示] 未设置 REDIS_PASSWORD：compose 中的 requirepass 为必填（set REDIS_PASSWORD）。' -ForegroundColor Yellow
        Write-Host '        设置示例（仅当前终端）：$env:REDIS_PASSWORD = ''<本地口令>''' -ForegroundColor DarkGray
    }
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

function Invoke-Mysql {
    param([string]$Sql)
    # 同 Invoke-Compose：本脚本 $ErrorActionPreference='Stop'，
    # 原生命令的 stderr 一旦进入管道就会被当成异常，这里临时放宽后自行判退出码。
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        # 口令走 MYSQL_PWD，避免明文密码出现在命令行、也免掉客户端的安全告警噪声。
        $out = & docker exec --env "MYSQL_PWD=$MysqlPassword" $MysqlContainer `
            mysql -uroot --default-character-set=utf8mb4 --skip-column-names --batch $MysqlDatabase -e $Sql 2>&1
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
    }
    $lines = @($out | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { [string]$_ }
        })
    if ($code -ne 0) {
        Write-Host ('[错误] mysql 执行失败：' + (($lines | Select-Object -Last 3) -join ' / ')) -ForegroundColor Red
        exit 1
    }
    return $lines
}

function Invoke-Migrations {
    Write-Head '数据库迁移'

    if (-not (Test-Port -Port 3307)) {
        Write-Host '[错误] MySQL 未监听 3307，无法执行迁移。' -ForegroundColor Red
        exit 1
    }

    # 登记表：只记「跑过哪些文件」，而不是看库里对象是否存在。
    # 因为有些迁移是一次性 DDL，靠对象探测无法区分「已应用」和「部分应用」。
    Invoke-Mysql -Sql @'
CREATE TABLE IF NOT EXISTS schema_migrations (
  filename VARCHAR(255) NOT NULL,
  applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  skipped_object_errors INT NOT NULL DEFAULT 0,
  PRIMARY KEY (filename)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
'@ | Out-Null

    # 回滚脚本不是正向迁移：命名以 *_rollback.sql 结尾的文件必须人工执行。
    # 曾因把 rollback 当迁移自动跑，把刚加的列/表又删回去（2026-11-23 WB-4 复现）。
    $files = @(Get-ChildItem -Path $MigrationsDir -Filter '*.sql' |
        Where-Object { $_.Name -notmatch '_rollback\.sql$' } | Sort-Object Name)
    if ($files.Count -eq 0) {
        Write-Host '未找到迁移脚本，跳过。' -ForegroundColor DarkGray
        return
    }

    $applied = @(Invoke-Mysql -Sql 'SELECT filename FROM schema_migrations;')
    $firstRun = ($applied.Count -eq 0)
    $pending = @($files | Where-Object { $applied -notcontains $_.Name })

    if ($pending.Count -eq 0) {
        Write-Host ("全部 {0} 个迁移均已应用。" -f $files.Count) -ForegroundColor Green
        return
    }

    Write-Host ("待应用 {0} 个 / 共 {1} 个" -f $pending.Count, $files.Count) -ForegroundColor DarkGray

    foreach ($file in $pending) {
        # 拷进容器再让容器内的 sh 做重定向：字节不过 PowerShell 管道，
        # 脚本里的中文注释不会因控制台代码页被转码。
        $remote = "/tmp/verbot_mig_$($file.Name)"
        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            & docker cp $file.FullName "${MysqlContainer}:$remote" 2>&1 | Out-Null
            if ($LASTEXITCODE -ne 0) {
                Write-Host ("[错误] 无法把 {0} 复制到容器。" -f $file.Name) -ForegroundColor Red
                exit 1
            }
            # --force 让同一文件内的语句全部执行完，这样才能把「对象已存在」的噪声
            # 与真正的失败区分开；否则第一条重复列就会中断后面的语句。
            $out = & docker exec --env "MYSQL_PWD=$MysqlPassword" $MysqlContainer `
                sh -c "mysql -uroot --default-character-set=utf8mb4 --force --skip-column-names --batch $MysqlDatabase < $remote" 2>&1
            & docker exec $MysqlContainer rm -f $remote 2>&1 | Out-Null
        }
        finally {
            $ErrorActionPreference = $prev
        }

        $text = ($out | ForEach-Object {
                if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { [string]$_ }
            }) -join "`n"

        $codes = @([regex]::Matches($text, 'ERROR (\d+)') | ForEach-Object { $_.Groups[1].Value })
        $fatal = @($codes | Where-Object { $DuplicateObjectCodes -notcontains $_ })

        if ($fatal.Count -gt 0) {
            Write-Host ("[失败] {0}" -f $file.Name) -ForegroundColor Red
            ($text -split "`n" | Where-Object { $_ -match 'ERROR' } | Select-Object -First 5) |
                ForEach-Object { Write-Host ('        ' + $_) -ForegroundColor DarkGray }
            Write-Host '迁移中断：请修正脚本后重试（该文件未写入登记表，下次会重新执行）。' -ForegroundColor Red
            exit 1
        }

        Invoke-Mysql -Sql ("INSERT INTO schema_migrations (filename, skipped_object_errors) VALUES ('{0}', {1});" -f $file.Name, $codes.Count) | Out-Null

        if ($codes.Count -eq 0) {
            Write-Host ("  [已应用] {0}" -f $file.Name) -ForegroundColor Green
        }
        else {
            Write-Host ("  [已对齐] {0}（{1} 条语句报对象已存在，按已应用处理）" -f $file.Name, $codes.Count) -ForegroundColor Yellow
        }
    }

    Write-Host '数据库迁移完成。' -ForegroundColor Green
    if ($firstRun) {
        Write-Host '  首次接入迁移登记表：历史脚本按「对象已存在」自动对齐，属预期行为。' -ForegroundColor DarkGray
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

function Test-RedisPing {
    # PING 校验 Redis 是否「真的可用」：端口可连 ≠ 认证通过（requirepass 后无密码会返回 NOAUTH）。
    # 口令只从【容器内环境变量】读取：不进入宿主机命令行、不打印、不落日志。
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        if ($env:REDIS_PASSWORD) {
            $out = & docker exec verbot-redis sh -c 'redis-cli --no-auth-warning -a "$REDIS_PASSWORD" ping' 2>&1
        }
        else {
            # 未设置密码：兼容尚未启用 requirepass 的旧容器。
            $out = & docker exec verbot-redis redis-cli ping 2>&1
        }
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
    }
    $text = @($out | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { [string]$_ }
        }) -join ' '
    return ($code -eq 0 -and $text -match 'PONG')
}

function Wait-Healthy {
    Write-Head "等待依赖服务就绪（最多 $TimeoutSec 秒）"
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        $mysqlOk = Test-Port -Port 3307
        $redisOk = (Test-Port -Port 6380) -and (Test-RedisPing)
        if ($mysqlOk -and $redisOk) {
            Write-Host 'MySQL 与 Redis 均已就绪（Redis 已通过 PING 认证校验）。' -ForegroundColor Green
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
        Invoke-Migrations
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
        Invoke-Migrations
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
    'migrate' {
        Assert-Docker
        Invoke-Migrations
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
        Write-Host '数据卷已删除。下次 start 会重新执行 database/ 下的初始化脚本，并应用 migrations/ 的全部迁移。' -ForegroundColor Green
    }
}