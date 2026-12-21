<#
.SYNOPSIS
    Verbot 开发栈一键启停（依赖容器 + Java 后端 + 前端，可选 Python）

.DESCRIPTION
    把「起本地环境」需要的几步收敛成一条命令：
      1. MySQL(3307) / Redis(6380)   —— 委托 dev.ps1 用 docker compose 拉起
      2. Java 后端(8082)             —— mvn spring-boot:run
      3. 前端(5175)                  —— npm run dev
      4. Python AI(8000)             —— 仅在 -WithAi 时启动，需要 conda 环境 verbot

    每个应用进程的 pid 与日志落在 .run/ 下，stop 时按 pid 结束整棵进程树
    （mvn / npm 都会再 fork 子进程，只杀父进程会留下 java / node 占端口）。

.PARAMETER Action
    start   启动（已在监听的端口会跳过，可重复执行）
    stop    停止应用进程（容器默认保留，加 -All 一并停）
    restart 先 stop 再 start
    status  查看各端口与 pid 状态
    logs    跟踪指定服务的日志（Ctrl+C 退出）

.PARAMETER WithAi
    同时启动 Python FastAPI(:8000)。优先用 conda 环境 verbot；
    本机没装 conda 时回退到 PATH 里的 uvicorn。

.PARAMETER All
    stop 时连同 MySQL / Redis 容器一起停（数据保留）。

.PARAMETER MysqlPassword
    传给 Java 后端的 MySQL 密码，默认 verbot123（与 scripts/docker-compose.yml
    的 MYSQL_ROOT_PASSWORD 一致）。当前 shell 若已有同名环境变量会覆盖配置默认值，
    本脚本显式指定，避免「密码对了却连不上」的误判。

.EXAMPLE
    .\stack.ps1 start
    .\stack.ps1 start -WithAi
    .\stack.ps1 status
    .\stack.ps1 logs -Service java
    .\stack.ps1 stop -All

.NOTES
    日志：.run\logs\<服务>.out.log / .err.log
    pid ：.run\<服务>.pid
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('start', 'stop', 'restart', 'status', 'logs')]
    [string]$Action = 'status',

    [Parameter()]
    [ValidateSet('java', 'web', 'ai')]
    [string]$Service = 'java',

    [switch]$WithAi,

    [switch]$All,

    [string]$MysqlPassword = 'verbot123'
)

$ErrorActionPreference = 'Stop'

$Root    = Split-Path -Parent $PSScriptRoot
$RunDir  = Join-Path $Root '.run'
$LogDir  = Join-Path $RunDir 'logs'
$JavaDir = Join-Path $Root 'backend-java'
$FeDir   = Join-Path $Root 'frontend'
$PyDir   = Join-Path $Root 'ai-python'

function Write-Head($text) {
    Write-Host ''
    Write-Host "=== $text ===" -ForegroundColor Cyan
}

function Test-Port {
    param([int]$Port, [int]$TimeoutMs = 800)
    # 只探 IPv4 回环会漏判：Vite 绑定 host:'localhost' 时只监听 ::1，
    # 于是 127.0.0.1 连不上但浏览器能打开。两个回环地址都试一遍；
    # 注意 TcpClient 无参构造固定是 IPv4 家族，连 ::1 必须显式指定 IPv6。
    foreach ($addr in @('127.0.0.1', '::1')) {
        $family = if ($addr.Contains(':')) {
            [System.Net.Sockets.AddressFamily]::InterNetworkV6
        }
        else {
            [System.Net.Sockets.AddressFamily]::InterNetwork
        }
        $client = New-Object System.Net.Sockets.TcpClient -ArgumentList $family
        try {
            $iar = $client.BeginConnect($addr, $Port, $null, $null)
            if ($iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)) {
                $client.EndConnect($iar)
                return $true
            }
        }
        catch { }
        finally { $client.Close() }
    }
    return $false
}

function Wait-Port {
    param([int]$Port, [int]$TimeoutSec = 120, [string]$Name = '')
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        if (Test-Port -Port $Port) { return $true }
        Start-Sleep -Milliseconds 700
    }
    Write-Host ("[警告] {0} :{1} 在 {2} 秒内未就绪。" -f $Name, $Port, $TimeoutSec) -ForegroundColor Yellow
    return $false
}

function Get-PidFile { param([string]$Name) Join-Path $RunDir "$Name.pid" }

