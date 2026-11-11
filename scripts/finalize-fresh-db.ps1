<#
.SYNOPSIS
    全新数据库重建后的收尾：修正演示工作区路径 + 只读校验库基线。

.DESCRIPTION
    适用场景：重装系统 / 执行过 dev.ps1 reset 后，MySQL 数据卷为空，
    由 database/schema.sql + seed.sql 重新建库。seed.sql 里的 workspace_path
    是占位值 C:/Users/Public/VerbotDemo，必须改写为本机真实目录，否则
    演示 Agent 的文件工具会被安全沙箱的 must_exist 校验拒绝。

    与 scripts/setup-demo.ps1 的区别：
      后者已支持 -Port（默认 3307），但需要本机安装 mysql.exe；
      本脚本直接走 docker exec 使用容器内客户端，不需要本机装任何 MySQL 工具，
      适合刚重装系统、只装了 Docker Desktop 的机器。
      完整结构基线以 verify-db.ps1 为准（25 表 / 40 外键 / 22 JSON 列 = schema 16 + 迁移 6）。

    本脚本只改 demo 用户的 workspace_path / workspace_paths 两处，其余数据不动。
    SQL 全程纯 ASCII（不含中文 Agent 名），避免 PowerShell 代码页转码问题。

.EXAMPLE
    .\scripts\dev.ps1 start
    .\scripts\finalize-fresh-db.ps1

.NOTES
    完整重装说明见 doc/环境恢复-重装系统.md
#>
[CmdletBinding()]
param(
    [string]$MysqlPassword = 'verbot123',
    [string]$Container = 'verbot-mysql',
    [string]$Database = 'verbot'
)

$ErrorActionPreference = 'Stop'
$RepoRoot  = Split-Path -Parent $PSScriptRoot
$DemoDir   = Join-Path $RepoRoot 'demo-workspace'
$RemoteSql = "/tmp/verbot_finalize_$(Get-Date -Format yyyyMMddHHmmss).sql"
$LocalSql  = Join-Path $env:TEMP 'verbot_finalize_fresh_db.sql'

function Write-Head {
    param([string]$Text)
    Write-Host ''
    Write-Host "=== $Text ===" -ForegroundColor Cyan
}

function Invoke-Docker {
    param([string[]]$DockerArgs)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & docker @DockerArgs 2>&1
        $code = $LASTEXITCODE
    }
    finally { $ErrorActionPreference = $prev }
    $text = (($out | ForEach-Object {
        if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { [string]$_ }
    }) -join "`n").Trim()
    return @{ Code = $code; Text = $text }
}

Write-Head 'Verbot 全新数据库收尾'

# ---------- 1. 前置检查 ----------
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host '[错误] 未找到 docker 命令，请先安装并启动 Docker Desktop。' -ForegroundColor Red
    exit 1
}
$info = Invoke-Docker -DockerArgs @('info')
if ($info.Code -ne 0) {
    Write-Host '[错误] Docker 守护进程未运行，请打开 Docker Desktop 等待就绪。' -ForegroundColor Red
    exit 1
}
$state = Invoke-Docker -DockerArgs @('inspect', '-f', '{{.State.Running}}', $Container)
if ($state.Code -ne 0 -or $state.Text -ne 'true') {
    Write-Host "[错误] 容器 $Container 未运行。请先执行 .\scripts\dev.ps1 start 重建数据库。" -ForegroundColor Red
    exit 1
}
if (-not (Test-Path -LiteralPath $DemoDir)) {
    Write-Host "[错误] 演示目录不存在：$DemoDir" -ForegroundColor Red
    exit 1
}

$DemoPathFwd = $DemoDir -replace '\\', '/'
Write-Host "容器           : $Container" -ForegroundColor DarkGray
Write-Host "演示工作区     : $DemoPathFwd" -ForegroundColor DarkGray
Write-Host 'mysql 客户端   : 容器内（无需本机安装）' -ForegroundColor DarkGray

