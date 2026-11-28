<#
.SYNOPSIS
    R-06 数据库迁移最小门禁（只读检查，不连接 MySQL、不执行任何 SQL）。

.DESCRIPTION
    校验 database/migrations/*.sql：
      1. 文件名日期前缀单调不减（yyyy-MM-dd，同名多文件按文件名排序）；
      2. 2026-11-22 及之后的新迁移必须提供成对的 <name>_rollback.sql；
         更早的历史迁移缺少回滚文件时只 WARN（legacy 债务，不阻断 CI）；
      3. 每个 *_rollback.sql 必须有对应的基础迁移，且日期前缀一致；
      4. database 根目录只允许 schema.sql 与 seed*.sql（.gitkeep/子目录忽略）。

    退出码：0 = 通过（允许 WARN）；1 = 存在 FAIL。
    本脚本不读取 .env、不连接数据库。

.PARAMETER MigrationsDir
    迁移目录，默认 <repo>/database/migrations。

.PARAMETER DatabaseRoot
    database 根目录，默认 <repo>/database。

.PARAMETER LegacyCutoff
    历史迁移宽限截止日（含当日之前只 WARN），默认 2026-11-22。
#>
[CmdletBinding()]
param(
    [string]$MigrationsDir,
    [string]$DatabaseRoot,
    [string]$LegacyCutoff = '2026-11-22'
)

$ErrorActionPreference = 'Continue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

$RepoRoot = Split-Path -Parent $PSScriptRoot
if (-not $MigrationsDir) { $MigrationsDir = Join-Path (Join-Path $RepoRoot 'database') 'migrations' }
if (-not $DatabaseRoot) { $DatabaseRoot = Join-Path $RepoRoot 'database' }

$script:FailCount = 0
$script:WarnCount = 0
$script:OkCount = 0

function Add-Ok([string]$Message) {
    Write-Host ("[OK]   " + $Message)
    $script:OkCount++
}

function Add-Warn([string]$Message) {
    Write-Host ("[WARN] " + $Message)
    $script:WarnCount++
}

function Add-Fail([string]$Message) {
    Write-Host ("[FAIL] " + $Message)
    $script:FailCount++
}

function Parse-DatePrefix([string]$Text) {
    [datetime]$parsed = [datetime]::MinValue
    $ok = [datetime]::TryParseExact(
        $Text,
        'yyyy-MM-dd',
        [System.Globalization.CultureInfo]::InvariantCulture,
        [System.Globalization.DateTimeStyles]::None,
        [ref]$parsed
    )
    if ($ok) { return $parsed }
    return $null
}

Write-Host "=== 迁移检查 ==="
Write-Host ("repo       = " + $RepoRoot)
Write-Host ("migrations = " + $MigrationsDir)
Write-Host ("database   = " + $DatabaseRoot)

if (-not (Test-Path -LiteralPath $MigrationsDir -PathType Container)) {
    Add-Fail ("迁移目录不存在: " + $MigrationsDir)
    Write-Host ("结果: FAIL={0} WARN={1}" -f $script:FailCount, $script:WarnCount)
    exit 1
}

# ---------------------------------------------------------------------------
# 1) database 根目录：只允许 schema.sql / seed*.sql
# ---------------------------------------------------------------------------
if (-not (Test-Path -LiteralPath $DatabaseRoot -PathType Container)) {
    Add-Fail ("database 根目录不存在: " + $DatabaseRoot)
} else {
    $rootFailBefore = $script:FailCount
    if (-not (Test-Path -LiteralPath (Join-Path $DatabaseRoot 'schema.sql') -PathType Leaf)) {
        Add-Fail "database/schema.sql 缺失"
    }
    $rootSql = Get-ChildItem -LiteralPath $DatabaseRoot -File -Filter '*.sql' | Sort-Object Name
    foreach ($file in $rootSql) {
        if ($file.Name -eq 'schema.sql') { continue }
        if ($file.Name -match '^seed(-[A-Za-z0-9_.-]+)?\.sql$') { continue }
        Add-Fail ("database 根目录出现非 schema/seed SQL 文件: " + $file.Name)
    }
    if ($script:FailCount -eq $rootFailBefore) {
        Add-Ok "database 根目录仅含 schema.sql / seed*.sql"
    }
}

# ---------------------------------------------------------------------------
# 2) 迁移文件名与日期单调性
# ---------------------------------------------------------------------------
$nameRegex = '^(\d{4}-\d{2}-\d{2})_([A-Za-z0-9][A-Za-z0-9_.-]*)\.sql$'
$migrationFiles = Get-ChildItem -LiteralPath $MigrationsDir -File -Filter '*.sql' | Sort-Object Name
if ($migrationFiles.Count -eq 0) {
    Add-Fail "迁移目录为空"
}

$cutoff = Parse-DatePrefix $LegacyCutoff
if ($null -eq $cutoff) {
    Add-Fail ("LegacyCutoff 格式非法（要求 yyyy-MM-dd）: " + $LegacyCutoff)
    exit 1
}

$baseEntries = @{}
$baseCount = 0
$rollbackCount = 0
$previousDate = $null
$previousName = ''

foreach ($file in $migrationFiles) {
    if ($file.Name -notmatch $nameRegex) {
        Add-Fail ("文件名不符合 yyyy-MM-dd_<name>.sql: " + $file.Name)
        continue
    }
    $dateText = $Matches[1]
    $dateValue = Parse-DatePrefix $dateText
    if ($null -eq $dateValue) {
        Add-Fail ("文件名日期非法: " + $file.Name)
        continue
    }

    if ($null -ne $previousDate -and $dateValue -lt $previousDate) {
        Add-Fail ("迁移日期回退: {0} 在 {1} 之后" -f $file.Name, $previousName)
    }
    $previousDate = $dateValue
    $previousName = $file.Name

    $stem = $file.Name -replace '\.sql$', ''
    if ($stem -match '_rollback$') {
        $rollbackCount++
        $baseStem = $stem -replace '_rollback$', ''
        $baseName = $baseStem + '.sql'
        if (-not $baseEntries.ContainsKey($baseName)) {
            Add-Fail ("孤立回滚文件（找不到基础迁移 " + $baseName + "）: " + $file.Name)
        }
    } else {
        $baseCount++
        $baseEntries[$file.Name] = @{
            Name = $file.Name
            Stem = $stem
            Date = $dateValue
            FullName = $file.FullName
        }
    }
}

# ---------------------------------------------------------------------------
# 3) 基础迁移 -> 回滚文件成对检查
# ---------------------------------------------------------------------------
foreach ($entry in ($baseEntries.Values | Sort-Object { $_.Name })) {
    $rollbackName = $entry.Stem + '_rollback.sql'
    $rollbackPath = Join-Path $MigrationsDir $rollbackName
    $isLegacy = $entry.Date -lt $cutoff

    if (Test-Path -LiteralPath $rollbackPath -PathType Leaf) {
        Add-Ok ("成对回滚: " + $entry.Name + " <-> " + $rollbackName)
        continue
    }

    # 兼容历史迁移：文件末尾用注释给出回滚语句
    $content = Get-Content -LiteralPath $entry.FullName -Raw -Encoding UTF8
    $hasInlineRollback = $false
    if ($null -ne $content) {
        $hasInlineRollback = $content -match '(?im)^\s*--[^\r\n]*(回滚|rollback)'
    }

    if ($isLegacy) {
        if ($hasInlineRollback) {
            Add-Warn ("legacy 迁移仅有文件内回滚注释（建议补 " + $rollbackName + "）: " + $entry.Name)
        } else {
            Add-Warn ("legacy 迁移无回滚（历史债务，不阻断 CI）: " + $entry.Name)
        }
    } elseif ($hasInlineRollback) {
        Add-Fail ("新迁移必须提供独立回滚文件 " + $rollbackName + "（文件内注释不算成对）: " + $entry.Name)
    } else {
        Add-Fail ("新迁移缺少成对回滚文件 " + $rollbackName + ": " + $entry.Name)
    }
}

Write-Host ""
Write-Host ("迁移文件: 共 {0} 个（基础 {1} / 回滚 {2}）；legacy 宽限截止 {3}" -f $migrationFiles.Count, $baseCount, $rollbackCount, $LegacyCutoff)
Write-Host ("结果: FAIL={0} WARN={1}" -f $script:FailCount, $script:WarnCount)

if ($script:FailCount -gt 0) { exit 1 }
exit 0