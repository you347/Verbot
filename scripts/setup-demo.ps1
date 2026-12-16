<#
.SYNOPSIS
    将演示 Agent「百炼助手」的 workspace_path 改写为本机仓库内 demo-workspace/ 的绝对路径。

.DESCRIPTION
    演示数据（用户 / API Key / Agent「百炼助手」/ 工具绑定 / user_settings）
    已从 database/seed.sql 拆到 database/demo/seed-demo.sql，默认不随安装包导入。
    本脚本先导入 database/demo/seed-demo.sql，再把演示 Agent 的 workspace_path
    UPDATE 为【仓库内 demo-workspace/ 的真实绝对路径】（正斜杠形态），
    使其通过安全沙箱的 must_exist 校验，同时仍然不硬编码任何个人路径。

    同时把 user_settings.workspace_paths 更新为同一路径。

    幂等：可反复执行；只按用户名 demo 定位，不触碰其他用户的数据。

.PARAMETER User
    MySQL 用户名，默认 root。

.PARAMETER Password
    MySQL 密码。不传则读环境变量 MYSQL_PASSWORD，再退化为交互式安全输入。

.PARAMETER Database
    库名，默认 verbot。

.PARAMETER Port
    MySQL 端口，默认 3307（Docker 映射）。本机原生 MySQL 用 -Port 3306。

.PARAMETER MysqlHost
    MySQL 主机，默认 127.0.0.1。

.PARAMETER MysqlExe
    mysql.exe 完整路径；不传则自动探测 PATH 与 C:\Program Files\MySQL\...。

.EXAMPLE
    .\scripts\setup-demo.ps1 -Password 123456

.NOTES
    在导入 database/seed.sql 之后执行（本脚本会自动导入 database/demo/seed-demo.sql）。
    密码通过 MYSQL_PWD 环境变量传递，不出现在命令行。
#>
[CmdletBinding()]
param(
    [string]$User = 'root',

    [string]$Password,

    [string]$Database = 'verbot',

    [int]$Port = 3307,

    [string]$MysqlHost = '127.0.0.1',

    [string]$MysqlExe
)

$ErrorActionPreference = 'Stop'

$RepoRoot    = Split-Path -Parent $PSScriptRoot
$DemoDir     = Join-Path $RepoRoot 'demo-workspace'
$DemoPathFwd = $DemoDir -replace '\\', '/'

function Write-Head($text) {
    Write-Host ''
    Write-Host "=== $text ===" -ForegroundColor Cyan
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
        Write-Host '[错误] 未找到 mysql.exe。请用 -MysqlExe 显式指定。' -ForegroundColor Red
        exit 1
    }
    return $pick
}

function Invoke-Mysql {
    param([string]$Sql, [switch]$Raw)
    $mysqlArgs = @('--default-character-set=utf8mb4', "--user=$User", "--host=$MysqlHost", "--port=$Port")
    if ($Raw) { $mysqlArgs += @('-N', '-B') } else { $mysqlArgs += @('-t') }
    $mysqlArgs += @('-e', $Sql)
    $env:MYSQL_PWD = $Password
    try {
        $out = & $Mysql @mysqlArgs 2>&1
        if ($LASTEXITCODE -ne 0) {
            throw ("SQL 执行失败（exit={0}）：{1}" -f $LASTEXITCODE, ($out -join ' '))
        }
        return $out
    }
    finally {
        Remove-Item Env:\MYSQL_PWD -ErrorAction SilentlyContinue
    }
}

Write-Head '第 1 步 / 前置检查'

if (-not (Test-Path -LiteralPath $DemoDir)) {
    Write-Host "[错误] 演示目录不存在：$DemoDir" -ForegroundColor Red
    Write-Host '        请确认仓库完整（demo-workspace/ 应随仓库一并检出）。' -ForegroundColor DarkGray
    exit 1
}
Write-Host "演示目录         : $DemoDir" -ForegroundColor DarkGray
Write-Host "写入值(正斜杠)   : $DemoPathFwd" -ForegroundColor DarkGray

$Mysql = Resolve-MysqlExe -Explicit $MysqlExe
Write-Host "mysql 客户端     : $Mysql" -ForegroundColor DarkGray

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

Write-Head '第 2 步 / 导入演示数据'

# 演示数据已从 seed.sql 拆出（发布安装包不再内置默认账号），开发/演示环境在此导入。
$DemoSeed = Join-Path $RepoRoot 'database\demo\seed-demo.sql'
if (-not (Test-Path -LiteralPath $DemoSeed)) {
    Write-Host "[错误] 演示数据脚本不存在：$DemoSeed" -ForegroundColor Red
    exit 1
}
$DemoSeedFwd = $DemoSeed -replace '\\', '/'
$env:MYSQL_PWD = $Password
try {
    $seedOut = & $Mysql --default-character-set=utf8mb4 "--user=$User" "--host=$MysqlHost" "--port=$Port" "--database=$Database" ('--execute=source "' + $DemoSeedFwd + '"') 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw ("演示数据导入失败（exit={0}）：{1}" -f $LASTEXITCODE, ($seedOut -join ' '))
    }
}
finally {
    Remove-Item Env:\MYSQL_PWD -ErrorAction SilentlyContinue
}
Write-Host '演示用户 / API Key / Agent / 工具绑定 / user_settings 已导入。' -ForegroundColor Green

Write-Head '第 3 步 / 改写演示 Agent 的 workspace_path'

$sqlAgent = "UPDATE ``$Database``.agent_configs SET workspace_path='$DemoPathFwd' " +
            "WHERE name='百炼助手' AND user_id=(SELECT id FROM ``$Database``.users WHERE username='demo');"
Invoke-Mysql -Sql $sqlAgent | Out-Null

$sqlSettings = "UPDATE ``$Database``.user_settings SET workspace_paths=JSON_ARRAY('$DemoPathFwd') " +
               "WHERE user_id=(SELECT id FROM ``$Database``.users WHERE username='demo');"
Invoke-Mysql -Sql $sqlSettings | Out-Null

Write-Head '第 4 步 / 回读校验'

$checkAgent = "SELECT name, workspace_path FROM ``$Database``.agent_configs " +
              "WHERE name='百炼助手' AND user_id=(SELECT id FROM ``$Database``.users WHERE username='demo');"
Invoke-Mysql -Sql $checkAgent | ForEach-Object { Write-Host "  $_" }

$checkSettings = "SELECT user_id, JSON_EXTRACT(workspace_paths,'$[0]') AS ws0 FROM ``$Database``.user_settings " +
                 "WHERE user_id=(SELECT id FROM ``$Database``.users WHERE username='demo');"
Invoke-Mysql -Sql $checkSettings | ForEach-Object { Write-Host "  $_" }

$nowPath = (Invoke-Mysql -Sql "SELECT workspace_path FROM ``$Database``.agent_configs WHERE name='百炼助手' AND user_id=(SELECT id FROM ``$Database``.users WHERE username='demo');" -Raw | Out-String).Trim()

Write-Head '结论'
if ($nowPath -eq $DemoPathFwd -and (Test-Path -LiteralPath $DemoDir)) {
    Write-Host "演示 Agent 的 workspace_path 已指向真实存在的目录：" -ForegroundColor Green
    Write-Host "  $nowPath" -ForegroundColor Green
    exit 0
}
else {
    Write-Host "改写结果与预期不符（实际='$nowPath'）。请检查是否已先导入 database/seed.sql。" -ForegroundColor Red
    exit 1
}