function Get-LivePid {
    param([string]$Name)
    $pidFile = Get-PidFile -Name $Name
    if (-not (Test-Path $pidFile)) { return $null }
    $raw = (Get-Content $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if (-not $raw) { return $null }
    $procId = 0
    if (-not [int]::TryParse($raw, [ref]$procId)) { return $null }
    if (Get-Process -Id $procId -ErrorAction SilentlyContinue) { return $procId }
    return $null
}

function Start-App {
    param(
        [string]$Name,
        [int]$Port,
        [string]$WorkDir,
        [string]$Exe,
        [string[]]$Arguments,
        [hashtable]$Env = @{}
    )

    if (Test-Port -Port $Port) {
        $existing = Get-LivePid -Name $Name
        if ($existing) {
            Write-Host ("[跳过] {0} 已在运行（pid={1}，:{2}）" -f $Name, $existing, $Port) -ForegroundColor DarkGray
        }
        else {
            Write-Host ("[跳过] {0} :{1} 已被占用，但不是本脚本启动的（stop 不会杀它）" -f $Name, $Port) -ForegroundColor Yellow
        }
        return
    }

    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
    $outLog = Join-Path $LogDir "$Name.out.log"
    $errLog = Join-Path $LogDir "$Name.err.log"

    # 子进程继承当前 shell 的环境变量，先临时改掉再还原，
    # 避免把本进程的环境污染给后续操作。
    $backup = @{}
    foreach ($k in $Env.Keys) {
        $backup[$k] = [Environment]::GetEnvironmentVariable($k, 'Process')
        [Environment]::SetEnvironmentVariable($k, [string]$Env[$k], 'Process')
    }

    try {
        $proc = Start-Process -FilePath $Exe -ArgumentList $Arguments -WorkingDirectory $WorkDir `
            -RedirectStandardOutput $outLog -RedirectStandardError $errLog `
            -WindowStyle Hidden -PassThru
    }
    catch {
        Write-Host ("[错误] {0} 启动失败：{1}" -f $Name, $_.Exception.Message) -ForegroundColor Red
        return
    }
    finally {
        foreach ($k in $backup.Keys) {
            [Environment]::SetEnvironmentVariable($k, $backup[$k], 'Process')
        }
    }

    Set-Content -Path (Get-PidFile -Name $Name) -Value $proc.Id -Encoding ascii
    Write-Host ("[启动] {0} pid={1} :{2}  日志 .run\logs\{0}.out.log" -f $Name, $proc.Id, $Port) -ForegroundColor Green
}

function Stop-App {
    param([string]$Name, [int]$Port)

    $procId = Get-LivePid -Name $Name
    $pidFile = Get-PidFile -Name $Name

    if (-not $procId) {
        if (Test-Path $pidFile) { Remove-Item $pidFile -Force -ErrorAction SilentlyContinue }
        # pid 丢了但端口还占着，说明是别的进程，不动它，只提示
        if (Test-Port -Port $Port) {
            Write-Host ("[警告] {0} 没有 pid 记录，但 :{1} 仍被占用（非本脚本启动，请自行确认）" -f $Name, $Port) -ForegroundColor Yellow
        }
        else {
            Write-Host ("[跳过] {0} 未运行" -f $Name) -ForegroundColor DarkGray
        }
        return
    }

    # /T 连同子进程一起杀：mvn -> java、npm -> node，只杀父进程会留端口
    & taskkill /PID $procId /T /F *> $null
    Start-Sleep -Milliseconds 600
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
    if (Test-Port -Port $Port) {
        Write-Host ("[警告] {0} 已结束进程，但 :{1} 仍在监听（可能是别的实例）" -f $Name, $Port) -ForegroundColor Yellow
    }
    else {
        Write-Host ("[停止] {0}（pid={1}）" -f $Name, $procId) -ForegroundColor Green
    }
}

function Resolve-Command {
    param([string]$Name, [string]$Hint, [string[]]$Fallbacks = @())
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if (-not $cmd) {
        # 重装系统后 PATH 可能还没刷新，或 Node/Maven 装在非默认盘且没写进 PATH。
        # 这时按绝对路径兜底，避免整个 start 流程因「命令找不到」直接退出。
        foreach ($candidate in $Fallbacks) {
            if ($candidate -and (Test-Path -LiteralPath $candidate)) {
                $cmd = [pscustomobject]@{ Source = $candidate }
                Write-Host ("[信息] {0} 不在 PATH，改用 {1}" -f $Name, $candidate) -ForegroundColor DarkGray
                break
            }
        }
    }
    if (-not $cmd) {
        Write-Host ("[错误] 未找到 {0}，{1}" -f $Name, $Hint) -ForegroundColor Red
        exit 1
    }
    return $cmd.Source
}

function Invoke-Dev {
    param([string]$DevAction)
    # dev.ps1 里调的是原生 docker，进度信息走 stderr（如 "Container ... Running"）。
    # 本脚本 $ErrorActionPreference='Stop'，一旦调用方把输出重定向/合并到管道，
    # 这些 stderr 会被当成错误中断整个流程，所以这里临时放宽到 Continue。
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        # Out-Host 让 dev.ps1 的输出直接上台面，不混进本函数的返回值，
        # 否则返回值会变成「输出行 + 退出码」的数组，判断退出码就失真了。
        & (Join-Path $PSScriptRoot 'dev.ps1') $DevAction | Out-Host
        return $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
    }
}

