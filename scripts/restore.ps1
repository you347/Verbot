# =============================================================================
# Verbot 数据恢复脚本（W7）
# -----------------------------------------------------------------------------
# 安全设计：
#   1. 必须显式传 -Confirm 才会执行；否则只打印用法与将要覆盖的范围并 exit 2。
#   2. 默认先停止应用服务（frontend/java/ai-python），恢复完成后再启动原本在跑的服务；
#      MySQL/Redis 依赖容器保持运行（MySQL 用 SQL 导入，Redis 通过卷替换）。
#   3. 不直接删除旧数据：
#        ai-python/data        → ai-python/data.pre-restore-<时间戳>
#        .run/harness-spool    → .run/harness-spool.pre-restore-<时间戳>
#        .run/verbot-uploads   → .run/verbot-uploads.pre-restore-<时间戳>
#   4. MySQL 会 DROP/CREATE 目标库后导入（-Confirm 已表示接受整库覆盖）。
#   5. Redis 用备份中的 dump.rdb/AOF 替换卷内容（等价于回滚到备份时刻）。
#
# 用法（PowerShell，仓库根目录）：
#   .\scripts\restore.ps1 -BackupDir database\backup\20261130-120000
#     ↑ 仅预演：打印计划后退出（exit 2）
#   .\scripts\restore.ps1 -BackupDir database\backup\20261130-120000 -Confirm
#   .\scripts\restore.ps1 -BackupDir ... -Confirm -VerifyHashes
#
# 依赖：备份目录由 scripts/backup.ps1 生成（含 manifest.json）。
# =============================================================================
#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$BackupDir,
    [switch]$Confirm,
    [string]$MysqlContainer = 'verbot-mysql',
    [string]$RedisContainer = 'verbot-redis',
    [string]$PythonContainer = 'verbot-ai-python',
    [string]$Database = 'verbot',
    [string]$MysqlUser = 'root',
    [string]$MysqlPassword = $env:MYSQL_PASSWORD,
    [string]$RedisPassword = $env:REDIS_PASSWORD,
    [switch]$VerifyHashes,
    [switch]$KeepServices
)

# PS 5.1 会把原生命令 stderr 当 ErrorRecord，Stop 会误终止；改用 Continue + 显式退出码检查。
$ErrorActionPreference = 'Continue'

function Write-Step([string]$Message) {
    Write-Host "[restore] $Message" -ForegroundColor Cyan
}

function Test-ContainerRunning([string]$Name) {
    $state = & docker inspect -f '{{.State.Running}}' $Name 2>$null
    return ($LASTEXITCODE -eq 0 -and ("$state".Trim() -eq 'true'))
}

function Assert-ExitCode([string]$What) {
    if ($LASTEXITCODE -ne 0) {
        throw "$What 失败（exit=$LASTEXITCODE）"
    }
}

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$BackupDir = (Resolve-Path $BackupDir).Path
$manifestPath = Join-Path $BackupDir 'manifest.json'

if (-not $MysqlPassword) { $MysqlPassword = 'verbot123' }

if (-not (Test-Path $manifestPath)) {
    throw "备份目录缺少 manifest.json：$BackupDir"
}
$manifest = Get-Content -Raw -Path $manifestPath | ConvertFrom-Json
$required = @(
    (Join-Path $BackupDir "mysql-$Database.sql"),
    (Join-Path $BackupDir 'ai-python-data')
)
foreach ($item in $required) {
    if (-not (Test-Path $item)) { throw "备份缺少必要内容：$item" }
}
if ($manifest.status -ne 'ok') {
    Write-Warning "备份 manifest.status = $($manifest.status)（可能不完整），继续前请确认。"
}

Write-Host ''
Write-Host '========== 恢复计划（请逐条确认） ==========' -ForegroundColor Yellow
Write-Host "备份目录 : $BackupDir"
Write-Host "备份时间 : $($manifest.created_at)"
Write-Host "MySQL    : DROP DATABASE IF EXISTS $Database; CREATE DATABASE; 导入 mysql-$Database.sql"
Write-Host "Redis    : 替换 $RedisContainer 的 /data 卷内容"
Write-Host "SQLite   : 替换 ai-python/data（旧目录改名为 data.pre-restore-<时间戳>）"
Write-Host "spool    : 替换 .run/harness-spool（旧目录改名保留）"
if ($manifest.artifacts | Where-Object { $_.type -eq 'uploads' }) {
    Write-Host 'uploads  : 替换 .run/verbot-uploads（旧目录改名保留）'
}
if ($manifest.artifacts | Where-Object { $_.type -eq 'output' }) {
    Write-Host 'output   : 替换 output/（旧目录改名保留）'
}
Write-Host '============================================' -ForegroundColor Yellow
Write-Host ''

