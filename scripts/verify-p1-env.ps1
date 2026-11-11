<#
.SYNOPSIS
    P1 开工一键环境自检：基础设施 / 数据库 / 演示数据 / Redis 键 / Python 环境 / 环境变量 / 端口。

.DESCRIPTION
    在 Wave 1 结束时或每次换机后执行，逐项给出「通过 / 警告 / 失败」结论与总体判定。
    退出码：无失败项为 0；存在失败项为 1。

    检查项：
      A. 基础设施：Docker 守护进程、MySQL(3307)、Redis(6380)、RedisInsight(8002)
      B. 数据库  ：verbot 库 25 表与 seed 基线（复用 scripts/verify-db.ps1）、skills 8 条
      C. 演示数据：演示用户 / 演示 Agent / workspace_path 目录存在 / 6 条 P1 技能绑定
      D. Redis   ：调用 scripts/verify-redis.ps1 校验四个键的类型 / 字段名 / TTL
      E. Python  ：conda 环境 verbot 存在、关键包可导入
      F. 环境变量：DASHSCOPE_API_KEY / INTERNAL_KEY / JWT_SECRET 是否已设置且非空
                   【只判断存在性，绝不打印值】
      G. 其他   ：ai-python/.env 存在且未被 git 跟踪、output/ 目录存在
      H. 服务端口：Java(8082) / Python(8000) / 前端(5175) 未启动时给提示而非报错

.PARAMETER User
    MySQL 用户名，默认 root。

.PARAMETER Password
    MySQL 密码。不传则读环境变量 MYSQL_PASSWORD，再退化为交互式安全输入。

.PARAMETER Database
    库名，默认 verbot。

.PARAMETER RedisHost / RedisPort / RedisDb
    Redis 连接参数，默认 127.0.0.1 / 6380 / 0。

.PARAMETER MysqlPort
    MySQL 端口，默认 3307（Docker 映射），同时传给 verify-db.ps1。

.PARAMETER MysqlExe
    mysql.exe 完整路径；不传则自动探测。

.EXAMPLE
    .\scripts\verify-p1-env.ps1 -Password 123456
#>
[CmdletBinding()]
param(
    [string]$User = 'root',

    [string]$Password,

    [string]$Database = 'verbot',

    [string]$RedisHost = '127.0.0.1',

    [int]$RedisPort = 6380,

    [int]$RedisDb = 0,

    [int]$MysqlPort = 3307,

    [string]$MysqlExe
)

$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot

function Write-Head($text) {
    Write-Host ''
    Write-Host "=== $text ===" -ForegroundColor Cyan
}

