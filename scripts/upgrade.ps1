<#
.SYNOPSIS
    W8 一键升级 / 回滚（备份 → 迁移 → 镜像 → 健康冒烟）。

.DESCRIPTION
    前置：deploy/.env 已按 deploy/.env.example 配置；Docker daemon 可用；
    MySQL/Redis 由 scripts/docker-compose.yml 管理（默认 127.0.0.1:3307/6380）。

    升级顺序（默认）：备份 → db_migrate up → compose build → up -d → 健康/核对。
    回滚顺序（-Rollback）：db_migrate down（回到上一个 schema head）→ 用上一镜像 tag
    重新拉起（不 build）→ 健康/核对。

    状态文件 .run/upgrade/state.json 记录 current/previous 的 image_tag 与 schema_head；
    迁移登记表由 scripts/db_migrate.py 维护（checksum + 成对回滚）。

.PARAMETER ImageTag
    目标镜像 tag；升级默认取 `git rev-parse --short HEAD`，回滚默认取 state.previous。

.PARAMETER Rollback
    回滚到 state.previous（需要至少一次成功升级记录）。

.PARAMETER DryRun
    只打印计划（含 pending 迁移），不备份/不迁移/不改容器。

.PARAMETER SkipBackup / SkipMigrations / SkipBuild / SkipSmoke
    跳过对应步骤（谨慎使用；回滚不 build）。

.PARAMETER EnvFile / ComposeFile
    默认 deploy/.env 与 scripts/docker-compose.yml。

.EXAMPLE
    .\scripts\upgrade.ps1 -DryRun
    .\scripts\upgrade.ps1 -ImageTag 138792c
    .\scripts\upgrade.ps1 -Rollback