function Show-Status {
    Write-Head '应用状态'
    $targets = @(
        @{ Name = 'java'; Port = 8082; Note = 'Java 后端' },
        @{ Name = 'web';  Port = 5175; Note = '前端开发服务器' },
        @{ Name = 'ai';   Port = 8000; Note = 'Python FastAPI' }
    )
    foreach ($t in $targets) {
        $ok = Test-Port -Port $t.Port
        $procId = Get-LivePid -Name $t.Name
        $mark = if ($ok) { '[ 已监听 ]' } else { '[ 未启动 ]' }
        $color = if ($ok) { 'Green' } else { 'DarkGray' }
        Write-Host ("{0} {1,-5} {2,-16} pid={3}" -f $mark, $t.Port, $t.Note, ($(if ($procId) { $procId } else { '-' }))) -ForegroundColor $color
    }
}

switch ($Action) {
    'start' {
        New-Item -ItemType Directory -Force -Path $RunDir | Out-Null

        Write-Head '依赖服务（MySQL / Redis）'
        $devCode = Invoke-Dev -DevAction 'start'
        if ($devCode -ne 0) {
            Write-Host '[错误] 依赖服务启动失败，已中止。' -ForegroundColor Red
            exit 1
        }

        Write-Head 'Java 后端'
        if ($env:MYSQL_PASSWORD -and $env:MYSQL_PASSWORD -ne $MysqlPassword) {
            Write-Host ("[提示] 当前 shell 的 MYSQL_PASSWORD={0} 会覆盖配置默认值，本次按 {1} 启动。" -f $env:MYSQL_PASSWORD, $MysqlPassword) -ForegroundColor Yellow
        }
        $mvn = Resolve-Command -Name 'mvn.cmd' -Hint 'Maven 未在 PATH 中。' `
            -Fallbacks @($env:VERBOT_MVN, 'D:\apache-maven-3.9.16\bin\mvn.cmd')
        # 显式锁定 server.port：某些宿主会话（IDE / Agent 终端）会注入 SERVER_PORT
        # 之类的变量，把 application.yml 的 8082 顶成随机高端口并导致启动失败。
        # spring-boot.run.arguments 走命令行参数，优先级高于 system property / 环境变量。
        Start-App -Name 'java' -Port 8082 -WorkDir $JavaDir -Exe $mvn `
            -Arguments @('spring-boot:run', '-q', '-Dspring-boot.run.arguments=--server.port=8082') `
            -Env @{ MYSQL_PASSWORD = $MysqlPassword; MYSQL_HOST = 'localhost'; MYSQL_PORT = '3307'; SPRING_PROFILES_ACTIVE = 'dev' }
        Wait-Port -Port 8082 -TimeoutSec 120 -Name 'java' | Out-Null

        Write-Head '前端'
        $npm = Resolve-Command -Name 'npm.cmd' -Hint 'Node.js 未安装或不在 PATH 中。' `
            -Fallbacks @($env:VERBOT_NPM, 'D:\Nodejs\npm.cmd', 'C:\Program Files\nodejs\npm.cmd', (Join-Path $env:LOCALAPPDATA 'Programs\nodejs\npm.cmd'))
        Start-App -Name 'web' -Port 5175 -WorkDir $FeDir -Exe $npm -Arguments @('run', 'dev')
        Wait-Port -Port 5175 -TimeoutSec 60 -Name 'web' | Out-Null

        if ($WithAi) {
            Write-Head 'Python AI'
            # 直接调 conda 环境里的 python.exe，而不是 conda activate / conda run：
            # 本机 conda 的基座并不在 PATH 上（没有 conda.exe，也没有 profile 注册），
            # 只有 ~\.conda\envs 下的环境目录，所以按「环境路径」找比按命令找可靠。
            # 可用环境变量 VERBOT_PYTHON 显式指定解释器。
            $candidates = @(
                $env:VERBOT_PYTHON,
                (Join-Path $env:USERPROFILE '.conda\envs\verbot\python.exe'),
                (Join-Path $env:USERPROFILE 'miniconda3\envs\verbot\python.exe'),
                (Join-Path $env:USERPROFILE 'anaconda3\envs\verbot\python.exe'),
                'C:\ProgramData\miniconda3\envs\verbot\python.exe',
                'C:\ProgramData\anaconda3\envs\verbot\python.exe'
            ) + @(
                # conda 可能装在任意盘符（如 E:\Anaconda），envs_dirs 首位未必是 ~\.conda\envs
                if ($env:CONDA_EXE) { Join-Path (Split-Path -Parent (Split-Path -Parent $env:CONDA_EXE)) 'envs\verbot\python.exe' }
                foreach ($condaDrive in (Get-PSDrive -PSProvider FileSystem -ErrorAction SilentlyContinue)) {
                    foreach ($condaDirName in @('Anaconda', 'Anaconda3', 'Miniconda3', 'miniconda3', 'ProgramData\Anaconda3', 'ProgramData\miniconda3')) {
                        Join-Path $condaDrive.Root (Join-Path $condaDirName 'envs\verbot\python.exe')
                    }
                }
            )
            $envPy = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1

            if ($envPy) {
                Write-Host ("[信息] 使用 Python: {0}" -f $envPy) -ForegroundColor DarkGray
                Start-App -Name 'ai' -Port 8000 -WorkDir $PyDir -Exe $envPy `
                    -Arguments @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000')
            }
            else {
                $conda = Get-Command 'conda.exe' -ErrorAction SilentlyContinue
                if ($conda) {
                    Start-App -Name 'ai' -Port 8000 -WorkDir $PyDir -Exe $conda.Source `
                        -Arguments @('run', '-n', 'verbot', '--no-capture-output', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000')
                }
                else {
                    $uvicorn = Resolve-Command -Name 'uvicorn.exe' -Hint '没找到 verbot 环境的 python、conda 或 uvicorn；用 VERBOT_PYTHON 指定解释器。'
                    Start-App -Name 'ai' -Port 8000 -WorkDir $PyDir -Exe $uvicorn `
                        -Arguments @('app.main:app', '--host', '127.0.0.1', '--port', '8000')
                }
            }
            Wait-Port -Port 8000 -TimeoutSec 60 -Name 'ai' | Out-Null
        }

        Show-Status
        Write-Host ''
        Write-Host '提示：stop 只停应用进程；要连容器一起停用 .\stack.ps1 stop -All' -ForegroundColor DarkGray
    }
    'stop' {
        Write-Head '停止应用进程'
        Stop-App -Name 'web' -Port 5175
        Stop-App -Name 'java' -Port 8082
        Stop-App -Name 'ai' -Port 8000
        if ($All) {
            Write-Head '停止依赖服务'
            Invoke-Dev -DevAction 'stop' | Out-Null
        }
        Show-Status
    }
    'restart' {
        & $PSCommandPath stop
        Start-Sleep -Seconds 1
        & $PSCommandPath start
    }
    'status' {
        Show-Status
        Write-Head '依赖服务'
        Invoke-Dev -DevAction 'status' | Out-Null
    }
    'logs' {
        $file = Join-Path $LogDir "$Service.out.log"
        if (-not (Test-Path $file)) {
            Write-Host ("[错误] 没有 {0} 的日志，先执行 .\stack.ps1 start" -f $Service) -ForegroundColor Red
            exit 1
        }
        Write-Host ("跟踪 {0}（Ctrl+C 退出）" -f $file) -ForegroundColor DarkGray
        Get-Content -Path $file -Tail 40 -Wait
    }
}