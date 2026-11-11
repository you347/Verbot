<#
.SYNOPSIS
    Verbot 重装系统后的环境自检与用户级环境变量配置。

.DESCRIPTION
    -Check      默认模式。只读检查工具链、密钥/环境变量、配置文件与端口。
                只判断密钥是否存在，绝不打印任何密钥值。
    -Configure  交互式补齐用户级环境变量，并同步写入当前进程便于立即生效。
                已存在的值默认跳过，不覆盖；可用 -Force 强制覆盖。

    密钥一律写入「用户级」环境变量，不落盘到 .env、不写入仓库。
    Spring Boot 与 FastAPI 都从环境变量读取，系统环境变量优先级高于 ai-python/.env。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\setup-new-machine.ps1 -Check
    powershell -ExecutionPolicy Bypass -File .\scripts\setup-new-machine.ps1 -Configure

.NOTES
    完整重装说明见 doc/环境恢复-重装系统.md
#>
[CmdletBinding()]
param(
    [switch]$Check,
    [switch]$Configure,
    [switch]$Force,
    [string]$DashscopeKey,
    [string]$MailUsername,
    [string]$MailAuthCode
)

$ErrorActionPreference = 'Continue'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$DotEnv   = Join-Path $RepoRoot 'ai-python\.env'
$FeDotEnv = Join-Path $RepoRoot 'frontend\.env'

if ($Check -and $Configure) {
    Write-Host '[错误] -Check 与 -Configure 只能选一个。' -ForegroundColor Red
    exit 2
}
if (-not $Configure) { $Check = $true }

# 统计：[通过 / 缺失 / 警告 / 提示]
$script:Counts = @{ OK = 0; Missing = 0; Warn = 0; Info = 0 }

function Write-Row {
    param(
        [ValidateSet('OK', 'Missing', 'Warn', 'Info')][string]$Status,
        [string]$Name,
        [string]$Detail = ''
    )
    $tag = switch ($Status) {
        'OK'      { '[  OK  ]' }
        'Missing' { '[ 缺失 ]' }
        'Warn'    { '[ 警告 ]' }
        default   { '[ 提示 ]' }
    }
    $color = switch ($Status) {
        'OK'      { 'Green' }
        'Missing' { 'Red' }
        'Warn'    { 'Yellow' }
        default   { 'DarkGray' }
    }
    $script:Counts[$Status]++
    Write-Host ("{0} {1,-24} {2}" -f $tag, $Name, $Detail) -ForegroundColor $color
}

function Write-Head {
    param([string]$Text)
    Write-Host ''
    Write-Host "=== $Text ===" -ForegroundColor Cyan
}

# 只读：从三个作用域读取环境变量，返回第一个非空值
function Get-EnvValue {
    param([string]$Name)
    foreach ($scope in 'Process', 'User', 'Machine') {
        $v = [Environment]::GetEnvironmentVariable($Name, $scope)
        if ($v -and $v.Trim().Length -gt 0) { return $v }
    }
    return $null
}

# 只读：解析 .env 为 hashtable（值只在内存里比较，绝不输出）
function Get-DotEnvMap {
    param([string]$Path)
    $map = @{}
    if (-not (Test-Path -LiteralPath $Path)) { return $map }
    foreach ($line in (Get-Content -LiteralPath $Path)) {
        if ($line -match '^\s*([A-Za-z0-9_]+)\s*=\s*(.*)$') {
            $map[$Matches[1]] = $Matches[2].Trim().Trim('"').Trim("'")
        }
    }
    return $map
}

function Set-UserEnv {
    param([string]$Name, [string]$Value)
    [Environment]::SetEnvironmentVariable($Name, $Value, 'User')
    Set-Item -Path "Env:$Name" -Value $Value -ErrorAction SilentlyContinue
}