#>
[CmdletBinding()]
param(
    [string]$ImageTag,
    [switch]$Rollback,
    [switch]$DryRun,
    [switch]$SkipBackup,
    [switch]$SkipMigrations,
    [switch]$SkipBuild,
    [switch]$SkipSmoke,
    [string]$EnvFile,
    [string]$ComposeFile,
    [int]$HealthTimeoutSeconds = 180
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

$RepoRoot = Split-Path -Parent $PSScriptRoot
if (-not $EnvFile) { $EnvFile = Join-Path $RepoRoot 'deploy/.env' }
if (-not $ComposeFile) { $ComposeFile = Join-Path $RepoRoot 'scripts/docker-compose.yml' }
$StateDir = Join-Path $RepoRoot '.run/upgrade'
$StateFile = Join-Path $StateDir 'state.json'
$Manifest = Join-Path $RepoRoot 'deploy/version.json'
$MigrationsDir = Join-Path $RepoRoot 'database/migrations'
$PythonCmd = @('py', '-3.14')

function Write-Step([string]$Text) { Write-Host "==> $Text" -ForegroundColor Cyan }
function Write-Warn([string]$Text) { Write-Host "[WARN] $Text" -ForegroundColor Yellow }
function Assert-Exit([string]$What) {
    if ($LASTEXITCODE -ne 0) { throw ("{0} 退出码 {1}" -f $What, $LASTEXITCODE) }
}

function Import-DotEnv([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw ("缺少环境文件: {0} (参考 deploy/.env.example)" -f $Path)
    }
    foreach ($line in Get-Content -LiteralPath $Path -Encoding UTF8) {
        $trimmed = $line.Trim()
        if (-not $trimmed -or $trimmed.StartsWith('#')) { continue }
        $idx = $trimmed.IndexOf('=')
        if ($idx -le 0) { continue }
        $name = $trimmed.Substring(0, $idx).Trim()
        $value = $trimmed.Substring($idx + 1).Trim()
        if ($value.Length -ge 2 -and (
            ($value.StartsWith('"') -and $value.EndsWith('"')) -or
            ($value.StartsWith("'") -and $value.EndsWith("'")))) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        [Environment]::SetEnvironmentVariable($name, $value, 'Process')
    }
    if (-not $env:MYSQL_HOST) { $env:MYSQL_HOST = '127.0.0.1' }
    if (-not $env:MYSQL_PORT) { $env:MYSQL_PORT = if ($env:VERBOT_MYSQL_PORT) { $env:VERBOT_MYSQL_PORT } else { '3307' } }
    if (-not $env:MYSQL_USER) { $env:MYSQL_USER = 'root' }
    if (-not $env:VERBOT_HOST_WORKSPACE_ROOT) { $env:VERBOT_HOST_WORKSPACE_ROOT = Join-Path $RepoRoot '.run/verbot-workspace' }
    if (-not [IO.Path]::IsPathRooted($env:VERBOT_HOST_WORKSPACE_ROOT)) {
        $env:VERBOT_HOST_WORKSPACE_ROOT = Join-Path $RepoRoot ('scripts/' + $env:VERBOT_HOST_WORKSPACE_ROOT)
    }
    if (-not (Test-Path -LiteralPath $env:VERBOT_HOST_WORKSPACE_ROOT)) { New-Item -ItemType Directory -Path $env:VERBOT_HOST_WORKSPACE_ROOT -Force | Out-Null }
    $env:VERBOT_HOST_WORKSPACE_ROOT = (Resolve-Path -LiteralPath $env:VERBOT_HOST_WORKSPACE_ROOT).Path
    $env:VERBOT_HOST_WORKSPACE_ROOT_ABS = $env:VERBOT_HOST_WORKSPACE_ROOT
    if (-not $env:VERBOT_HOST_OUTPUT_DIR) { $env:VERBOT_HOST_OUTPUT_DIR = Join-Path $RepoRoot 'output' }
    if (-not [IO.Path]::IsPathRooted($env:VERBOT_HOST_OUTPUT_DIR)) {
        $env:VERBOT_HOST_OUTPUT_DIR = Join-Path $RepoRoot ('scripts/' + $env:VERBOT_HOST_OUTPUT_DIR)
    }
    if (-not (Test-Path -LiteralPath $env:VERBOT_HOST_OUTPUT_DIR)) { New-Item -ItemType Directory -Path $env:VERBOT_HOST_OUTPUT_DIR -Force | Out-Null }
    $env:VERBOT_HOST_OUTPUT_DIR = (Resolve-Path -LiteralPath $env:VERBOT_HOST_OUTPUT_DIR).Path
    $env:VERBOT_HOST_OUTPUT_DIR_ABS = $env:VERBOT_HOST_OUTPUT_DIR
}

function Invoke-Migrate([string[]]$Arguments) {
    $full = @('scripts/db_migrate.py') + $Arguments + @(
        '--migrations-dir', $MigrationsDir, '--manifest', $Manifest)
    Write-Host ("py -3.14 " + ($full -join ' '))
    & $PythonCmd[0] $PythonCmd[1] @full
    Assert-Exit 'db_migrate'
}

function Get-SchemaStatus() {
    $json = & $PythonCmd[0] $PythonCmd[1] 'scripts/db_migrate.py' 'status' '--json' `
        '--migrations-dir' $MigrationsDir '--manifest' $Manifest 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $json) { return $null }
    return (($json -join "`n") | ConvertFrom-Json)
}

function Read-State() {
    if (-not (Test-Path -LiteralPath $StateFile -PathType Leaf)) { return $null }
    try { return (Get-Content -LiteralPath $StateFile -Raw -Encoding UTF8 | ConvertFrom-Json) }
    catch { return $null }
}

function Write-State($State) {
    if ($DryRun) { return }
    if (-not (Test-Path -LiteralPath $StateDir -PathType Container)) {
        New-Item -ItemType Directory -Path $StateDir -Force | Out-Null
    }
    ($State | ConvertTo-Json -Depth 6) | Set-Content -LiteralPath $StateFile -Encoding UTF8
}

function Invoke-Compose([string[]]$Arguments) {
    $base = @('compose', '--env-file', $EnvFile, '-f', $ComposeFile, '--profile', 'app')
    $all = $base + $Arguments
    Write-Host ("docker " + ($all -join ' '))
    & docker @all
    Assert-Exit ('docker compose ' + ($Arguments -join ' '))
}

function Wait-Health([string]$Url, [string]$Name) {
    $deadline = (Get-Date).AddSeconds($HealthTimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 5
            if ($response.StatusCode -eq 200) {
                Write-Host ("[OK] {0} {1}" -f $Name, $Url) -ForegroundColor Green
                return
            }
        } catch { }
        Start-Sleep -Seconds 3
    }
    throw ("健康检查超时：{0} {1}" -f $Name, $Url)
}

