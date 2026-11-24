<#
.SYNOPSIS
    引导/升级 RealDb 测试专用库 verbot_test（V2-A5，test-only）。

.DESCRIPTION
    只操作测试库：默认 verbot_test，库名必须以 _test 结尾；verbot 等任何非测试库
    一律拒绝。脚本不会连接、清空或修改 dev 库 verbot。

    行为：
      1. 创建测试库（若不存在，utf8mb4/utf8mb4_unicode_ci）；
      2. 空库（或显式 -Reset）时执行 database/schema.sql；非空时跳过 schema，
         只补未登记迁移，重复执行幂等；
      3. 按文件名顺序执行 database/migrations/*.sql，跳过 *_rollback.sql；
         已登记在 schema_migrations 的文件不重复执行；
      4. 迁移里的 `USE verbot;` / `CREATE DATABASE ... verbot` 会被改写到测试库，
         并在执行前做二次扫描，发现任何指向非测试库的 USE 立即中止；
      5. MySQL 口令只从环境变量 VERBOT_TEST_MYSQL_PASSWORD / MYSQL_PASSWORD 读取；
         两者都未设置时（Docker 模式）从容器自身的 MYSQL_ROOT_PASSWORD 读取，
         不写入任何文件、不打印。

    密码不会出现在输出里；本脚本只打印库名/版本/表数/迁移清单。

.PARAMETER Database
    测试库名，默认 verbot_test。必须等于 verbot_test 或以 _test 结尾。

.PARAMETER Reset
    删除并重建测试库中的业务表（重跑 schema.sql）。仅影响测试库。

.PARAMETER MysqlContainer
    Docker 容器名，默认 verbot-mysql（宿主机 3307 → 容器 3306）。

.PARAMETER MysqlExe
    可选：本机 mysql.exe 路径。不传则优先使用 Docker 容器；两者都没有则报错。

.EXAMPLE
    $env:MYSQL_PASSWORD = '***'
    .\scripts\test-db-init.ps1
    .\scripts\test-db-init.ps1 -Reset
#>
[CmdletBinding()]
param(
    [string]$Database = 'verbot_test',

    [switch]$Reset,

    [string]$MysqlContainer = 'verbot-mysql',

    [string]$MysqlExe
)

$ErrorActionPreference = 'Stop'

if ($Database -eq 'verbot' -or -not $Database.ToLower().EndsWith('_test')) {
    throw "[guard] 拒绝操作非测试库 '$Database'：只允许 verbot_test 或以 _test 结尾的库。"
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
$SchemaFile = Join-Path $RepoRoot 'database/schema.sql'
$MigrationsDir = Join-Path $RepoRoot 'database/migrations'
$TempSql = Join-Path ([System.IO.Path]::GetTempPath()) "verbot_test_init_$PID.sql"
$RemoteSql = '/tmp/verbot_test_init.sql'

# MySQL 8 对一次性 DDL（ADD COLUMN / ADD INDEX 等）重复执行会报「对象已存在」；
# 这些错误按「已对齐」处理，其余 ERROR 一律中止。
$DuplicateObjectCodes = @('1050', '1060', '1061', '1062', '1091', '1826', '3822')

function Write-Head([string]$Text) {
    Write-Host ''
    Write-Host "=== $Text ===" -ForegroundColor Cyan
}

function Resolve-Password {
    $fromEnv = if ($env:VERBOT_TEST_MYSQL_PASSWORD) {
        $env:VERBOT_TEST_MYSQL_PASSWORD
    }
    elseif ($env:MYSQL_PASSWORD) {
        $env:MYSQL_PASSWORD
    }
    else {
        ''
    }
    if ($fromEnv) {
        return $fromEnv
    }
    if ($script:UseDocker) {
        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            $secret = & docker exec $MysqlContainer printenv MYSQL_ROOT_PASSWORD 2>$null
            $code = $LASTEXITCODE
        }
        finally {
            $ErrorActionPreference = $prev
        }
        if ($code -eq 0 -and $secret) {
            return ([string]$secret).Trim()
        }
    }
    throw '缺少 MySQL 口令：请设置 VERBOT_TEST_MYSQL_PASSWORD 或 MYSQL_PASSWORD 环境变量（脚本不回显口令）。'
}

function Invoke-Mysql {
    param(
        [string]$Sql,
        [switch]$Force
    )
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        if ($script:UseDocker) {
            $cmdArgs = @('exec', '--env', "MYSQL_PWD=$MysqlPassword", $MysqlContainer,
                'mysql', '-uroot', '--default-character-set=utf8mb4',
                '--skip-column-names', '--batch')
            if ($Force) { $cmdArgs += '--force' }
            $cmdArgs += @('-e', $Sql)
            $out = & docker @cmdArgs 2>&1
        }
        else {
            $prevPwd = $env:MYSQL_PWD
            $env:MYSQL_PWD = $MysqlPassword
            try {
                $cmdArgs = @("--host=$script:LocalHost", "--port=$script:LocalPort",
                    '-uroot', '--default-character-set=utf8mb4',
                    '--skip-column-names', '--batch')
                if ($Force) { $cmdArgs += '--force' }
                $cmdArgs += @('-e', $Sql)
                $out = & $script:MysqlClient @cmdArgs 2>&1
            }
            finally {
                $env:MYSQL_PWD = $prevPwd
            }
        }
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
    }
    $lines = @($out | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { [string]$_ }
        })
    return [pscustomobject]@{ Code = $code; Lines = $lines }
}

function Invoke-SqlOrThrow {
    param([string]$Sql)
    $result = Invoke-Mysql -Sql $Sql
    if ($result.Code -ne 0) {
        throw ("MySQL 执行失败：" + (($result.Lines | Select-Object -Last 3) -join ' / '))
    }
    return $result.Lines
}

function Convert-SqlForTestDb {
    param([string]$Path)

    $text = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)

    # schema.sql 自带 CREATE DATABASE/USE verbot；迁移里也有 USE verbot。
    # 在执行前统一改写为测试库，随后再做一次严格扫描兜底。
    $escapedDb = $Database.Replace('`', '``')
    $text = [regex]::Replace($text,
        '(?im)^\s*CREATE\s+DATABASE\s+IF\s+NOT\s+EXISTS\s+`?verbot`?',
        ('CREATE DATABASE IF NOT EXISTS `{0}`' -f $escapedDb))
    $text = [regex]::Replace($text,
        '(?im)^\s*USE\s+`?verbot`?\s*;',
        ('USE `{0}`;' -f $escapedDb))

    foreach ($match in [regex]::Matches($text, '(?im)^\s*USE\s+([^;\s]+)\s*;')) {
        $used = $match.Groups[1].Value.Trim('`')
        if ($used -ne $Database) {
            throw "[guard] $Path 含指向非测试库的语句 USE $used;，拒绝执行。"
        }
    }
    if ([regex]::IsMatch($text, '(?im)^\s*DROP\s+DATABASE\b')) {
        throw "[guard] $Path 含 DROP DATABASE，拒绝执行。"
    }
    return $text
}

function Invoke-SqlFile {
    param(
        [string]$Path,
        [switch]$Force
    )
    $sqlText = Convert-SqlForTestDb -Path $Path
    [System.IO.File]::WriteAllText($TempSql, $sqlText, (New-Object System.Text.UTF8Encoding($false)))
    try {
        if ($script:UseDocker) {
            $prev = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            try {
                & docker cp $TempSql "${MysqlContainer}:$RemoteSql" 2>&1 | Out-Null
                if ($LASTEXITCODE -ne 0) {
                    throw "无法把 $Path 复制到容器 $MysqlContainer。"
                }
                $cmdArgs = @('exec', '--env', "MYSQL_PWD=$MysqlPassword", $MysqlContainer,
                    'sh', '-c',
                    "mysql -uroot --default-character-set=utf8mb4" +
                    $(if ($Force) { ' --force' } else { '' }) +
                    " --skip-column-names --batch $Database < $RemoteSql")
                $out = & docker @cmdArgs 2>&1
                $code = $LASTEXITCODE
                & docker exec $MysqlContainer rm -f $RemoteSql 2>&1 | Out-Null
            }
            finally {
                $ErrorActionPreference = $prev
            }
        }
        else {
            $prevPwd = $env:MYSQL_PWD
            $env:MYSQL_PWD = $MysqlPassword
            try {
                $cmdArgs = @("--host=$script:LocalHost", "--port=$script:LocalPort",
                    '-uroot', '--default-character-set=utf8mb4', '--skip-column-names', '--batch')
                if ($Force) { $cmdArgs += '--force' }
                $cmdArgs += $Database
                $out = Get-Content -LiteralPath $TempSql -Raw -Encoding UTF8 |
                    & $script:MysqlClient @cmdArgs 2>&1
                $code = $LASTEXITCODE
            }
            finally {
                $env:MYSQL_PWD = $prevPwd
            }
        }
    }
    finally {
        Remove-Item -LiteralPath $TempSql -Force -ErrorAction SilentlyContinue
    }

    $lines = @($out | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { [string]$_ }
        })
    return [pscustomobject]@{ Code = $code; Lines = $lines }
}

# ------------------------------------------------------------------
# 选择 MySQL 客户端（Docker 优先）
# ------------------------------------------------------------------
$script:UseDocker = $false
$script:MysqlClient = $null
$script:LocalHost = if ($env:VERBOT_TEST_MYSQL_HOST) { $env:VERBOT_TEST_MYSQL_HOST } elseif ($env:MYSQL_HOST) { $env:MYSQL_HOST } else { '127.0.0.1' }
$script:LocalPort = if ($env:VERBOT_TEST_MYSQL_PORT) { $env:VERBOT_TEST_MYSQL_PORT } elseif ($env:MYSQL_PORT) { $env:MYSQL_PORT } else { '3307' }

if (-not $MysqlExe) {
    if (Get-Command docker -ErrorAction SilentlyContinue) {
        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            $running = & docker inspect -f '{{.State.Running}}' $MysqlContainer 2>$null
            $code = $LASTEXITCODE
        }
        finally { $ErrorActionPreference = $prev }
        if ($code -eq 0 -and ([string]$running).Trim() -eq 'true') {
            $script:UseDocker = $true
        }
    }
    if (-not $script:UseDocker) {
        $candidate = Get-Command mysql.exe -ErrorAction SilentlyContinue
        if ($candidate) { $MysqlExe = $candidate.Source }
    }
}
elseif (Test-Path $MysqlExe) {
    $script:MysqlClient = $MysqlExe
}

if ($script:UseDocker) {
    Write-Host "[客户端] docker exec $MysqlContainer" -ForegroundColor DarkGray
}
elseif ($MysqlExe) {
    $script:MysqlClient = $MysqlExe
    Write-Host "[客户端] $MysqlExe ($script:LocalHost`:$script:LocalPort)" -ForegroundColor DarkGray
}
else {
    throw '未找到 MySQL 客户端：Docker 容器不可用且 PATH 中没有 mysql.exe。'
}

$MysqlPassword = Resolve-Password
if (-not $MysqlPassword) {
    throw '未读取到 MySQL 口令（不打印口令，请检查环境变量/容器）。'
}

Write-Head '测试库引导（仅 verbot_test；不触碰 dev 库 verbot）'
Write-Host "[目标] $Database（guard 已通过）" -ForegroundColor Green

# 1) 创建测试库
$result = Invoke-Mysql -Sql ("CREATE DATABASE IF NOT EXISTS ``$Database``" +
    ' DEFAULT CHARACTER SET utf8mb4 DEFAULT COLLATE utf8mb4_unicode_ci;')
if ($result.Code -ne 0) {
    throw ('创建测试库失败：' + (($result.Lines | Select-Object -Last 3) -join ' / '))
}
Write-Host "[1/3] 测试库已存在/已创建" -ForegroundColor Green

# 2) schema.sql（空库或 -Reset 时执行）
$usersTable = (Invoke-SqlOrThrow -Sql "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = '$Database' AND table_name = 'users';") |
    Select-Object -Last 1
$schemaReady = ($usersTable -and ([string]$usersTable).Trim() -ne '0')

if ($Reset -or -not $schemaReady) {
    if ($Reset) {
        Write-Host '[2/3] -Reset：重跑 schema.sql（DROP + CREATE，仅测试库）' -ForegroundColor Yellow
    }
    else {
        Write-Host '[2/3] 空库：执行 database/schema.sql' -ForegroundColor Yellow
    }
    $fileResult = Invoke-SqlFile -Path $SchemaFile
    $text = ($fileResult.Lines -join "`n")
    if ($fileResult.Code -ne 0 -or $text -match 'ERROR \d+') {
        throw ('schema.sql 执行失败：' + (($fileResult.Lines | Where-Object { $_ -match 'ERROR' } | Select-Object -First 5) -join ' / '))
    }
    Invoke-SqlOrThrow -Sql ("CREATE TABLE IF NOT EXISTS ``$Database``.schema_migrations" +
        ' (filename VARCHAR(255) NOT NULL, applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,' +
        ' skipped_object_errors INT NOT NULL DEFAULT 0, PRIMARY KEY (filename))' +
        ' ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;') | Out-Null
    Invoke-SqlOrThrow -Sql ("DELETE FROM ``$Database``.schema_migrations;") | Out-Null
    Write-Host '      schema.sql 已应用，迁移登记已重置' -ForegroundColor Green
}
else {
    Write-Host '[2/3] 测试库已有 schema，跳过 schema.sql（需要重建请加 -Reset）' -ForegroundColor Green
    Invoke-SqlOrThrow -Sql ("CREATE TABLE IF NOT EXISTS ``$Database``.schema_migrations" +
        ' (filename VARCHAR(255) NOT NULL, applied_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,' +
        ' skipped_object_errors INT NOT NULL DEFAULT 0, PRIMARY KEY (filename))' +
        ' ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;') | Out-Null
}

# 3) 迁移（文件名序；跳过 _rollback.sql；登记幂等）
$files = @(Get-ChildItem -Path $MigrationsDir -Filter '*.sql' |
    Where-Object { $_.Name -notmatch '_rollback\.sql$' } | Sort-Object Name)
$applied = @(Invoke-SqlOrThrow -Sql "SELECT filename FROM ``$Database``.schema_migrations;")
$pending = @($files | Where-Object { $applied -notcontains $_.Name })

if ($pending.Count -eq 0) {
    Write-Host ("[3/3] 全部 {0} 个迁移均已应用" -f $files.Count) -ForegroundColor Green
}
else {
    Write-Host ("[3/3] 待应用 {0} / 共 {1} 个迁移" -f $pending.Count, $files.Count) -ForegroundColor DarkGray
    foreach ($file in $pending) {
        $fileResult = Invoke-SqlFile -Path $file.FullName -Force
        $text = ($fileResult.Lines -join "`n")
        $codes = @([regex]::Matches($text, 'ERROR (\d+)') | ForEach-Object { $_.Groups[1].Value })
        $fatal = @($codes | Where-Object { $DuplicateObjectCodes -notcontains $_ })
        if ($fileResult.Code -ne 0 -and $fatal.Count -eq 0) {
            # mysql --force 在「仅对象已存在」时退出码可能非 0；无致命错误按已对齐处理。
            $fatal = @()
        }
        if ($fatal.Count -gt 0) {
            throw ("迁移失败 {0}：{1}" -f $file.Name,
                (($fileResult.Lines | Where-Object { $_ -match 'ERROR' } | Select-Object -First 5) -join ' / '))
        }
        Invoke-SqlOrThrow -Sql ("INSERT INTO ``$Database``.schema_migrations (filename, skipped_object_errors)" +
            " VALUES ('$($file.Name)', $($codes.Count));") | Out-Null
        if ($codes.Count -eq 0) {
            Write-Host ("      [已应用] " + $file.Name) -ForegroundColor Green
        }
        else {
            Write-Host ("      [已对齐] " + $file.Name + "（$($codes.Count) 条对象已存在）") -ForegroundColor Yellow
        }
    }
}

# 4) 汇报（不含口令）
$version = (Invoke-SqlOrThrow -Sql 'SELECT VERSION();') | Select-Object -Last 1
$tableCount = (Invoke-SqlOrThrow -Sql "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = '$Database';") | Select-Object -Last 1
$businessCount = (Invoke-SqlOrThrow -Sql "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = '$Database' AND table_name <> 'schema_migrations';") | Select-Object -Last 1
$migrationCount = (Invoke-SqlOrThrow -Sql "SELECT COUNT(*) FROM ``$Database``.schema_migrations;") | Select-Object -Last 1

Write-Head '引导完成'
Write-Host "[实际库名] $Database"
Write-Host "[MySQL 版本] $([string]$version)"
Write-Host "[表数量] $([string]$tableCount)（业务表 $([string]$businessCount)，另含 schema_migrations）"
Write-Host "[已登记迁移] $([string]$migrationCount) / $($files.Count)"
Write-Host '[dev 库] 未被本脚本连接/修改（仅测试库 DDL）' -ForegroundColor Green

if (-not $script:UseDocker) {
    Write-Host '[提示] 本机客户端模式请确认连接的是测试实例，而不是 3307 的 dev 容器。' -ForegroundColor DarkYellow
}