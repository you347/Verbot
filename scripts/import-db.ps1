<#
.SYNOPSIS
    将 database/schema.sql 与 database/seed.sql 导入本机 MySQL 8.0。

.DESCRIPTION
    ★ 本脚本只用于「本机原生安装的 MySQL」。当前项目的标准数据源是 Docker 容器
      verbot-mysql（宿主机 3307），首次初始化由 dev.ps1 start 完成，
      不需要也不应该运行本脚本（schema.sql 不带 IF NOT EXISTS，重复导入会报错）。

    本脚本做四件事：
      1. 探测 mysql 客户端与 -Port 端口（默认 3307）；
      2. 建库（可选先 DROP，用 -Drop 开关）；
      3. 依次 source schema.sql 与 seed.sql（保持 utf8mb4）；
      4. 跑一组校验查询并打印结论（表数 / 外键 / JSON 列 / skills 种子）。

    校验基线（2026-11-12 按 database/schema.sql + seed.sql 核对）：
      业务表 = 29（另有 dev.ps1 建的 schema_migrations）、外键 = 40、JSON 列 = 24、skills = 8（全部 is_active=1）

.PARAMETER User
    MySQL 用户名，默认 root。

.PARAMETER Password
    MySQL 密码。不传则交互式安全输入（推荐）。也可用环境变量 MYSQL_PASSWORD。

.PARAMETER Database
    库名，默认 verbot。

.PARAMETER Port
    MySQL 端口，默认 3307（Docker 映射）。本机原生 MySQL 用 -Port 3306。

.PARAMETER MysqlHost
    MySQL 主机，默认 127.0.0.1。

.PARAMETER MysqlExe
    mysql.exe 的完整路径。不传则自动探测 PATH 与
    C:\Program Files\MySQL\MySQL Server *\bin\mysql.exe。

.PARAMETER Drop
    导入前先 DROP DATABASE verbot 再重建（危险：本机该库数据全丢）。

.EXAMPLE
    .\scripts\import-db.ps1
    .\scripts\import-db.ps1 -Drop
    .\scripts\import-db.ps1 -User root -Password 123456

.NOTES
    脚本通过 MYSQL_PWD 环境变量传密码，避免 mysql 在命令行上打印
    "Using a password on the command line interface can be insecure" 警告，
    也避免密码出现在进程命令行里。仅适用于本机开发环境。
#>
[CmdletBinding()]
param(
    [string]$User = 'root',

    [string]$Password,

    [string]$Database = 'verbot',

    [int]$Port = 3307,

    [string]$MysqlHost = '127.0.0.1',

    [string]$MysqlExe,

    [switch]$Drop
)

$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot
$SchemaFile = Join-Path $RepoRoot 'database\schema.sql'
$SeedFile = Join-Path $RepoRoot 'database\seed.sql'

function Write-Head($text) {
    Write-Host ''
    Write-Host "=== $text ===" -ForegroundColor Cyan
}

function Test-Port {
    param([int]$Port, [string]$TargetHost = '127.0.0.1', [int]$TimeoutMs = 800)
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

function Resolve-MysqlExe {
    param([string]$Explicit)
    if ($Explicit) {
        if (Test-Path -LiteralPath $Explicit) { return (Resolve-Path -LiteralPath $Explicit).Path }
        Write-Host "[错误] 指定的 mysql.exe 不存在：$Explicit" -ForegroundColor Red
        exit 1
    }
    $found = @()
    $cmd = Get-Command mysql.exe -ErrorAction SilentlyContinue
    if ($cmd) { $found += $cmd.Source }
    $found += Get-ChildItem 'C:\Program Files\MySQL\MySQL Server *\bin\mysql.exe' -ErrorAction SilentlyContinue |
              Sort-Object FullName -Descending | Select-Object -ExpandProperty FullName
    $found += Get-ChildItem 'C:\Program Files (x86)\MySQL\MySQL Server *\bin\mysql.exe' -ErrorAction SilentlyContinue |
              Sort-Object FullName -Descending | Select-Object -ExpandProperty FullName
    $pick = $found | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
    if (-not $pick) {
        Write-Host '[错误] 未找到 mysql.exe。请用 -MysqlExe 显式指定，例如：' -ForegroundColor Red
        Write-Host '        -MysqlExe "C:\Program Files\MySQL\MySQL Server 8.0\bin\mysql.exe"' -ForegroundColor DarkGray
        exit 1
    }
    return $pick
}

function Invoke-Mysql {
    param([string]$Mysql, [string]$Sql)
    $env:MYSQL_PWD = $Password
    try {
        $out = & $Mysql '--default-character-set=utf8mb4' "--user=$User" "--host=$MysqlHost" "--port=$Port" '-t' '-e' $Sql 2>&1
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[错误] SQL 执行失败：" -ForegroundColor Red
            $out | ForEach-Object { Write-Host "        $_" -ForegroundColor Red }
            exit 1
        }
        return $out
    }
    finally {
        Remove-Item Env:\MYSQL_PWD -ErrorAction SilentlyContinue
    }
}

# ---------- 第 1 步：前置检查 ----------
Write-Head '第 1 步 / 前置检查'

foreach ($f in @($SchemaFile, $SeedFile)) {
    if (-not (Test-Path -LiteralPath $f)) {
        Write-Host "[错误] 找不到 $f" -ForegroundColor Red
        exit 1
    }
}
Write-Host "schema.sql : $SchemaFile" -ForegroundColor DarkGray
Write-Host "seed.sql   : $SeedFile" -ForegroundColor DarkGray