function Wait-Tcp([string]$HostName, [int]$Port, [int]$TimeoutSeconds = 120) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        $client = New-Object System.Net.Sockets.TcpClient
        try {
            $async = $client.BeginConnect($HostName, $Port, $null, $null)
            if ($async.AsyncWaitHandle.WaitOne(1000, $false) -and $client.Connected) {
                $client.EndConnect($async)
                return
            }
        } catch { } finally { $client.Close() }
        Start-Sleep -Seconds 2
    }
    throw ("等待依赖端口超时：{0}:{1}" -f $HostName, $Port)
}

function Ensure-Dependencies() {
    Write-Step '确保 MySQL/Redis 就绪'
    Invoke-Compose @('up', '-d', 'mysql', 'redis')
    $deadline = (Get-Date).AddSeconds(180)
    while ((Get-Date) -lt $deadline) {
        $health = (& docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' verbot-mysql 2>$null)
        if ($health -eq 'healthy') { break }
        Start-Sleep -Seconds 3
    }
    if ($health -ne 'healthy') { throw 'MySQL 容器未在 180s 内 healthy' }
    # 容器 healthcheck 在 init 临时 server 阶段也可能通过；再用 TCP 真实 ping 等正式 server。
    $env:MYSQL_PWD = $env:MYSQL_PASSWORD
    $mysqlDeadline = (Get-Date).AddSeconds(180)
    $pingOk = $false
    while ((Get-Date) -lt $mysqlDeadline) {
        & docker exec -e MYSQL_PWD verbot-mysql `
            mysqladmin ping -h 127.0.0.1 -uroot --silent *> $null
        if ($LASTEXITCODE -eq 0) { $pingOk = $true; break }
        Start-Sleep -Seconds 2
    }
    Remove-Item Env:MYSQL_PWD -ErrorAction SilentlyContinue
    if (-not $pingOk) { throw 'MySQL TCP ping 未就绪（init/重启未完成）' }
    $redisPort = if ($env:VERBOT_REDIS_PORT) { [int]$env:VERBOT_REDIS_PORT } else { 6380 }
    Wait-Tcp '127.0.0.1' $redisPort 120
    Write-Host '[OK] mysql tcp-ready / redis port ready' -ForegroundColor Green
}

function Invoke-Smoke() {
    Write-Step '冒烟：健康 + 迁移一致性'
    $javaPort = if ($env:VERBOT_JAVA_PORT) { $env:VERBOT_JAVA_PORT } else { '8082' }
    $pythonPort = if ($env:VERBOT_PYTHON_PORT) { $env:VERBOT_PYTHON_PORT } else { '8000' }
    $frontendPort = if ($env:VERBOT_FRONTEND_PORT) { $env:VERBOT_FRONTEND_PORT } else { '5175' }
    Wait-Health "http://127.0.0.1:$javaPort/health" 'java'
    Wait-Health "http://127.0.0.1:$pythonPort/health" 'python'
    Wait-Health "http://127.0.0.1:$frontendPort/" 'frontend'
    Invoke-Migrate @('verify', '--require-no-pending')
    Write-Warn '任务级 golden smoke（登录→简单任务 done→WS）仍需按 deploy/README 手动执行'
}

function New-StateObject([string]$Tag, [string]$Head) {
    return [pscustomobject]@{ image_tag = $Tag; schema_head = $Head }
}

# ---------------------------------------------------------------------------
# 预检与计划
# ---------------------------------------------------------------------------
Write-Step ("W8 upgrade/rollback  repo={0}" -f $RepoRoot)
Import-DotEnv $EnvFile

$state = Read-State
$currentStatus = $null
try { $currentStatus = Get-SchemaStatus } catch { }

if ($Rollback) {
    if (-not $state -or -not $state.previous) {
        throw "没有可回滚的上一个版本（.run/upgrade/state.json 缺 previous）"
    }
    $targetTag = if ($ImageTag) { $ImageTag } else { $state.previous.image_tag }
    $targetHead = [string]$state.previous.schema_head
    $currentHead = [string]$state.current.schema_head
    Write-Step ("回滚计划：{0}/{1} -> {2}/{3}" -f
        $state.current.image_tag, $currentHead, $targetTag, $targetHead)
    if ($DryRun) {
        Write-Host ("[DRY] db_migrate down --to {0}" -f ($(if ($targetHead) { $targetHead } else { '<all>' })))
        if (-not $targetHead) { Write-Host '[DRY] 由于上一版本无迁移，down 将回滚全部登记迁移' }
        Write-Host ("[DRY] VERBOT_IMAGE_TAG={0} docker compose up -d" -f $targetTag)
        Write-Host '[DRY] 未执行任何变更'
        exit 0
    }
    Ensure-Dependencies
    if (-not $SkipMigrations) {
        Write-Step '回滚数据库迁移'
        if ($targetHead) {
            Invoke-Migrate @('down', '--to', $targetHead)
        } else {
            Invoke-Migrate @('down', '--all')
        }
    }
    Write-Step '拉起上一镜像 tag（不 build）'
    $env:VERBOT_IMAGE_TAG = $targetTag
    Invoke-Compose @('up', '-d')
    if (-not $SkipSmoke) { Invoke-Smoke }
    $newState = [pscustomobject]@{
        current = New-StateObject $targetTag $targetHead
        previous = $null
        updated_at = (Get-Date).ToString('o')
    }
    Write-State $newState
    Write-Step ("回滚完成：{0}" -f $targetTag)
    exit 0
}

if (-not $ImageTag) {
    $ImageTag = (git -C $RepoRoot rev-parse --short HEAD).Trim()
    Assert-Exit 'git rev-parse'
}
$currentTag = if ($state -and $state.current) { [string]$state.current.image_tag } else { '' }
$currentHead = if ($state -and $state.current) { [string]$state.current.schema_head } else {
    if ($currentStatus) { [string]$currentStatus.head } else { '' }
}
Write-Step ("升级计划：{0} -> {1}" -f ($(if ($currentTag) { $currentTag } else { '<unknown>' })), $ImageTag)
if ($currentStatus) {
    Write-Host ("schema head={0}  pending={1}" -f
        $currentStatus.head, ($currentStatus.pending -join ', '))
    if (-not $currentStatus.manifest_ok) {
        Write-Warn ("manifest 期望 {0}，当前 {1}（升级将补齐迁移）" -f
            $currentStatus.manifest_expected, $currentStatus.head)
    }
}
if ($DryRun) {
    if (-not $SkipBackup) { Write-Host '[DRY] 备份：scripts/backup.ps1' }
    if (-not $SkipMigrations) {
        $pending = if ($currentStatus) { @($currentStatus.pending) } else { @() }
        Write-Host ("[DRY] db_migrate up（pending {0} 个）" -f $pending.Count)
        foreach ($name in $pending) { Write-Host ("[DRY]   up {0}" -f $name) }
    }
    if (-not $SkipBuild) { Write-Host ("[DRY] VERBOT_IMAGE_TAG={0} docker compose build" -f $ImageTag) }
    Write-Host ("[DRY] VERBOT_IMAGE_TAG={0} docker compose up -d" -f $ImageTag)
    Write-Host '[DRY] 未执行任何变更'
    exit 0
}

# ---------------------------------------------------------------------------
# 升级
# ---------------------------------------------------------------------------
Ensure-Dependencies
if (-not $SkipBackup) {
    Write-Step '备份数据库/Redis/SQLite/spool'
    & (Join-Path $PSScriptRoot 'backup.ps1')
    Assert-Exit 'backup.ps1'
} else {
    Write-Warn '已跳过备份（-SkipBackup）；生产升级不建议'
}

if (-not $SkipMigrations) {
    Write-Step '应用数据库迁移（up）'
    Invoke-Migrate @('up')
} else {
    Write-Warn '已跳过迁移（-SkipMigrations）'
}

Write-Step '构建并拉起目标镜像'
$env:VERBOT_IMAGE_TAG = $ImageTag
if (-not $SkipBuild) { Invoke-Compose @('build') }
Invoke-Compose @('up', '-d')

if (-not $SkipSmoke) { Invoke-Smoke }

$newHead = ''
$after = Get-SchemaStatus
if ($after) { $newHead = [string]$after.head }
$previous = if ($state -and $state.current -and $state.current.image_tag) {
    $state.current
} else {
    $null
}
$newState = [pscustomobject]@{
    current = New-StateObject $ImageTag $newHead
    previous = $previous
    updated_at = (Get-Date).ToString('o')
}
Write-State $newState
Write-Step ("升级完成：{0}（schema {1}）" -f $ImageTag, $newHead)