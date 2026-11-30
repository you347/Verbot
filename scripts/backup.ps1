# =============================================================================
# Verbot 数据备份脚本（W7）
# -----------------------------------------------------------------------------
# 备份范围（全部落在 database/backup/<时间戳>/，database/backup/ 已被 .gitignore 排除）：
#   1. MySQL：整库逻辑备份 mysqldump --single-transaction（在 verbot-mysql 容器内落盘后 docker cp）
#   2. Redis：BGSAVE 后复制 /data（dump.rdb + 可能的 appendonlydir）
#   3. ai-python/data：checkpoints.sqlite / effects.sqlite（SQLite Online Backup API，
#      运行中也能拿到一致快照）+ chroma 向量目录
#   4. spool：.run/harness-spool（Java/Python 共享 Job 输出）
#   5. uploads：.run/verbot-uploads（Java 上传附件；可选 -SkipUploads）
#   6. output：仓库 output/（默认不备份，加 -IncludeOutput 才备份；产出可能很大）
#
# 用法（PowerShell，仓库根目录）：
#   .\scripts\backup.ps1
#   .\scripts\backup.ps1 -OutDir D:\verbot-backups\2026-11-30
#   $env:MYSQL_PASSWORD='<口令>'; $env:REDIS_PASSWORD='<口令>'; .\scripts\backup.ps1
#
# 失败语义：任何一步失败 → 立即停止并 exit 1（已产出的部分保留，manifest 不写或标记 failed）。
# 注意：口令通过 docker exec -e MYSQL_PWD / REDISCLI_AUTH 传入容器，不写进本脚本；
#      但会短暂出现在宿主进程参数中（仅本机可见）。
# =============================================================================
#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$OutDir,
    [string]$MysqlContainer = 'verbot-mysql',
    [string]$RedisContainer = 'verbot-redis',
    [string]$PythonContainer = 'verbot-ai-python',
    [string]$Database = 'verbot',
    [string]$MysqlUser = 'root',
    [string]$MysqlPassword = $env:MYSQL_PASSWORD,
    [string]$RedisPassword = $env:REDIS_PASSWORD,
    [int]$RedisBgSaveTimeoutSeconds = 120,
    [switch]$SkipUploads,
    [switch]$IncludeOutput
)

# Windows PowerShell 5.1 把原生命令（docker/redis-cli）的 stderr 当成 ErrorRecord，
# 若 $ErrorActionPreference='Stop' 会直接终止脚本；因此这里用 Continue，
# 所有外部命令改用 Assert-ExitCode 显式检查退出码，文件操作显式 -ErrorAction Stop。
$ErrorActionPreference = 'Continue'