$script:Results = @()
function Add-Result {
    param([string]$Name, [string]$Status, [string]$Detail)
    $color = switch ($Status) { '通过' { 'Green' } '失败' { 'Red' } '警告' { 'Yellow' } default { 'DarkGray' } }
    Write-Host ("  [{0}] {1}" -f $Status, $Name) -ForegroundColor $color
    if ($Detail) { Write-Host ("        {0}" -f $Detail) -ForegroundColor DarkGray }
    $script:Results += [pscustomobject]@{ 检查项 = $Name; 结果 = $Status; 详情 = $Detail }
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

# ---------- 读取 .env（只取“是否存在非空值”，绝不回显值） ----------
function Get-DotEnvPresence {
    param([string]$Path)
    $map = @{}
    if (-not (Test-Path -LiteralPath $Path)) { return $map }
    foreach ($line in (Get-Content -LiteralPath $Path)) {
        if ($line -match '^\s*([A-Za-z0-9_]+)\s*=\s*(.*)$') {
            $map[$Matches[1]] = ($Matches[2].Trim().Length -gt 0)
        }
    }
    return $map
}

# ---------- 环境变量：只判存在性（系统级 3 个作用域 + .env） ----------
function Test-EnvVarPresent {
    param([string]$Name, [hashtable]$DotEnv)
    foreach ($scope in 'Process', 'User', 'Machine') {
        $v = [Environment]::GetEnvironmentVariable($Name, $scope)
        if ($v -and $v.Trim().Length -gt 0) { return @{ Present = $true; Source = "系统环境变量($scope)" } }
    }
    if ($DotEnv.ContainsKey($Name) -and $DotEnv[$Name]) { return @{ Present = $true; Source = 'ai-python/.env' } }
    return @{ Present = $false; Source = '' }
}

# ---------- mysql 探测与查询 ----------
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

function Get-Scalar {
    param([string]$Sql)
    try {
        $env:MYSQL_PWD = $Password
        $out = & $Mysql '--default-character-set=utf8mb4' "--user=$User" '--host=127.0.0.1' "--port=$MysqlPort" '-N' '-B' '-e' $Sql 2>&1
        if ($LASTEXITCODE -ne 0) { throw ($out -join ' ') }
        return (($out | Out-String).Trim())
    }
    catch {
        return $null
    }
    finally { Remove-Item Env:\MYSQL_PWD -ErrorAction SilentlyContinue }
}

# ============================================================================
Write-Head 'Verbot P1 环境自检'

# ---------- 参数准备 ----------
$DotEnvPath = Join-Path $RepoRoot 'ai-python\.env'
$DotEnv = Get-DotEnvPresence -Path $DotEnvPath

$Mysql = $null
$mysqlReachable = Test-Port -Port 3307
if ($mysqlReachable) {
    $Mysql = Resolve-MysqlExe -Explicit $MysqlExe
    if (-not $Password) {
        if ($env:MYSQL_PASSWORD) { $Password = $env:MYSQL_PASSWORD }
        else {
            $sec = Read-Host -Prompt "请输入 MySQL 用户 [$User] 的密码" -AsSecureString
            $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
            try { $Password = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr) }
            finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
        }
    }
}

# ============================ A. 基础设施 ============================
Write-Head 'A. 基础设施'

$dockerOk = $false
if (Get-Command docker -ErrorAction SilentlyContinue) {
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'SilentlyContinue'
    try {
        $null = (docker info 2>&1)
        $dockerOk = ($LASTEXITCODE -eq 0)
    }
    catch { $dockerOk = $false }
    finally { $ErrorActionPreference = $prevEap }
}
if ($dockerOk) {
    Add-Result -Name 'Docker 守护进程可用' -Status '通过' -Detail 'docker info 正常'
}
else {
    Add-Result -Name 'Docker 守护进程可用' -Status '警告' `
               -Detail '未运行（当前 MySQL/Redis 由 Docker 提供，请先执行 dev.ps1 start）'
}

if (Test-Port -Port 3307) { Add-Result -Name 'MySQL 3307 端口监听' -Status '通过' }
else { Add-Result -Name 'MySQL 3307 端口监听' -Status '失败' -Detail '未监听，请启动 verbot-mysql 容器' }

if (Test-Port -Port $RedisPort) { Add-Result -Name "Redis $RedisPort 端口监听" -Status '通过' }
else { Add-Result -Name "Redis $RedisPort 端口监听" -Status '失败' -Detail '未监听，请启动 Redis' }

if (Test-Port -Port 8002) { Add-Result -Name 'RedisInsight 8002 端口监听' -Status '通过' }
else { Add-Result -Name 'RedisInsight 8002 端口监听' -Status '警告' -Detail '未监听（可视化界面可选，非 P1 必需）' }

# ============================ B. 数据库基线 ============================
Write-Head 'B. 数据库与 seed 基线'

if (-not $mysqlReachable) {
    Add-Result -Name "库 $Database / 25 表 / skills 8 条" -Status '失败' -Detail 'MySQL 不可达，跳过'
}
else {
    $verifyDb = Join-Path $PSScriptRoot 'verify-db.ps1'
    if (Test-Path -LiteralPath $verifyDb) {
        & $verifyDb -User $User -Password $Password -Database $Database -Port $MysqlPort -MysqlExe $Mysql | Out-Null
        if ($LASTEXITCODE -eq 0) {
            Add-Result -Name '结构与 seed 基线（复用 verify-db.ps1）' -Status '通过' -Detail '25 表 / 40 外键 / skills 8 条 全部通过'
        }
        else {
            Add-Result -Name '结构与 seed 基线（复用 verify-db.ps1）' -Status '失败' -Detail "verify-db.ps1 退出码=$LASTEXITCODE，请单独运行查看明细"
        }
    }
    else {
        Add-Result -Name '结构与 seed 基线' -Status '警告' -Detail '未找到 scripts/verify-db.ps1，跳过复用'
    }

    $skillRows = Get-Scalar "SELECT COUNT(*) FROM $Database.skills;"
    $p1Active = Get-Scalar "SELECT COUNT(*) FROM $Database.skills WHERE phase='P1' AND is_active=1;"
    $p2Active = Get-Scalar "SELECT COUNT(*) FROM $Database.skills WHERE phase='P2' AND is_active=1;"
    $skillOk = ("$skillRows" -eq '8' -and "$p1Active" -eq '6' -and "$p2Active" -eq '2')
    Add-Result -Name 'skills 8 条（6 条 P1 + 2 条 P2 已通电）' -Status $(if ($skillOk) { '通过' } else { '失败' }) `
               -Detail "总数=$skillRows，P1可用=$p1Active，P2可用=$p2Active（期望 8/6/2）"
}