function Get-CommandText {
    param([string]$Exe)
    $cmd = Get-Command $Exe -ErrorAction SilentlyContinue
    if (-not $cmd) { return $null }
    try { return ((& $Exe --version 2>&1 | Out-String).Trim()) } catch { return '(已安装)' }
}

function Test-Port {
    param([int]$Port)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        if ($iar.AsyncWaitHandle.WaitOne(500, $false)) {
            $client.EndConnect($iar)
            return $true
        }
        return $false
    }
    catch { return $false }
    finally { $client.Close() }
}

function Convert-SecureToPlain {
    param([securestring]$Secure)
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
    try { return [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}

# ============================================================================
if ($Check) {
    Write-Head 'Verbot 重装环境自检（只读，不打印密钥值）'

    # ---------- A. 工具链 ----------
    Write-Head 'A. 工具链'

    $dockerCmd = Get-Command docker -ErrorAction SilentlyContinue
    if (-not $dockerCmd) {
        Write-Row 'Missing' 'Docker Desktop' '未找到 docker 命令，需安装并启动 Docker Desktop'
    }
    else {
        & docker info 2>&1 | Out-Null
        if ($LASTEXITCODE -eq 0) { Write-Row 'OK' 'Docker Desktop' '命令与守护进程均就绪' }
        else { Write-Row 'Missing' 'Docker Desktop' '命令存在但守护进程未运行，请打开 Docker Desktop 等待就绪' }
    }

    $javaCmd = Get-Command java -ErrorAction SilentlyContinue
    if (-not $javaCmd) {
        # 已安装但没配 JAVA_HOME / PATH 的情况（常见：IDEA 下载到 D:\JDK21）
        $jdkRoots = @()
        if ($env:JAVA_HOME) { $jdkRoots += $env:JAVA_HOME }
        foreach ($jdkDrive in (Get-PSDrive -PSProvider FileSystem -ErrorAction SilentlyContinue)) {
            foreach ($jdkDirName in @('JDK21', 'jdk-21', 'Java\jdk-21', 'Program Files\Java\jdk-21', 'Program Files\Eclipse Adoptium')) {
                $jdkRoots += (Join-Path $jdkDrive.Root $jdkDirName)
            }
        }
        $foundJdk = $jdkRoots | Where-Object { $_ -and (Test-Path (Join-Path $_ 'bin\java.exe')) } | Select-Object -First 1
        if ($foundJdk) {
            Write-Row 'Warn' 'JDK 21' "JDK 已解压于 $foundJdk，但未加入 PATH；设 JAVA_HOME=$($foundJdk) 并把 $($foundJdk)\bin 加入用户 PATH"
        }
        else {
            Write-Row 'Missing' 'JDK 21' '未找到 java，需安装 JDK 21 并配置 JAVA_HOME'
        }
    }
    else {
        $javaOut = (& java -version 2>&1 | Out-String)
        if ($javaOut -match 'version "(\d+)') {
            $major = $Matches[1]
            if ($major -eq '21') { Write-Row 'OK' 'JDK 21' "java version $major（项目 pom 要求 21）" }
            else { Write-Row 'Missing' 'JDK 21' "当前为 JDK $major，必须换成 21" }
        }
        else { Write-Row 'Warn' 'JDK 21' 'java 可用但无法解析版本，请手动执行 java -version 确认是 21' }
    }

    $mvnCmd = Get-Command mvn -ErrorAction SilentlyContinue
    if ($mvnCmd) {
        $mvnOut = (& mvn -v 2>&1 | Out-String)
        if ($mvnOut -match 'Apache Maven (\d+\.\d+\.\d+)') {
            Write-Row 'OK' 'Maven 3.9+' "Maven $($Matches[1])（$($mvnCmd.Source)）"
        }
        else {
            Write-Row 'Warn' 'Maven 3.9+' 'mvn 存在但无法运行，通常是 JAVA_HOME 未配置或未生效'
        }
    }
    else {
        # 重装后常见情况：Maven 已解压在 D 盘，只是没进 PATH
        $found = @(Get-ChildItem 'D:\apache-maven-*', 'C:\apache-maven-*', 'C:\Program Files\apache-maven-*' -Directory -ErrorAction SilentlyContinue |
                   Where-Object { Test-Path (Join-Path $_.FullName 'bin\mvn.cmd') })
        if ($found.Count -gt 0) {
            $p = $found[0].FullName
            Write-Row 'Warn' 'Maven 3.9+' "已解压于 $p，但未加入 PATH；把 $($p)\bin 加到用户 PATH 即可，无需重装"
        }
        else {
            Write-Row 'Missing' 'Maven 3.9+' '未找到 mvn（仓库无 mvnw，需安装并加入 PATH）'
        }
    }

    $nodeCmd = Get-Command node -ErrorAction SilentlyContinue
    if (-not $nodeCmd) {
        Write-Row 'Missing' 'Node.js 20+' '未找到 node'
    }
    else {
        $nodeOut = (& node -v 2>&1 | Out-String).Trim()
        if ($nodeOut -match 'v(\d+)') {
            $major = [int]$Matches[1]
            if ($nodeCmd.Source -like '*\.workbuddy\binaries\node*') {
                # 会话临时 PATH 会遮蔽系统里已装好的 Node：查用户/系统级 PATH 里是否有真实 node.exe
                $sysNode = @(([Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')) -split ';' |
                            Where-Object { $_ -and (Test-Path (Join-Path $_ 'node.exe')) } | Select-Object -First 1)
                if ($sysNode.Count -gt 0) {
                    Write-Row 'OK' 'Node.js 20+' "已安装于 $($sysNode[0])（系统 PATH）；当前会话被工具自带 node 遮蔽，重开终端即可用"
                }
                else {
                    Write-Row 'Warn' 'Node.js 20+' "当前 node 来自 WorkBuddy 会话临时 PATH（$nodeOut），普通 PowerShell 里 npm 不可用；需装 Node.js 22 LTS，见手册 1.3 节"
                }
            }
            elseif ($major -ge 20) { Write-Row 'OK' 'Node.js 20+' $nodeOut }
            else { Write-Row 'Missing' 'Node.js 20+' "当前 $nodeOut，需 20 以上" }
        }
        else { Write-Row 'Warn' 'Node.js 20+' "node 可用（$nodeOut）" }
    }

    $condaCmd = Get-Command conda -ErrorAction SilentlyContinue
    if (-not $condaCmd) {
        # 已安装但没跑 conda init powershell 的情况：按常见安装根探测（支持任意盘符）
        $condaBases = @()
        if ($env:CONDA_EXE) { $condaBases += (Split-Path -Parent (Split-Path -Parent $env:CONDA_EXE)) }
        foreach ($condaDrive in (Get-PSDrive -PSProvider FileSystem -ErrorAction SilentlyContinue)) {
            foreach ($condaDirName in @('Anaconda', 'Anaconda3', 'Miniconda3', 'miniconda3', 'ProgramData\Anaconda3', 'ProgramData\miniconda3')) {
                $condaBases += (Join-Path $condaDrive.Root $condaDirName)
            }
        }
        $foundBase = $condaBases | Where-Object { $_ -and (Test-Path (Join-Path $_ 'Scripts\conda.exe')) } | Select-Object -First 1
        if ($foundBase) {
            $foundPy = Join-Path $foundBase 'envs\verbot\python.exe'
            if (Test-Path $foundPy) {
                Write-Row 'OK' 'Conda / verbot' "verbot 环境已存在（$foundPy）；脚本按路径调用，不要求 conda 在 PATH"
            }
            else {
                Write-Row 'Warn' 'Conda / verbot' "conda 已装于 $foundBase，但缺 verbot 环境；用 'Anaconda PowerShell Prompt' 执行 conda env create -f ai-python/environment.yml"
            }
        }
        else {
            Write-Row 'Missing' 'Miniconda / verbot' '未找到 conda，需安装 Anaconda / Miniconda 并创建 verbot 环境'
        }
    }
    else {
        $envs = (& conda env list 2>&1 | Out-String)
        if ($envs -match '(?m)^\s*verbot\s') { Write-Row 'OK' 'Conda / verbot' 'conda 环境 verbot 已存在' }
        else { Write-Row 'Missing' 'Conda / verbot' 'conda 可用但缺少 verbot 环境，执行 conda env create -f ai-python/environment.yml' }
    }

    if (Get-Command mysql.exe -ErrorAction SilentlyContinue) {
        Write-Row 'OK' 'mysql.exe（可选）' 'setup-demo.ps1 / verify-p1-env.ps1 可直接运行'
    }
    else {
        Write-Row 'Warn' 'mysql.exe（可选）' 'setup-demo.ps1 / verify-db.ps1 / verify-p1-env.ps1 需要本机 mysql.exe；纯 Docker 方案可用 finalize-fresh-db.ps1 替代'
    }

    # ---------- B. 密钥 / 环境变量 ----------
    Write-Head 'B. 密钥与环境变量（只判断存在性）'

    $envMap = Get-DotEnvMap -Path $DotEnv
    if (-not (Test-Path -LiteralPath $DotEnv)) {
        Write-Row 'Missing' 'ai-python/.env' '文件不存在，请从 .env.example 复制'
    }
    else {
        Write-Row 'OK' 'ai-python/.env' '存在（71 项本地配置）'
    }

    foreach ($name in 'DASHSCOPE_API_KEY', 'JWT_SECRET') {
        $fromEnv = Get-EnvValue -Name $name
        $fromFile = if ($envMap.ContainsKey($name)) { $envMap[$name] } else { '' }
        if ($fromEnv) { Write-Row 'OK' $name '已由系统环境变量注入' }
        elseif ($fromFile) { Write-Row 'OK' $name '在 ai-python/.env 中已填写' }
        else { Write-Row 'Missing' $name '缺失，运行本脚本 -Configure 补齐' }
    }

    $ikEnv  = Get-EnvValue -Name 'INTERNAL_KEY'
    $ikFile = if ($envMap.ContainsKey('INTERNAL_KEY')) { $envMap['INTERNAL_KEY'] } else { '' }
    $ik     = if ($ikEnv) { $ikEnv } else { $ikFile }
    if ($ik) { Write-Row 'OK' 'INTERNAL_KEY (Python)' '已有值' }
    else { Write-Row 'Missing' 'INTERNAL_KEY (Python)' '.env 与环境变量都为空' }

    $jik = Get-EnvValue -Name 'VERBOT_INTERNAL_KEY'
    if (-not $jik) {
        Write-Row 'Missing' 'VERBOT_INTERNAL_KEY' 'Java 侧回调密钥缺失，必须与 INTERNAL_KEY 同值'
    }
    elseif ($ik -and $jik -ne $ik) {
        Write-Row 'Missing' 'VERBOT_INTERNAL_KEY' '与 INTERNAL_KEY 不一致，Java 回调会被拒绝'
    }
    else {
        Write-Row 'OK' 'VERBOT_INTERNAL_KEY' '已设置且与 Python 侧一致'
    }

    $mailUser = Get-EnvValue -Name 'VERBOT_MAIL_USERNAME'
    $mailCode = Get-EnvValue -Name 'VERBOT_MAIL_AUTH_CODE'
    if (-not $mailCode) { $mailCode = Get-EnvValue -Name 'QQ_Mail' }
    if ($mailUser -and $mailCode) { Write-Row 'OK' '邮箱验证码（可选）' '账号与授权码均已配置' }
    else { Write-Row 'Warn' '邮箱验证码（可选）' '未配置，邮箱验证码登录不可用；不影响其余功能' }

    # ---------- C. 配置一致性 ----------
    Write-Head 'C. 配置文件与初始化脚本'

    $feMap = Get-DotEnvMap -Path $FeDotEnv
    if (Test-Path -LiteralPath $FeDotEnv) {
        $api = if ($feMap.ContainsKey('VITE_API_BASE_URL')) { $feMap['VITE_API_BASE_URL'] } else { '' }
        if ($api -match ':8080') { Write-Row 'Missing' 'frontend/.env' 'VITE_API_BASE_URL 仍指向 8080，应改为 http://localhost:8082' }
        else { Write-Row 'OK' 'frontend/.env' '存在且端口无 8080 旧值' }
    }
    else {
        Write-Row 'OK' 'frontend/.env' '未创建（开发期 Vite 已代理 /api 与 /ws，无需创建）'
    }

    $rootSql = @(Get-ChildItem -Path (Join-Path $RepoRoot 'database') -Filter '*.sql' -File | Select-Object -ExpandProperty Name)
    $allowed = @('schema.sql', 'seed.sql')
    $extraSql = @($rootSql | Where-Object { $allowed -notcontains $_ })
    if ($extraSql.Count -gt 0) {
        Write-Row 'Missing' 'database/ 根目录' "混入历史脚本：$($extraSql -join ', ')；会破坏 Docker 初始化顺序"
    }
    else {
        Write-Row 'OK' 'database/ 根目录' "仅 $($rootSql -join ' / ')（符合字典序要求）"
    }

    $migCount = @(Get-ChildItem -Path (Join-Path $RepoRoot 'database\migrations') -Filter '*.sql' -File).Count
    Write-Row 'Info' '迁移脚本' "migrations/ 共 $migCount 个，由 dev.ps1 start 自动应用"

    # ---------- D. 端口 ----------
    Write-Head 'D. 服务端口（未监听只作提示）'
    $ports = @(
        @{ Name = 'MySQL';        Port = 3307 },
        @{ Name = 'Redis';        Port = 6380 },
        @{ Name = 'RedisInsight'; Port = 8002 },
        @{ Name = 'Java';         Port = 8082 },
        @{ Name = 'FastAPI';      Port = 8000 },
        @{ Name = 'Vue';          Port = 5175 }
    )
    foreach ($p in $ports) {
        if (Test-Port -Port $p.Port) { Write-Row 'OK' ("{0} :{1}" -f $p.Name, $p.Port) '已监听' }
        else { Write-Row 'Info' ("{0} :{1}" -f $p.Name, $p.Port) '未启动' }
    }

    # ---------- 汇总 ----------
    Write-Head '汇总'
    $c = $script:Counts
    Write-Host ("通过 {0} / 缺失 {1} / 警告 {2} / 提示 {3}" -f $c.OK, $c.Missing, $c.Warn, $c.Info) -ForegroundColor $(if ($c.Missing -eq 0) { 'Green' } else { 'Red' })
    if ($c.Missing -gt 0) {
        Write-Host '下一步：按上面「缺失」项安装工具 / 补齐密钥，再运行一次 -Check。' -ForegroundColor Yellow
        Write-Host '        手动安装步骤见 doc/环境恢复-重装系统.md' -ForegroundColor DarkGray
        exit 1
    }
    Write-Host '工具链与密钥已就绪。可执行 .\scripts\dev.ps1 start 重建 MySQL / Redis。' -ForegroundColor Green
    exit 0
}

# ============================================================================
# -Configure：只写用户级环境变量，不改动仓库内任何文件
# ============================================================================
Write-Head 'Verbot 用户级环境变量配置（不打印任何密钥值）'

$envMap = Get-DotEnvMap -Path $DotEnv
$count = 0

# 1) VERBOT_INTERNAL_KEY 必须与 Python 侧 INTERNAL_KEY 完全一致
$ik = Get-EnvValue -Name 'INTERNAL_KEY'
if (-not $ik) { $ik = if ($envMap.ContainsKey('INTERNAL_KEY')) { $envMap['INTERNAL_KEY'] } else { '' } }
if (-not $ik) {
    Write-Host '[错误] ai-python/.env 中 INTERNAL_KEY 为空，无法保证 Java / Python 回调密钥一致。' -ForegroundColor Red
    Write-Host '       请先从 .env.example 复制并设置一个随机长串，再运行本脚本。' -ForegroundColor DarkGray
    exit 1
}
$existing = Get-EnvValue -Name 'VERBOT_INTERNAL_KEY'
if ($existing -eq $ik -and -not $Force) {
    Write-Host '[跳过] VERBOT_INTERNAL_KEY 已与 .env 的 INTERNAL_KEY 一致。' -ForegroundColor DarkGray
}
else {
    Set-UserEnv -Name 'VERBOT_INTERNAL_KEY' -Value $ik
    Write-Host '[已设置] VERBOT_INTERNAL_KEY（与 Python 侧同值）' -ForegroundColor Green
    $count++
}

# 2) JWT_SECRET：Java 与 Python 共用；已有值不覆盖，避免使旧 Token 集体失效
if ((Get-EnvValue -Name 'JWT_SECRET') -and -not $Force) {
    Write-Host '[跳过] JWT_SECRET 已存在。' -ForegroundColor DarkGray
}
else {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    $hex = -join ($bytes | ForEach-Object { $_.ToString('x2') })
    Set-UserEnv -Name 'JWT_SECRET' -Value $hex
    Write-Host '[已设置] JWT_SECRET（新生成 64 位随机串，值不打印）' -ForegroundColor Green
    $count++
}

# 3) DASHSCOPE_API_KEY：优先用参数，其次保留已有值，最后才交互输入
if ((Get-EnvValue -Name 'DASHSCOPE_API_KEY') -and -not $Force) {
    Write-Host '[跳过] DASHSCOPE_API_KEY 已存在。' -ForegroundColor DarkGray
}
else {
    $key = $DashscopeKey
    if (-not $key) {
        Write-Host '请输入阿里云百炼 API Key（输入不回显，直接回车可稍后再配）：' -ForegroundColor Cyan
        $sec = Read-Host -AsSecureString
        if ($sec.Length -gt 0) { $key = (Convert-SecureToPlain -Secure $sec).Trim() }
    }
    if ($key) {
        Set-UserEnv -Name 'DASHSCOPE_API_KEY' -Value $key
        Write-Host '[已设置] DASHSCOPE_API_KEY（值不打印）' -ForegroundColor Green
        $count++
    }
    else {
        Write-Host '[跳过] DASHSCOPE_API_KEY 未提供；AI 对话会在调用模型时报缺少密钥。' -ForegroundColor Yellow
    }
}

# 4) 邮箱验证码（可选，只有传参才写）
if ($MailUsername) {
    Set-UserEnv -Name 'VERBOT_MAIL_USERNAME' -Value $MailUsername
    Write-Host '[已设置] VERBOT_MAIL_USERNAME' -ForegroundColor Green
    $count++
}
if ($MailAuthCode) {
    Set-UserEnv -Name 'VERBOT_MAIL_AUTH_CODE' -Value $MailAuthCode
    Write-Host '[已设置] VERBOT_MAIL_AUTH_CODE（值不打印）' -ForegroundColor Green
    $count++
}
if (-not $MailUsername -or -not $MailAuthCode) {
    Write-Host '[提示] 邮箱验证码未配置。需要时用 -MailUsername / -MailAuthCode 重跑，或单独设置 QQ_Mail。' -ForegroundColor DarkGray
}

Write-Host ''
Write-Host ("本次写入 {0} 项用户级环境变量。请重开终端，再运行 -Check 验证。" -f $count) -ForegroundColor Green
Write-Host '注意：ai-python/.env 中 DASHSCOPE_API_KEY / JWT_SECRET 保持留空即可，系统环境变量优先级更高。' -ForegroundColor DarkGray
exit 0