function Write-Step([string]$Message) {
    Write-Host "[backup] $Message" -ForegroundColor Cyan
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
$Timestamp = Get-Date -Format 'yyyyMMdd-HHmmss'
if (-not $OutDir) {
    $OutDir = Join-Path (Join-Path (Join-Path $RepoRoot 'database') 'backup') $Timestamp
}
$OutDir = [System.IO.Path]::GetFullPath($OutDir)

if (-not $MysqlPassword) {
    $MysqlPassword = 'verbot123'
    Write-Warning "未设置 MYSQL_PASSWORD，使用 compose 默认值 verbot123（与 scripts/docker-compose.yml 一致）。"
}
if (-not $RedisPassword) {
    throw "未设置 REDIS_PASSWORD：请先 `$env:REDIS_PASSWORD='<口令>'`（与 docker-compose.yml 同一变量）。"
}

Write-Step "仓库根：$RepoRoot"
Write-Step "输出目录：$OutDir"

& docker version --format '{{.Server.Version}}' *> $null
Assert-ExitCode 'docker 连接'

if (Test-Path $OutDir) {
    $existing = Get-ChildItem -Force $OutDir
    if ($existing) { throw "输出目录已存在且非空：$OutDir（请换 -OutDir 或先清理）" }
} else {
    New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
}

$manifest = [ordered]@{
    created_at   = (Get-Date).ToString('o')
    host         = $env:COMPUTERNAME
    database     = $Database
    artifacts    = @()
    status       = 'in_progress'
    error        = $null
}

$tempInContainer = '/tmp/verbot-backup'

try {
    # ------------------------------------------------------------------
    # 1. MySQL
    # ------------------------------------------------------------------
    Write-Step '1/6 MySQL 逻辑备份 ...'
    if (-not (Test-ContainerRunning $MysqlContainer)) {
        throw "MySQL 容器未运行：$MysqlContainer（先 docker compose --profile app up -d mysql）"
    }
    $sqlName = "mysql-$Database.sql"
    $sqlPathInContainer = "$tempInContainer/mysql.sql"
    & docker exec -e "MYSQL_PWD=$MysqlPassword" $MysqlContainer sh -c `
        "mkdir -p $tempInContainer && mysqldump -u$MysqlUser --single-transaction --quick --routines --triggers --events --default-character-set=utf8mb4 --no-tablespaces $Database > $sqlPathInContainer"
    Assert-ExitCode 'mysqldump'
    & docker cp "${MysqlContainer}:$sqlPathInContainer" (Join-Path $OutDir $sqlName)
    Assert-ExitCode 'docker cp mysql dump'
    & docker exec $MysqlContainer sh -c "rm -f $sqlPathInContainer" | Out-Null
    $manifest.artifacts += [ordered]@{ type = 'mysql'; path = $sqlName }

    # ------------------------------------------------------------------
    # 2. Redis
    # ------------------------------------------------------------------
    Write-Step '2/6 Redis BGSAVE + 复制 /data ...'
    if (-not (Test-ContainerRunning $RedisContainer)) {
        throw "Redis 容器未运行：$RedisContainer"
    }
    & docker exec -e "REDISCLI_AUTH=$RedisPassword" $RedisContainer redis-cli BGSAVE | Out-Null
    Assert-ExitCode 'redis-cli BGSAVE'

    $deadline = (Get-Date).AddSeconds($RedisBgSaveTimeoutSeconds)
    $saved = $false
    while ((Get-Date) -lt $deadline) {
        $info = & docker exec -e "REDISCLI_AUTH=$RedisPassword" $RedisContainer redis-cli INFO persistence 2>$null
        if ($LASTEXITCODE -eq 0 -and $info -match 'rdb_bgsave_in_progress:0' -and $info -match 'rdb_last_bgsave_status:ok') {
            $saved = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    if (-not $saved) {
        throw "Redis BGSAVE 在 $RedisBgSaveTimeoutSeconds 秒内未完成（可改用 AOF 复制或排查 rdb_last_bgsave_status）"
    }

    $redisDest = Join-Path $OutDir 'redis-data'
    New-Item -ItemType Directory -Path $redisDest -Force | Out-Null
    & docker cp "${RedisContainer}:/data/." $redisDest
    Assert-ExitCode 'docker cp redis /data'
    $manifest.artifacts += [ordered]@{ type = 'redis'; path = 'redis-data' }

    # ------------------------------------------------------------------
    # 3. ai-python/data
    # ------------------------------------------------------------------
    Write-Step '3/6 ai-python/data（SQLite 在线备份 + chroma）...'
    $pyDataDest = Join-Path $OutDir 'ai-python-data'
    New-Item -ItemType Directory -Path $pyDataDest -Force | Out-Null

    if (Test-ContainerRunning $PythonContainer) {
        $helper = @'
import os
import shutil
import sqlite3

SRC = "/app/data"
DST = "/tmp/verbot-backup"
os.makedirs(DST, exist_ok=True)

for name in ("checkpoints.sqlite", "effects.sqlite"):
    src = os.path.join(SRC, name)
    if not os.path.exists(src):
        print("skip (missing):", name)
        continue
    dst = os.path.join(DST, name)
    if os.path.exists(dst):
        os.remove(dst)
    conn_src = sqlite3.connect(src)
    conn_dst = sqlite3.connect(dst)
    try:
        conn_src.backup(conn_dst)
        print("ok:", name)
    finally:
        conn_dst.close()
        conn_src.close()

chroma = os.path.join(SRC, "chroma")
# SQLite 已用 Online Backup API 处理；其余内容（如 proactive/ 状态目录）原样复制。
SQLITE_NAMES = ("checkpoints.sqlite", "effects.sqlite")
for entry in os.listdir(SRC):
    if entry in SQLITE_NAMES or entry.startswith(("checkpoints.sqlite-", "effects.sqlite-")):
        continue
    src_entry = os.path.join(SRC, entry)
    dst_entry = os.path.join(DST, entry)
    if os.path.isdir(src_entry):
        shutil.copytree(src_entry, dst_entry, dirs_exist_ok=True)
        print("ok:", entry)
    else:
        shutil.copy2(src_entry, dst_entry)
        print("ok:", entry)
'@
        $helperHost = Join-Path ([System.IO.Path]::GetTempPath()) ("verbot-backup-{0}.py" -f $Timestamp)
        [System.IO.File]::WriteAllText($helperHost, $helper, [System.Text.UTF8Encoding]::new($false))
        try {
            & docker cp $helperHost "${PythonContainer}:$tempInContainer-backup.py"
            Assert-ExitCode 'docker cp sqlite helper'
            & docker exec $PythonContainer python "$tempInContainer-backup.py"
            Assert-ExitCode 'SQLite 在线备份（容器内）'
            & docker cp "${PythonContainer}:$tempInContainer/." $pyDataDest
            Assert-ExitCode 'docker cp ai-python/data'
            & docker exec $PythonContainer sh -c "rm -rf $tempInContainer $tempInContainer-backup.py" | Out-Null
        } finally {
            Remove-Item -Force $helperHost -ErrorAction SilentlyContinue
        }
    } else {
        Write-Warning "Python 容器未运行：直接复制宿主 ai-python/data（进程已停止，SQLite 仍可能是 WAL 未 checkpoint 状态）。"
        $hostData = Join-Path (Join-Path $RepoRoot 'ai-python') 'data'
        if (Test-Path $hostData) {
            Get-ChildItem -LiteralPath $hostData -Force | ForEach-Object {
                Copy-Item -LiteralPath $_.FullName -Destination $pyDataDest -Recurse -Force -ErrorAction Stop
            }
        } else {
            Write-Warning "未找到 $hostData，跳过 ai-python/data。"
        }
    }
    $manifest.artifacts += [ordered]@{ type = 'ai-python-data'; path = 'ai-python-data' }

    # ------------------------------------------------------------------
    # 4. spool
    # ------------------------------------------------------------------
    Write-Step '4/6 spool（.run/harness-spool）...'
    $spoolSrc = Join-Path (Join-Path $RepoRoot '.run') 'harness-spool'
    $spoolDest = Join-Path $OutDir 'harness-spool'
    if (Test-Path $spoolSrc) {
        Copy-Item -Path $spoolSrc -Destination $spoolDest -Recurse -Force
        $manifest.artifacts += [ordered]@{ type = 'spool'; path = 'harness-spool' }
    } else {
        Write-Warning "未找到 $spoolSrc，跳过 spool。"
    }

    # ------------------------------------------------------------------
    # 5. uploads（可选）
    # ------------------------------------------------------------------
    if (-not $SkipUploads) {
        Write-Step '5/6 uploads（.run/verbot-uploads）...'
        $uploadSrc = Join-Path (Join-Path $RepoRoot '.run') 'verbot-uploads'
        if (Test-Path $uploadSrc) {
            Copy-Item -Path $uploadSrc -Destination (Join-Path $OutDir 'verbot-uploads') -Recurse -Force
            $manifest.artifacts += [ordered]@{ type = 'uploads'; path = 'verbot-uploads' }
        } else {
            Write-Warning "未找到 $uploadSrc，跳过 uploads。"
        }
    }

    # ------------------------------------------------------------------
    # 6. output（可选）
    # ------------------------------------------------------------------
    if ($IncludeOutput) {
        Write-Step '6/6 output/（-IncludeOutput）...'
        $outputSrc = Join-Path $RepoRoot 'output'
        if (Test-Path $outputSrc) {
            Copy-Item -Path $outputSrc -Destination (Join-Path $OutDir 'output') -Recurse -Force
            $manifest.artifacts += [ordered]@{ type = 'output'; path = 'output' }
        } else {
            Write-Warning "未找到 $outputSrc，跳过 output。"
        }
    } else {
        Write-Step '6/6 output/ 未备份（需要时加 -IncludeOutput）'
    }

    # ------------------------------------------------------------------
    # manifest（逐文件 sha256，便于恢复前校验）
    # ------------------------------------------------------------------
    Write-Step '生成 manifest.json（逐文件 sha256）...'
    $files = Get-ChildItem -Path $OutDir -Recurse -File | Where-Object { $_.Name -ne 'manifest.json' }
    $fileEntries = foreach ($f in $files) {
        $rel = $f.FullName.Substring($OutDir.Length).TrimStart('\', '/')
        [ordered]@{
            path   = ($rel -replace '\\', '/')
            size   = $f.Length
            sha256 = (Get-FileHash -Algorithm SHA256 -Path $f.FullName).Hash.ToLower()
        }
    }
    $manifest.files = @($fileEntries)
    $manifest.status = 'ok'
    $manifestText = $manifest | ConvertTo-Json -Depth 8
    [System.IO.File]::WriteAllText(
        (Join-Path $OutDir 'manifest.json'),
        $manifestText,
        [System.Text.UTF8Encoding]::new($false)
    )

    $totalMB = [math]::Round((($files | Measure-Object -Property Length -Sum).Sum / 1MB), 2)
    Write-Step "完成：$OutDir（$($files.Count) 个文件，约 $totalMB MB）"
    exit 0
}
catch {
    Write-Host "[backup] 失败：$($_.Exception.Message)" -ForegroundColor Red
    $manifest.status = 'failed'
    $manifest.error = "$($_.Exception.Message)"
    try {
        [System.IO.File]::WriteAllText(
            (Join-Path $OutDir 'manifest.json'),
            ($manifest | ConvertTo-Json -Depth 8),
            [System.Text.UTF8Encoding]::new($false)
        )
    } catch {
        Write-Warning "manifest 写入失败（忽略）：$($_.Exception.Message)"
    }
    exit 1
}