# ============================ C. 演示数据 ============================
Write-Head 'C. 演示数据'

if (-not $mysqlReachable) {
    Add-Result -Name '演示用户 / 演示 Agent / 技能绑定' -Status '失败' -Detail 'MySQL 不可达，跳过'
}
else {
    $demoUser = Get-Scalar "SELECT COUNT(*) FROM $Database.users WHERE username='demo';"
    Add-Result -Name '演示用户 demo 存在' -Status $(if ("$demoUser" -eq '1') { '通过' } else { '失败' }) -Detail "计数=$demoUser（期望 1）"

    $agentWs = Get-Scalar "SELECT workspace_path FROM $Database.agent_configs WHERE name='百炼助手' AND user_id=(SELECT id FROM $Database.users WHERE username='demo');"
    $agentCount = Get-Scalar "SELECT COUNT(*) FROM $Database.agent_configs WHERE name='百炼助手' AND user_id=(SELECT id FROM $Database.users WHERE username='demo');"
    Add-Result -Name '演示 Agent「百炼助手」存在' -Status $(if ("$agentCount" -eq '1') { '通过' } else { '失败' }) -Detail "计数=$agentCount（期望 1）"

    if ($agentWs -and (Test-Path -LiteralPath $agentWs)) {
        Add-Result -Name '演示 Agent workspace_path 目录真实存在' -Status '通过' -Detail "workspace_path=$agentWs"
    }
    else {
        Add-Result -Name '演示 Agent workspace_path 目录真实存在' -Status '失败' `
                   -Detail "workspace_path=$agentWs（不存在）。Docker 方案请执行 finalize-fresh-db.ps1，原生 MySQL 用 setup-demo.ps1"
    }

    $bound = Get-Scalar "SELECT COUNT(*) FROM $Database.agent_skills WHERE agent_id=(SELECT id FROM $Database.agent_configs WHERE name='百炼助手' AND user_id=(SELECT id FROM $Database.users WHERE username='demo'));"
    $p1Bound = Get-Scalar "SELECT COUNT(*) FROM $Database.agent_skills ak JOIN $Database.skills s ON s.id=ak.skill_id JOIN $Database.agent_configs a ON a.id=ak.agent_id WHERE a.name='百炼助手' AND s.phase='P1' AND s.is_active=1;"
    $highRiskBound = Get-Scalar "SELECT COUNT(*) FROM $Database.agent_skills ak JOIN $Database.skills s ON s.id=ak.skill_id JOIN $Database.agent_configs a ON a.id=ak.agent_id WHERE a.name='百炼助手' AND s.skill_code IN ('code_exec','shell_exec');"
    $bindOk = ("$bound" -eq '8' -and "$p1Bound" -eq '6' -and "$highRiskBound" -eq '2')
    Add-Result -Name '演示 Agent 绑定 8 条技能（含 2 条 P2 高危）' -Status $(if ($bindOk) { '通过' } else { '失败' }) `
               -Detail "绑定总数=$bound，P1技能=$p1Bound，P2高危=$highRiskBound（期望 8/6/2）"
}

# ============================ D. Redis 键规范 ============================
Write-Head 'D. Redis 键规范'

$verifyRedis = Join-Path $PSScriptRoot 'verify-redis.ps1'
if (Test-Path -LiteralPath $verifyRedis) {
    & $verifyRedis -RedisHost $RedisHost -RedisPort $RedisPort -RedisDb $RedisDb | Out-Null
    $rc = $LASTEXITCODE
    if ($rc -eq 0) {
        Add-Result -Name 'Redis 四键规范（复用 verify-redis.ps1）' -Status '通过' -Detail '类型/字段名/TTL 校验通过（或当前无键）'
    }
    elseif ($rc -eq 2) {
        Add-Result -Name 'Redis 四键规范（复用 verify-redis.ps1）' -Status '失败' -Detail 'Redis 端口不可达'
    }
    else {
        Add-Result -Name 'Redis 四键规范（复用 verify-redis.ps1）' -Status '失败' -Detail "存在不符合规范的键（退出码=$rc），请单独运行查看明细"
    }
}
else {
    Add-Result -Name 'Redis 四键规范' -Status '警告' -Detail '未找到 scripts/verify-redis.ps1'
}

# ============================ E. Python 环境 ============================
Write-Head 'E. Python 环境'

$candidates = @(
    'C:\Users\Lenovo\.conda\envs\verbot\python.exe',
    (Join-Path $env:USERPROFILE '.conda\envs\verbot\python.exe'),
    (Join-Path $env:USERPROFILE 'anaconda3\envs\verbot\python.exe'),
    (Join-Path $env:USERPROFILE 'miniconda3\envs\verbot\python.exe')
) + @(
    # conda 可能装在任意盘符（如 E:\Anaconda），envs_dirs 首位未必是 ~\.conda\envs
    if ($env:CONDA_EXE) { Join-Path (Split-Path -Parent (Split-Path -Parent $env:CONDA_EXE)) 'envs\verbot\python.exe' }
    foreach ($condaDrive in (Get-PSDrive -PSProvider FileSystem -ErrorAction SilentlyContinue)) {
        foreach ($condaDirName in @('Anaconda', 'Anaconda3', 'Miniconda3', 'miniconda3', 'ProgramData\Anaconda3', 'ProgramData\miniconda3')) {
            Join-Path $condaDrive.Root (Join-Path $condaDirName 'envs\verbot\python.exe')
        }
    }
)
$pyExe = $candidates | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1
if ($pyExe) {
    Add-Result -Name 'conda 环境 verbot 存在' -Status '通过' -Detail "解释器：$pyExe"
    $importScript = "import importlib.util;mods=['fastapi','pydantic','pydantic_settings','sqlalchemy','pymysql','pypdf','docx','openpyxl','redis','httpx','psutil','langgraph'];bad=[m for m in mods if importlib.util.find_spec(m) is None];print('MISSING:'+','.join(bad) if bad else 'OK')"
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'SilentlyContinue'
    try { $imp = (& $pyExe -c $importScript 2>&1 | Out-String) }
    catch { $imp = $_.Exception.Message }
    finally { $ErrorActionPreference = $prevEap }
    if ($imp.Trim() -eq 'OK') {
        Add-Result -Name '关键包可导入' -Status '通过' -Detail 'fastapi/pydantic/sqlalchemy/pymysql/pypdf/docx/openpyxl/redis/httpx/psutil/langgraph 均可用'
    }
    else {
        Add-Result -Name '关键包可导入' -Status '失败' -Detail ("检测结果：" + $imp.Trim())
    }
}
else {
    Add-Result -Name 'conda 环境 verbot 存在' -Status '失败' -Detail '未找到 verbot 环境的 python.exe'
}

# ============================ F. 环境变量（只判存在性） ============================
Write-Head 'F. 必需环境变量（只判断存在性，不打印值）'

foreach ($name in 'DASHSCOPE_API_KEY', 'INTERNAL_KEY', 'JWT_SECRET') {
    $r = Test-EnvVarPresent -Name $name -DotEnv $DotEnv
    if ($r.Present) {
        Add-Result -Name "$name 已设置且非空" -Status '通过' -Detail ("来源：" + $r.Source + "（值不打印）")
    }
    else {
        Add-Result -Name "$name 已设置且非空" -Status '失败' -Detail '未在系统环境变量与 ai-python/.env 中发现非空值（值不打印）'
    }
}

# ============================ G. 其他 ============================
Write-Head 'G. 配置文件与产出目录'

if (Test-Path -LiteralPath $DotEnvPath) {
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'SilentlyContinue'
    try {
        $null = (git -C $RepoRoot ls-files --error-unmatch 'ai-python/.env' 2>&1)
        $gitTracked = ($LASTEXITCODE -eq 0)
    }
    catch { $gitTracked = $false }
    finally { $ErrorActionPreference = $prevEap }
    if ($gitTracked) {
        Add-Result -Name 'ai-python/.env 存在且未被 git 跟踪' -Status '失败' -Detail '.env 已被 git 跟踪，存在密钥泄露风险'
    }
    else {
        Add-Result -Name 'ai-python/.env 存在且未被 git 跟踪' -Status '通过' -Detail '文件存在，git 未跟踪'
    }
}
else {
    Add-Result -Name 'ai-python/.env 存在' -Status '警告' -Detail '未找到；如需在 .env 放置配置可复制 .env.example'
}

$outputDir = Join-Path $RepoRoot 'output'
if (Test-Path -LiteralPath $outputDir) {
    Add-Result -Name 'output/ 目录存在' -Status '通过' -Detail $outputDir
}
else {
    Add-Result -Name 'output/ 目录存在' -Status '警告' -Detail '未找到产出目录（D16 产出落盘用），可在首次产出时自动创建'
}

# ============================ H. 服务端口（未启动给提示） ============================
Write-Head 'H. 服务端口（未启动只给提示）'

$svc = @(
    @{ Name = 'Java 后端';  Port = 8082 },
    @{ Name = 'Python 服务'; Port = 8000 },
    @{ Name = '前端 Dev';   Port = 5175 }
)
foreach ($s in $svc) {
    if (Test-Port -Port $s.Port) {
        Add-Result -Name ("{0} {1} 端口监听" -f $s.Name, $s.Port) -Status '通过'
    }
    else {
        Add-Result -Name ("{0} {1} 端口监听" -f $s.Name, $s.Port) -Status '提示' -Detail '未启动（Wave 1 阶段可能尚未起，非错误）'
    }
}

# ============================ 汇总 ============================
Write-Head '汇总'

$total   = $script:Results.Count
$passed  = @($script:Results | Where-Object { $_.结果 -eq '通过' }).Count
$failed  = @($script:Results | Where-Object { $_.结果 -eq '失败' }).Count
$warned  = @($script:Results | Where-Object { $_.结果 -eq '警告' }).Count
$noted   = @($script:Results | Where-Object { $_.结果 -eq '提示' }).Count

$script:Results | Format-Table -AutoSize | Out-String | Write-Host

Write-Host ("通过 {0} / 警告 {1} / 失败 {2} / 提示 {3}（共 {4} 项）" -f $passed, $warned, $failed, $noted, $total) `
    -ForegroundColor $(if ($failed -eq 0) { 'Green' } else { 'Red' })

if ($failed -eq 0) {
    Write-Host '总体结论：P1 环境自检通过（存在警告/提示项不影响开工，请按需处理）。' -ForegroundColor Green
    exit 0
}
else {
    Write-Host '总体结论：存在失败项，请按上方明细处理后重跑本脚本。' -ForegroundColor Red
    exit 1
}