if (-not $Confirm) {
    Write-Host '未传 -Confirm：仅预演，未做任何修改。确认执行请加 -Confirm。' -ForegroundColor Yellow
    exit 2
}

if (-not $RedisPassword) {
    throw "未设置 REDIS_PASSWORD（与 docker-compose.yml 同一变量）。"
}
if ($Database -notmatch '^[A-Za-z0-9_]+$') {
    throw "数据库名不合法：$Database"
}
& docker version --format '{{.Server.Version}}' *> $null
Assert-ExitCode 'docker 连接'
if (-not (Test-ContainerRunning $MysqlContainer)) {
    throw "MySQL 容器未运行：$MysqlContainer"
}

if ($VerifyHashes) {
    Write-Step '校验 manifest 中全部文件 sha256 ...'
    foreach ($f in $manifest.files) {
        $p = Join-Path $BackupDir ($f.path -replace '/', '\')
        if (-not (Test-Path $p)) { throw "备份文件缺失：$($f.path)" }
        $hash = (Get-FileHash -Algorithm SHA256 -Path $p).Hash.ToLower()
        if ($hash -ne $f.sha256) { throw "sha256 不匹配：$($f.path)" }
    }
    Write-Step '校验通过。'
}

$timestamp = Get-Date -Format 'yyyyMMdd-HHmmss'

# ----------------------------------------------------------------------
# 停止应用服务（幂等；记录原状态用于恢复后拉起）
# ----------------------------------------------------------------------
$appContainers = @('verbot-frontend', 'verbot-java', $PythonContainer)
$wasRunning = @{}
foreach ($c in $appContainers) {
    $wasRunning[$c] = Test-ContainerRunning $c
}
if (-not $KeepServices) {
    foreach ($c in $appContainers) {
        if ($wasRunning[$c]) {
            Write-Step "停止 $c ..."
            & docker stop $c | Out-Null
        }
    }
} else {
    Write-Warning '-KeepServices：应用仍在运行，SQLite/spool 复制可能不一致（仅建议在容器未启动时使用）。'
}

try {
    # ------------------------------------------------------------------
    # 1. MySQL
    # ------------------------------------------------------------------
    Write-Step "1/5 恢复 MySQL 数据库 $Database ..."
    $sqlHost = Join-Path $BackupDir "mysql-$Database.sql"
    & docker cp $sqlHost "${MysqlContainer}:/tmp/verbot-restore.sql"
    Assert-ExitCode 'docker cp mysql dump'
    & docker exec -e "MYSQL_PWD=$MysqlPassword" $MysqlContainer sh -c `
        "mysql -u$MysqlUser -e 'DROP DATABASE IF EXISTS $Database; CREATE DATABASE $Database CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;'"
    Assert-ExitCode '重建数据库'
    & docker exec -e "MYSQL_PWD=$MysqlPassword" $MysqlContainer sh -c `
        "mysql -u$MysqlUser --default-character-set=utf8mb4 $Database < /tmp/verbot-restore.sql"
    Assert-ExitCode '导入 mysqldump'
    & docker exec $MysqlContainer sh -c 'rm -f /tmp/verbot-restore.sql' | Out-Null

    # ------------------------------------------------------------------
    # 2. Redis（替换卷内容）
    # ------------------------------------------------------------------
    Write-Step '2/5 恢复 Redis 数据卷 ...'
    $redisBackup = Join-Path $BackupDir 'redis-data'
    if (Test-Path $redisBackup) {
        # PowerShell/Win32 会剥离模板内的双引号，改用 json 模板再解析，避免模板语法被破坏。
        $mountsJson = & docker inspect -f '{{json .Mounts}}' $RedisContainer
        Assert-ExitCode '读取 redis /data 卷'
        $volumeName = (($mountsJson | ConvertFrom-Json) |
            Where-Object { $_.Destination -eq '/data' } |
            Select-Object -First 1).Name
        if (-not $volumeName) { throw "无法解析 $RedisContainer 的 /data 卷名" }

        $redisWasRunning = Test-ContainerRunning $RedisContainer
        if ($redisWasRunning) { & docker stop $RedisContainer | Out-Null }

        $backupMount = ($redisBackup -replace '\\', '/')
        & docker run --rm --entrypoint sh `
            -v "${volumeName}:/data" `
            -v "${backupMount}:/backup:ro" `
            redis/redis-stack:latest `
            -c 'rm -rf /data/* /data/.[!.]* 2>/dev/null; cp -a /backup/. /data/ && echo restored'
        Assert-ExitCode '替换 Redis 数据卷'

        if ($redisWasRunning) { & docker start $RedisContainer | Out-Null }
    } else {
        Write-Warning '备份不含 redis-data，跳过 Redis 恢复。'
    }

    # ------------------------------------------------------------------
    # 3. ai-python/data（旧目录改名保留）
    # ------------------------------------------------------------------
    Write-Step '3/5 恢复 ai-python/data ...'
    $hostData = Join-Path (Join-Path $RepoRoot 'ai-python') 'data'
    if (Test-Path $hostData) {
        $aside = "$hostData.pre-restore-$timestamp"
        Move-Item -Path $hostData -Destination $aside
        Write-Step "旧数据已改名：$aside"
    }
    New-Item -ItemType Directory -Path $hostData -Force -ErrorAction Stop | Out-Null
    Get-ChildItem -LiteralPath (Join-Path $BackupDir 'ai-python-data') -Force | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $hostData -Recurse -Force -ErrorAction Stop
    }
    Write-Step 'ai-python/data 恢复完成。'

    # ------------------------------------------------------------------
    # 4. spool / uploads / output
    # ------------------------------------------------------------------
    Write-Step '4/5 恢复 spool / uploads / output ...'
    $pairs = @(
        @{ Name = 'harness-spool'; Dest = (Join-Path (Join-Path $RepoRoot '.run') 'harness-spool') },
        @{ Name = 'verbot-uploads'; Dest = (Join-Path (Join-Path $RepoRoot '.run') 'verbot-uploads') },
        @{ Name = 'output'; Dest = (Join-Path $RepoRoot 'output') }
    )
    foreach ($pair in $pairs) {
        $src = Join-Path $BackupDir $pair.Name
        if (-not (Test-Path $src)) { continue }
        if (Test-Path $pair.Dest) {
            $aside = "$($pair.Dest).pre-restore-$timestamp"
            Move-Item -Path $pair.Dest -Destination $aside -ErrorAction Stop
            Write-Step "旧目录已改名：$aside"
        }
        New-Item -ItemType Directory -Path $pair.Dest -Force -ErrorAction Stop | Out-Null
        Get-ChildItem -LiteralPath $src -Force | ForEach-Object {
            Copy-Item -LiteralPath $_.FullName -Destination $pair.Dest -Recurse -Force -ErrorAction Stop
        }
        Write-Step "已恢复：$($pair.Name)"
    }

    # ------------------------------------------------------------------
    # 5. 校验 + 拉起应用
    # ------------------------------------------------------------------
    Write-Step '5/5 校验 ...'
    $tableCount = & docker exec -e "MYSQL_PWD=$MysqlPassword" $MysqlContainer `
        mysql "-u$MysqlUser" -N -B -e "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$Database';"
    Assert-ExitCode 'MySQL 表数量校验'
    Write-Step "MySQL 表数量：$("$tableCount".Trim())"

    if (Test-ContainerRunning $RedisContainer) {
        $pong = & docker exec -e "REDISCLI_AUTH=$RedisPassword" $RedisContainer redis-cli PING 2>$null
        if ("$pong".Trim() -eq 'PONG') { Write-Step 'Redis PING 正常。' } else { Write-Warning 'Redis PING 异常，请检查口令/容器日志。' }
    } else {
        & docker start $RedisContainer | Out-Null
        Write-Step 'Redis 已重新启动（原处于停止状态）。'
    }

    if (-not $KeepServices) {
        foreach ($c in $appContainers) {
            if ($wasRunning[$c]) {
                & docker start $c | Out-Null
                Write-Step "已重新启动 $c"
            }
        }
    }

    Write-Step '恢复完成。建议执行：docker compose -f scripts/docker-compose.yml --profile app ps 并做一次黄金任务冒烟。'
    exit 0
}
catch {
    Write-Host "[restore] 失败：$($_.Exception.Message)" -ForegroundColor Red
    Write-Host '已停止的应用服务不会自动拉起，请修复后手动执行 docker start（或重新 compose up）。' -ForegroundColor Yellow
    exit 1
}