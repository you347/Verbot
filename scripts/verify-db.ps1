<#
.SYNOPSIS
    只读校验本机 MySQL 中的 verbot 库结构与 seed 数据是否符合 Gate 0 冻结基线。

.DESCRIPTION
    本机 MySQL 是 P1 的唯一数据源（ADR v1.7 D40 / §15 第 24 条）。
    本脚本与 scripts/import-db.ps1【职责分离】：
      - import-db.ps1 负责「导入」（执行 schema.sql + seed.sql，会写库）；
      - verify-db.ps1 只做「只读校验」，不修改任何数据，可随时重复执行。

    校验项（对应 G0-2 卡片【动作】第 4 步，2026-10-01 实测基线）：
      1. 库 verbot 存在
      2. 17 张业务表，表名与冻结清单完全一致
      3. 库字符集 utf8mb4 / utf8mb4_unicode_ci
      4. 外键 28 条，且 CONSTRAINT_NAME 全部以 fk_ 开头
      5. 非主键索引名全部以 idx_ / uk_ 开头
      6. 无驼峰（含大写字母）列名
      7. 旧表名 agent_states / action_logs / user_memories 均不存在
      8. JSON 列 8 个
      9. 视图 0 个
     10. 触发器 0 个
     11. skills 8 行，且 skill_code / phase / is_active 与 §4.8 冻结表逐项一致

    输出逐项「通过 / 失败」汇总；全部通过退出码为 0，否则为 1。

    密码通过 MYSQL_PWD 环境变量传入，绝不写在命令行上（避免 insecure 警告与进程命令行暴露）。

.PARAMETER User
    MySQL 用户名，默认 root。

.PARAMETER Password
    MySQL 密码。不传则交互式安全输入（推荐）。也可用环境变量 MYSQL_PASSWORD。

.PARAMETER Database
    库名，默认 verbot。

.PARAMETER MysqlExe
    mysql.exe 的完整路径。不传则自动探测 PATH 与
    C:\Program Files\MySQL\MySQL Server *\bin\mysql.exe。

.EXAMPLE
    .\scripts\verify-db.ps1
    .\scripts\verify-db.ps1 -User root -Password 123456

.NOTES
    只读脚本：内部全部为 SELECT / information_schema 查询，不执行任何写操作。
#>
[CmdletBinding()]
param(
    [string]$User = 'root',

    [string]$Password,

    [string]$Database = 'verbot',

    [string]$MysqlExe
)

$ErrorActionPreference = 'Stop'

# ---------- 冻结基线（2026-10-01 实测 / G0-2 卡片）----------
$ExpectedTableCount = 17
$ExpectedFkCount    = 28
$ExpectedJsonCols   = 8
$ExpectedViewCount  = 0
$ExpectedTrigCount  = 0
$ExpectedSkillRows  = 8
$ExpectedCharset    = 'utf8mb4'
$ExpectedCollation  = 'utf8mb4_unicode_ci'

$ExpectedTables = @(
    'agent_configs', 'agent_memories', 'agent_skills',
    'api_keys', 'conversation_logs', 'global_memories',
    'memory_vectors', 'notifications', 'outputs',
    'skills', 'system_logs', 'task_snapshots',
    'task_steps', 'tasks', 'user_settings',
    'users', 'verification_codes'
)

# skill_code -> phase / is_active（P1落地设计 §4.8 冻结表）
$ExpectedSkills = [ordered]@{
    'file_search'    = @('P1', '1')
    'file_read'      = @('P1', '1')
    'file_write'     = @('P1', '1')
    'system_monitor' = @('P1', '1')
    'web_search'     = @('P1', '1')
    'web_scrape'     = @('P1', '1')
    'code_exec'      = @('P2', '0')
    'shell_exec'     = @('P2', '0')
}

# ---------- 输出辅助 ----------
function Write-Head($text) {
    Write-Host ''
    Write-Host "=== $text ===" -ForegroundColor Cyan
}

$script:Results = @()
function Add-Result {
    param([string]$Name, [bool]$Ok, [string]$Detail)
    $tag = if ($Ok) { '通过' } else { '失败' }
    $color = if ($Ok) { 'Green' } else { 'Red' }
    Write-Host ("  [{0}] {1}" -f $tag, $Name) -ForegroundColor $color
    if ($Detail) { Write-Host ("        {0}" -f $Detail) -ForegroundColor DarkGray }
    $script:Results += [pscustomobject]@{ 检查项 = $Name; 结果 = $tag; 详情 = $Detail }
}

# ---------- mysql 客户端探测（参照 import-db.ps1）----------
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