# ---------- 2. 改写演示工作区路径 ----------
# 纯 ASCII：按 demo 用户定位，避免把中文 Agent 名写进 SQL 触发编码问题。
$sql = @"
UPDATE $Database.agent_configs
   SET workspace_path = '$DemoPathFwd'
 WHERE user_id = (SELECT id FROM (SELECT id FROM $Database.users WHERE username='demo') u);
UPDATE $Database.user_settings
   SET workspace_paths = JSON_ARRAY('$DemoPathFwd')
 WHERE user_id = (SELECT id FROM (SELECT id FROM $Database.users WHERE username='demo') u2);
"@
Set-Content -LiteralPath $LocalSql -Value $sql -Encoding ASCII

try {
    $cp = Invoke-Docker -DockerArgs @('cp', $LocalSql, "${Container}:$RemoteSql")
    if ($cp.Code -ne 0) {
        Write-Host "[错误] 无法把 SQL 复制进容器：$($cp.Text)" -ForegroundColor Red
        exit 1
    }
    $exec = Invoke-Docker -DockerArgs @(
        'exec', '--env', "MYSQL_PWD=$MysqlPassword", $Container,
        'sh', '-c', "mysql -uroot --default-character-set=utf8mb4 --force --skip-column-names --batch $Database < $RemoteSql"
    )
    Invoke-Docker -DockerArgs @('exec', $Container, 'rm', '-f', $RemoteSql) | Out-Null
    if ($exec.Code -ne 0 -or $exec.Text -match 'ERROR') {
        Write-Host "[错误] 改写工作区路径失败：$($exec.Text)" -ForegroundColor Red
        exit 1
    }
    Write-Host '[已改写] demo 用户的 workspace_path / workspace_paths' -ForegroundColor Green
}
finally {
    Remove-Item -LiteralPath $LocalSql -ErrorAction SilentlyContinue
}

# ---------- 3. 只读校验 ----------
Write-Head '库基线校验（只读）'

$checks = @(
    @{ Name = '业务表数量';       Sql = "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$Database' AND table_type='BASE TABLE';" },
    @{ Name = 'skills 种子行数';  Sql = "SELECT COUNT(*) FROM $Database.skills;" },
    @{ Name = '演示用户 demo';    Sql = "SELECT COUNT(*) FROM $Database.users WHERE username='demo';" },
    @{ Name = '演示工作区路径';   Sql = "SELECT workspace_path FROM $Database.agent_configs WHERE user_id=(SELECT id FROM (SELECT id FROM $Database.users WHERE username='demo') x);" },
    @{ Name = '已应用迁移数';     Sql = "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='$Database' AND table_name='schema_migrations';" }
)

$results = @()
foreach ($c in $checks) {
    $r = Invoke-Docker -DockerArgs @(
        'exec', '--env', "MYSQL_PWD=$MysqlPassword", $Container,
        'mysql', '-uroot', '--default-character-set=utf8mb4', '-N', '-B', '-e', $c.Sql
    )
    if ($r.Code -ne 0) {
        Write-Host ("  [失败] {0}：{1}" -f $c.Name, $r.Text) -ForegroundColor Red
        $results += $false
    }
    else {
        Write-Host ("  {0,-18} {1}" -f $c.Name, $r.Text) -ForegroundColor Green
        $results += $true
    }
}

Write-Head '结论'
if ($results -contains $false) {
    Write-Host '存在失败项，请检查 dev.ps1 logs 与上面的错误明细。' -ForegroundColor Red
    exit 1
}
Write-Host '全新库已就绪：schema + seed + 全部迁移 + 演示工作区路径均已完成。' -ForegroundColor Green
Write-Host '下一步：启动 AI / Java / 前端，或用 .\scripts\stack.ps1 start -WithAi 一键拉起。' -ForegroundColor DarkGray
exit 0