$mysql = Resolve-MysqlExe -Explicit $MysqlExe
Write-Host "mysql 客户端: $mysql" -ForegroundColor DarkGray

if (-not (Test-Port -Port $Port)) {
    Write-Host "[错误] $($MysqlHost):$($Port) 未监听：MySQL 服务未启动。" -ForegroundColor Red
    Write-Host '        Docker 方案请先执行：dev.ps1 start' -ForegroundColor DarkGray
    Write-Host '        原生 MySQL 请确认服务已启动，或用 -Port 指定实际端口。' -ForegroundColor DarkGray
    exit 1
}
$owner = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
         Select-Object -First 1 -ExpandProperty OwningProcess |
         ForEach-Object { (Get-Process -Id $_ -ErrorAction SilentlyContinue).ProcessName }
Write-Host "$($MysqlHost):$($Port) 已监听，占用进程 = $owner" -ForegroundColor Green

if (-not $Password) {
    if ($env:MYSQL_PASSWORD) {
        $Password = $env:MYSQL_PASSWORD
    }
    else {
        $sec = Read-Host -Prompt "请输入 MySQL 用户 [$User] 的密码" -AsSecureString
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
        try { $Password = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr) }
        finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
    }
}

Write-Head '连通性自检'
$ping = Invoke-Mysql -Mysql $mysql -Sql 'SELECT VERSION() AS mysql_version, CURRENT_USER() AS conn_user;'
$ping | ForEach-Object { Write-Host "  $_" }

# ---------- 第 2 步：建库 ----------
Write-Head '第 2 步 / 建库'

if ($Drop) {
    Write-Host "[警告] -Drop 已启用：即将删除库 $Database 及其全部数据。" -ForegroundColor Yellow
    $answer = Read-Host "确认请输入 yes"
    if ($answer -ne 'yes') {
        Write-Host '已取消。' -ForegroundColor DarkGray
        exit 0
    }
    Invoke-Mysql -Mysql $mysql -Sql "DROP DATABASE IF EXISTS ``$Database``;" | Out-Null
    Write-Host "已删除旧库 $Database。" -ForegroundColor Yellow
}

Invoke-Mysql -Mysql $mysql -Sql `
    "CREATE DATABASE IF NOT EXISTS ``$Database`` DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;" | Out-Null
Write-Host "库 $Database 已就绪（utf8mb4 / utf8mb4_unicode_ci）。" -ForegroundColor Green

# ---------- 第 3 步：导入 ----------
Write-Head '第 3 步 / 导入 schema 与 seed'

# schema.sql 自带 CREATE DATABASE / USE verbot，用 source 直接执行
$schemaPath = $SchemaFile.Replace('\', '/')
$seedPath = $SeedFile.Replace('\', '/')

Write-Host '正在执行 schema.sql ...' -ForegroundColor DarkGray
$out = Invoke-Mysql -Mysql $mysql -Sql "source $schemaPath"
$out | Where-Object { $_ -and $_ -notmatch '^\s*$' } | ForEach-Object { Write-Host "  $_" -ForegroundColor DarkGray }

Write-Host '正在执行 seed.sql ...' -ForegroundColor DarkGray
$out = Invoke-Mysql -Mysql $mysql -Sql "source $seedPath"
$out | Where-Object { $_ -and $_ -notmatch '^\s*$' } | ForEach-Object { Write-Host "  $_" -ForegroundColor DarkGray }

# ---------- 第 4 步：校验 ----------
Write-Head '第 4 步 / 校验'

$verifySql = @"
SELECT COUNT(*) AS table_count FROM information_schema.tables WHERE table_schema='$Database';
SELECT COUNT(*) AS fk_count FROM information_schema.table_constraints WHERE table_schema='$Database' AND constraint_type='FOREIGN KEY';
SELECT COUNT(*) AS json_cols FROM information_schema.columns WHERE table_schema='$Database' AND data_type='json';
SELECT COUNT(*) AS view_count FROM information_schema.views WHERE table_schema='$Database';
SELECT COUNT(*) AS trigger_count FROM information_schema.triggers WHERE trigger_schema='$Database';
SELECT COUNT(*) AS skill_rows FROM $Database.skills;
SELECT COUNT(*) AS user_rows FROM $Database.users;
SELECT skill_code, phase, is_active FROM $Database.skills ORDER BY skill_code;
SELECT table_name FROM information_schema.tables WHERE table_schema='$Database' ORDER BY table_name;
"@

$report = Invoke-Mysql -Mysql $mysql -Sql $verifySql
$report | ForEach-Object { Write-Host "  $_" }

Write-Host ''
Write-Host '基线参考（schema.sql / seed.sql）：业务表 29 / 外键 40 / JSON 列 24 / skills 8（P1/P2 全启用）' -ForegroundColor DarkGray
Write-Host '若表数与外键数与基线不符，请把上面的输出贴回给规划方核对。' -ForegroundColor DarkGray

Write-Head '完成'
Write-Host 'schema.sql 与 seed.sql 已导入本机 MySQL。' -ForegroundColor Green
Write-Host '下一步：在 ai-python/.env 中确认 MYSQL_HOST=127.0.0.1 / MYSQL_PORT=3307 / MYSQL_PASSWORD 与本机一致。' -ForegroundColor DarkGray