# 只读执行；-Raw 时以批处理模式（无表框、无列名）返回，便于取值
function Invoke-Mysql {
    param([string]$Sql, [switch]$Raw)
    $mysqlArgs = @('--default-character-set=utf8mb4', "--user=$User")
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

# 取单个标量（首行首列），失败返回 $null
function Get-Scalar {
    param([string]$Sql)
    try {
        $out = (Invoke-Mysql -Sql $Sql -Raw) | Out-String
        return $out.Trim()
    }
    catch {
        Write-Host "        [警告] 查询失败：$Sql" -ForegroundColor Yellow
        Write-Host "        $($_.Exception.Message)" -ForegroundColor DarkYellow
        return $null
    }
}

# ---------- 第 1 步：前置与连通性 ----------
Write-Head '第 1 步 / 前置检查'

$Mysql = Resolve-MysqlExe -Explicit $MysqlExe
Write-Host "mysql 客户端: $Mysql" -ForegroundColor DarkGray

$owner = Get-NetTCPConnection -LocalPort 3306 -State Listen -ErrorAction SilentlyContinue |
         Select-Object -First 1 -ExpandProperty OwningProcess |
         ForEach-Object { (Get-Process -Id $_ -ErrorAction SilentlyContinue).ProcessName }
Write-Host "3306 占用进程 = $owner" -ForegroundColor DarkGray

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

$version = Get-Scalar 'SELECT VERSION();'
if (-not $version) {
    Write-Host '[错误] 无法连接 MySQL 或执行查询，请检查服务与密码。' -ForegroundColor Red
    exit 1
}
Write-Host "MySQL 版本: $version" -ForegroundColor Green

# ---------- 第 2 步：逐项只读校验 ----------
Write-Head '第 2 步 / 结构校验（只读）'

# 1. 库存在
$dbExists = Get-Scalar "SELECT COUNT(*) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='$Database';"
Add-Result -Name "库 $Database 存在" -Ok ("$dbExists" -eq '1') -Detail "计数=$dbExists（期望 1）"

if ("$dbExists" -ne '1') {
    Write-Host ''
    Write-Host "[错误] 库 $Database 不存在，后续校验无法进行。请先执行 .\scripts\import-db.ps1。" -ForegroundColor Red
    exit 1
}

# 2. 表数量
$tableCount = Get-Scalar "SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA='$Database';"
Add-Result -Name "业务表 $ExpectedTableCount 张" -Ok ("$tableCount" -eq "$ExpectedTableCount") -Detail "计数=$tableCount（期望 $ExpectedTableCount）"

# 2b. 表名清单完全一致
$actualTables = (Get-Scalar "SELECT GROUP_CONCAT(TABLE_NAME ORDER BY TABLE_NAME SEPARATOR ',') FROM information_schema.TABLES WHERE TABLE_SCHEMA='$Database';")
$actualList = @()
if ($actualTables) { $actualList = $actualTables -split ',' }
$expectedSorted = @($ExpectedTables | Sort-Object)
$actualSorted = @($actualList | Sort-Object)
$diff = @(Compare-Object $expectedSorted $actualSorted -SyncWindow 0)
$tableNameOk = ($diff.Count -eq 0)
$missing = ($diff | Where-Object { $_.SideIndicator -eq '<=' } | ForEach-Object { $_.InputObject }) -join ','
$extra   = ($diff | Where-Object { $_.SideIndicator -eq '=>' } | ForEach-Object { $_.InputObject }) -join ','
$detail = if ($tableNameOk) { "与冻结清单完全一致" } else { "缺失=[$missing] 多余=[$extra]" }
Add-Result -Name '表名与冻结清单一致' -Ok $tableNameOk -Detail $detail

# 3. 字符集
$charsetRow = Get-Scalar "SELECT CONCAT(DEFAULT_CHARACTER_SET_NAME, '|', DEFAULT_COLLATION_NAME) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='$Database';"
$charsetOk = ($charsetRow -eq "$ExpectedCharset|$ExpectedCollation")
Add-Result -Name "字符集 $ExpectedCharset / $ExpectedCollation" -Ok $charsetOk -Detail "实际=$charsetRow"

# 4. 外键数量
$fkCount = Get-Scalar "SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA='$Database' AND CONSTRAINT_TYPE='FOREIGN KEY';"
Add-Result -Name "外键 $ExpectedFkCount 条" -Ok ("$fkCount" -eq "$ExpectedFkCount") -Detail "计数=$fkCount（期望 $ExpectedFkCount）"

# 4b. 外键命名前缀
$fkBad = Get-Scalar "SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS WHERE TABLE_SCHEMA='$Database' AND CONSTRAINT_TYPE='FOREIGN KEY' AND CONSTRAINT_NAME NOT LIKE 'fk\\_%';"
Add-Result -Name '外键命名全部 fk_ 前缀' -Ok ("$fkBad" -eq '0') -Detail "非 fk_ 前缀数量=$fkBad（期望 0）"

# 5. 索引命名前缀
$idxBad = Get-Scalar "SELECT COUNT(*) FROM (SELECT DISTINCT INDEX_NAME FROM information_schema.STATISTICS WHERE TABLE_SCHEMA='$Database' AND INDEX_NAME<>'PRIMARY') t WHERE INDEX_NAME NOT LIKE 'idx\\_%' AND INDEX_NAME NOT LIKE 'uk\\_%' AND INDEX_NAME NOT LIKE 'fk\\_%';"
Add-Result -Name '索引名全部 idx_/uk_/fk_ 前缀' -Ok ("$idxBad" -eq '0') -Detail "非 idx_/uk_/fk_ 前缀数量=$idxBad（期望 0；fk_ 为外键自动索引，与外键约束同名）"

# 6. 无驼峰列名
$camel = Get-Scalar "SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA='$Database' AND REGEXP_LIKE(COLUMN_NAME, '[A-Z]', 'c');"
Add-Result -Name '无驼峰列名（无大写字母）' -Ok ("$camel" -eq '0') -Detail "含大写列名数量=$camel（期望 0）"

# 7. 旧表名不存在
$oldNames = Get-Scalar "SELECT COUNT(*) FROM information_schema.TABLES WHERE TABLE_SCHEMA='$Database' AND (TABLE_NAME LIKE '%agent_states%' OR TABLE_NAME LIKE '%action_logs%' OR TABLE_NAME LIKE '%user_memories%');"
Add-Result -Name '旧表名不存在(agent_states/action_logs/user_memories)' -Ok ("$oldNames" -eq '0') -Detail "命中数量=$oldNames（期望 0）"

# 8. JSON 列
$jsonCols = Get-Scalar "SELECT COUNT(*) FROM information_schema.COLUMNS WHERE TABLE_SCHEMA='$Database' AND DATA_TYPE='json';"
Add-Result -Name "JSON 列 $ExpectedJsonCols 个" -Ok ("$jsonCols" -eq "$ExpectedJsonCols") -Detail "计数=$jsonCols（期望 $ExpectedJsonCols）"

# 9. 视图
$viewCount = Get-Scalar "SELECT COUNT(*) FROM information_schema.VIEWS WHERE TABLE_SCHEMA='$Database';"
Add-Result -Name "视图 $ExpectedViewCount 个" -Ok ("$viewCount" -eq "$ExpectedViewCount") -Detail "计数=$viewCount（期望 $ExpectedViewCount）"

# 10. 触发器
$trigCount = Get-Scalar "SELECT COUNT(*) FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA='$Database';"
Add-Result -Name "触发器 $ExpectedTrigCount 个" -Ok ("$trigCount" -eq "$ExpectedTrigCount") -Detail "计数=$trigCount（期望 $ExpectedTrigCount）"

# 11. skills 行数
$skillRows = Get-Scalar "SELECT COUNT(*) FROM $Database.skills;"
Add-Result -Name "skills $ExpectedSkillRows 行" -Ok ("$skillRows" -eq "$ExpectedSkillRows") -Detail "计数=$skillRows（期望 $ExpectedSkillRows）"

# 11b. skills 逐项与 §4.8 冻结表一致
$skillDump = Get-Scalar "SELECT GROUP_CONCAT(CONCAT(skill_code,'=',phase,':',is_active) ORDER BY skill_code SEPARATOR ';') FROM $Database.skills;"
$actualSkillMap = @{}
if ($skillDump) {
    foreach ($pair in ($skillDump -split ';')) {
        if ($pair -match '^(.+)=(.+):(.+)$') { $actualSkillMap[$Matches[1]] = @($Matches[2], $Matches[3]) }
    }
}
$skillDiff = @()
foreach ($code in $ExpectedSkills.Keys) {
    $exp = $ExpectedSkills[$code]
    if (-not $actualSkillMap.ContainsKey($code)) {
        $skillDiff += "$code 缺失"
    }
    elseif ($actualSkillMap[$code][0] -ne $exp[0] -or $actualSkillMap[$code][1] -ne $exp[1]) {
        $skillDiff += ("$code 期望 P=" + $exp[0] + "/A=" + $exp[1] + " 实际 P=" + $actualSkillMap[$code][0] + "/A=" + $actualSkillMap[$code][1])
    }
}
$extraSkills = $actualSkillMap.Keys | Where-Object { -not $ExpectedSkills.Contains($_) }
foreach ($e in $extraSkills) { $skillDiff += "$e 多余" }
$skillOk = ($skillDiff.Count -eq 0)
$skillDetail = if ($skillOk) { "skill_code/phase/is_active 与 §4.8 冻结表逐项一致" } else { ($skillDiff -join '；') }
Add-Result -Name 'skills 与 §4.8 冻结表一致' -Ok $skillOk -Detail $skillDetail

# ---------- 第 3 步：汇总 ----------
Write-Head '第 3 步 / 校验汇总'

$total  = $script:Results.Count
$passed = ($script:Results | Where-Object { $_.结果 -eq '通过' }).Count
$failed = $total - $passed

$script:Results | Format-Table -AutoSize | Out-String | Write-Host

Write-Host ("通过 {0} / {1}，失败 {2}" -f $passed, $total, $failed) -ForegroundColor $(if ($failed -eq 0) { 'Green' } else { 'Red' })

if ($failed -eq 0) {
    Write-Host '总体结论：全部通过（结构与 seed 数据符合 Gate 0 冻结基线）。' -ForegroundColor Green
    exit 0
}
else {
    Write-Host '总体结论：存在失败项，请核对上方明细与 database/schema.sql、database/seed.sql。' -ForegroundColor Red
    exit 1
}