<#
.SYNOPSIS
    Verbot 全局语音唤醒守护的启停（start / stop / status）

.DESCRIPTION
    唤醒守护是一个常驻进程（``python -m app.wake_cli run``），它独占麦克风、
    持续做流式识别，命中「你好沃博特」后把指令写 Redis，必要时再兜底调
    Java 的 ``POST /api/v1/internal/wake/execute`` 建任务。

    本脚本只负责进程生命周期，不做任何识别：
      1. start  先打开 Redis 开关（``verbot:wake:enabled``），再拉起进程
      2. stop   先关开关（避免残留「开关开着但没人听」），再结束进程
      3. status 打印开关 + 守护实际状态（监听中 / 已停止 / 麦克风被占用 / 异常）

    默认不启用：开机不会自动跑，只有显式 ``start`` 才开始监听。
    需要开机自启请自行建计划任务，见 doc/电子规划/p4/唤醒守护运维.md。

.PARAMETER Action
    start   打开开关并后台启动守护（已在运行则跳过）
    stop    关闭开关并结束守护（不会动 Java / 前端 / Python API）
    status  查看开关、守护状态与可调参数（不启动任何东西）
    logs    跟踪守护日志（Ctrl+C 退出）

.PARAMETER FallbackUrl
    契约 B 兜底地址（写进子进程的 VERBOT_WAKE_FALLBACK_URL），默认沿用当前环境。
    例：http://127.0.0.1:8082

.PARAMETER UserId
    兜底建任务的 user_id（VERBOT_WAKE_USER_ID），必须真实存在。

.PARAMETER AgentId
    兜底建任务的 agent_id（VERBOT_WAKE_AGENT_ID），必须属于 UserId。

.EXAMPLE
    .\wake-daemon.ps1 start
    .\wake-daemon.ps1 start -FallbackUrl http://127.0.0.1:8082 -UserId 1 -AgentId 1
    .\wake-daemon.ps1 status
    .\wake-daemon.ps1 logs
    .\wake-daemon.ps1 stop

.NOTES
    pid ：.run\wake.pid
    日志：.run\logs\wake.out.log / .run\logs\wake.err.log
    状态：.run\wake.state.json（由守护自己写，status 读它判断三态）
    麦克风同一时刻只能被一路程序占用：浏览器录音 / 其它 ASR 程序在跑时必须先停。
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('start', 'stop', 'status', 'logs')]
    [string]$Action = 'status',

    [string]$FallbackUrl = '',

    [int]$UserId = 0,

    [int]$AgentId = 0,

    # 部署 env（默认自动查找个人安装包 .env / 仓库 deploy\.env）
    [string]$EnvFile = ''
)

$ErrorActionPreference = 'Stop'

$Root      = Split-Path -Parent $PSScriptRoot
$RunDir    = Join-Path $Root '.run'
$LogDir    = Join-Path $RunDir 'logs'
$PyDir     = Join-Path $Root 'ai-python'
$PidFile   = Join-Path $RunDir 'wake.pid'
$StateFile = Join-Path $RunDir 'wake.state.json'
$OutLog    = Join-Path $LogDir 'wake.out.log'
$ErrLog    = Join-Path $LogDir 'wake.err.log'
$Name      = 'wake'

# 唤醒守护是宿主机进程：必须使用部署 .env 里的 Redis 端口/密码与模型 Key，
# 否则会连到默认 6379 / 缺 ASR 密钥。进程环境变量优先级高于 ai-python/.env。
function Import-DeployEnv([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return }
    foreach ($line in Get-Content -LiteralPath $Path -Encoding UTF8) {
        if ($line -match '^\s*#' -or $line -notmatch '=') { continue }
        $pair = $line -split '=', 2
        $key = $pair[0].Trim()
        if (-not $key) { continue }
        $value = $pair[1].Trim().Trim('"').Trim("'")
        [Environment]::SetEnvironmentVariable($key, $value, 'Process')
    }
    if ($env:VERBOT_REDIS_PORT) { $env:REDIS_PORT = $env:VERBOT_REDIS_PORT }
    if (-not $env:REDIS_HOST) { $env:REDIS_HOST = '127.0.0.1' }
    if (-not $env:REDIS_DB) { $env:REDIS_DB = '0' }
    if ($env:VERBOT_JAVA_PORT -and -not $env:VERBOT_WAKE_FALLBACK_URL) {
        $env:VERBOT_WAKE_FALLBACK_URL = "http://127.0.0.1:$($env:VERBOT_JAVA_PORT)"
    }
}

if (-not $EnvFile) {
    $EnvCandidates = @(
        (Join-Path $env:LOCALAPPDATA 'Programs\Verbot Personal\.env'),
        (Join-Path $Root 'deploy\.env'),
        (Join-Path $Root '.env')
    )
    $EnvFile = $EnvCandidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}
if ($EnvFile) { Import-DeployEnv -Path $EnvFile }

function Write-Head($text) {
    Write-Host ''
    Write-Host "=== $text ===" -ForegroundColor Cyan
}

function Resolve-Python {
    # 与 stack.ps1 同一套候选：本机 conda 基座不在 PATH，按「环境目录」找最可靠。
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
        # py launcher（本机 Python 3.14）：返回真实解释器路径，避免依赖固定安装盘符
        try {
            $resolved = (& py -3.14 -c "import sys;print(sys.executable)" 2>$null | Select-Object -First 1)
            if ($resolved -and (Test-Path $resolved.Trim())) { $resolved.Trim() }
        }
        catch { }
    )
    $found = $null
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    foreach ($candidate in ($candidates | Where-Object { $_ -and (Test-Path $_) })) {
        & $candidate -c "import sounddevice" *> $null
        if ($LASTEXITCODE -eq 0) { $found = $candidate; break }
    }
    $ErrorActionPreference = $prev
    if (-not $found) {
        Write-Host '[错误] 没找到装好 sounddevice 的 Python；用 VERBOT_PYTHON 指定解释器（py -3.14 -m pip install sounddevice）。' -ForegroundColor Red
        exit 1
    }
    return $found
}

function Get-LivePid {
    if (-not (Test-Path $PidFile)) { return $null }
    $raw = (Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
    if (-not $raw) { return $null }
    $procId = 0
    if (-not [int]::TryParse($raw, [ref]$procId)) { return $null }
    if (Get-Process -Id $procId -ErrorAction SilentlyContinue) { return $procId }
    return $null
}

function Read-WakeState {
    if (-not (Test-Path $StateFile)) { return $null }
    try {
        return (Get-Content $StateFile -Raw -Encoding UTF8 | ConvertFrom-Json)
    }
    catch { return $null }
}

function Invoke-Cli {
    param([string]$Python, [string[]]$Arguments)
    # 用 Out-String 收 stdout：CLI 的 status/run 都是单行 JSON，
    # 直接管道返回会变成「行数组」，调用方拼接时容易失真。
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    # -m app.wake_cli 依赖工作目录在 ai-python，否则 ModuleNotFoundError: No module named 'app'
    Push-Location $PyDir
    try {
        $output = & $Python -u @Arguments 2>&1 | Out-String
        return @{ Code = $LASTEXITCODE; Output = $output.Trim() }
    }
    finally {
        Pop-Location
        $ErrorActionPreference = $prev
    }
}

function Wait-WakeState {
    param([int]$TimeoutSec = 20)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        $state = Read-WakeState
        if ($state -and $state.state -in @('listening', 'busy', 'error')) { return $state }
        $live = Get-LivePid
        if (-not $live) { return $null }
        Start-Sleep -Milliseconds 500
    }
    return $null
}

function Show-Status {
    param([string]$Python)
    Write-Head '唤醒守护状态'
    $live = Get-LivePid
    $result = Invoke-Cli -Python $Python -Arguments @(
        '-m', 'app.wake_cli', 'status', '--state-file', $StateFile
    )
    if ($result.Code -ne 0) {
        Write-Host ("[错误] 读状态失败（Redis 没起？先 .\stack.ps1 start）`n{0}" -f $result.Output) -ForegroundColor Red
        return
    }
    $payload = $null
    try { $payload = $result.Output | ConvertFrom-Json } catch { }
    if (-not $payload) {
        Write-Host $result.Output
        return
    }

    $color = switch ($payload.state) {
        'listening' { 'Green' }
        'busy'      { 'Yellow' }
        'error'     { 'Red' }
        default     { 'DarkGray' }
    }
    Write-Host ("[状态] {0}" -f $payload.state_label) -ForegroundColor $color
    Write-Host ("[开关] enabled={0}  RedisKey={1}" -f $payload.enabled, $payload.redis_key) -ForegroundColor DarkGray
    Write-Host ("[进程] pid={0}  状态文件={1}" -f ($(if ($live) { $live } else { '-' })), $payload.state_file) -ForegroundColor DarkGray
    Write-Host ("[参数] cooldown={0}s confirm={1}次 静音={2}s 单句上限={3}s 应答延迟={4}s 应答词={5}" -f `
        $payload.config.cooldown_s, $payload.config.confirm_hits, `
        $payload.config.utterance_silence_s, $payload.config.utterance_max_s, `
        $payload.config.ack_delay_s, `
        $(if ([string]::IsNullOrEmpty($payload.config.reply_text)) { '（已关闭）' } else { $payload.config.reply_text })) -ForegroundColor DarkGray
    Write-Host ("[兜底] enabled={0} endpoint={1}" -f $payload.fallback.enabled, $payload.fallback.endpoint) -ForegroundColor DarkGray
    if ($payload.last) {
        Write-Host ("[最近] {0}" -f $payload.last.text) -ForegroundColor DarkGray
    }
}

function Start-Wake {
    New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

    $live = Get-LivePid
    if ($live) {
        Write-Host ("[跳过] 唤醒守护已在运行（pid={0}）" -f $live) -ForegroundColor DarkGray
        return
    }
    if (Test-Path $PidFile) { Remove-Item $PidFile -Force -ErrorAction SilentlyContinue }

    $python = Resolve-Python

    # 先开开关再起进程：守护只认 Redis 开关，进程在跑但开关是 0 等于没听。
    $enabled = Invoke-Cli -Python $python -Arguments @('-m', 'app.wake_cli', 'enable')
    if ($enabled.Code -ne 0) {
        Write-Host ("[错误] 打开唤醒开关失败（Redis 没起？）`n{0}" -f $enabled.Output) -ForegroundColor Red
        exit 1
    }
    Write-Host '[信息] Redis 开关已置 1（verbot:wake:enabled=1）' -ForegroundColor DarkGray

    # 兜底三要件：只在显式传参时覆盖，其余沿用当前环境（.env / shell 变量）
    $extra = @{}
    if ($FallbackUrl) { $extra['VERBOT_WAKE_FALLBACK_URL'] = $FallbackUrl }
    if ($UserId -gt 0) { $extra['VERBOT_WAKE_USER_ID'] = "$UserId" }
    if ($AgentId -gt 0) { $extra['VERBOT_WAKE_AGENT_ID'] = "$AgentId" }

    $backup = @{}
    foreach ($key in $extra.Keys) {
        $backup[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
        [Environment]::SetEnvironmentVariable($key, [string]$extra[$key], 'Process')
    }

    try {
        # -u：日志重定向到文件时 Python 默认全缓冲，不加 -u 会看到空日志。
        $proc = Start-Process -FilePath $python `
            -ArgumentList @('-u', '-m', 'app.wake_cli', 'run', '--state-file', $StateFile) `
            -WorkingDirectory $PyDir `
            -RedirectStandardOutput $OutLog -RedirectStandardError $ErrLog `
            -WindowStyle Hidden -PassThru
    }
    catch {
        Write-Host ("[错误] 唤醒守护启动失败：{0}" -f $_.Exception.Message) -ForegroundColor Red
        exit 1
    }
    finally {
        foreach ($key in $backup.Keys) {
            [Environment]::SetEnvironmentVariable($key, $backup[$key], 'Process')
        }
    }

    Set-Content -Path $PidFile -Value $proc.Id -Encoding ascii
    Write-Host ("[启动] 唤醒守护 pid={0}  日志 .run\logs\wake.out.log" -f $proc.Id) -ForegroundColor Green

    $state = Wait-WakeState -TimeoutSec 20
    if (-not $state) {
        Write-Host '[警告] 20 秒内没等到监听状态，看 .run\logs\wake.err.log' -ForegroundColor Yellow
    }
    elseif ($state.state -eq 'busy') {
        Write-Host ("[警告] 麦克风被占用：{0}" -f $state.error) -ForegroundColor Yellow
        Write-Host '       关掉浏览器录音 / 其它 ASR 程序后重新 start。' -ForegroundColor Yellow
    }
    elseif ($state.state -eq 'error') {
        Write-Host ("[错误] 守护异常：{0}" -f $state.error) -ForegroundColor Red
    }
}

function Stop-Wake {
    $python = Resolve-Python

    # 先关开关：即使后面 taskkill 失败，也不会留下「开关=1 但没人听」的残留状态。
    $disabled = Invoke-Cli -Python $python -Arguments @('-m', 'app.wake_cli', 'disable')
    if ($disabled.Code -eq 0) {
        Write-Host '[信息] Redis 开关已置 0（verbot:wake:enabled=0）' -ForegroundColor DarkGray
    }
    else {
        Write-Host ("[警告] 关闭开关失败（Redis 没起？），仍继续结束进程`n{0}" -f $disabled.Output) -ForegroundColor Yellow
    }

    $live = Get-LivePid
    if (-not $live) {
        Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
        Write-Host '[跳过] 唤醒守护未运行' -ForegroundColor DarkGray
        return
    }

    # 给守护 ~4 秒自己松手麦克风（_supervise 每 2 秒同步一次开关，stop() 会 join 线程）。
    $deadline = (Get-Date).AddSeconds(4)
    while ((Get-Date) -lt $deadline) {
        $state = Read-WakeState
        if ($state -and $state.state -eq 'stopped') { break }
        Start-Sleep -Milliseconds 400
    }

    # /T 杀整棵树：python -m 可能再 fork 子进程，只杀父进程会留麦克风句柄。
    & taskkill /PID $live /T /F *> $null
    Start-Sleep -Milliseconds 600
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
    Write-Host ("[停止] 唤醒守护（pid={0}）" -f $live) -ForegroundColor Green
}

switch ($Action) {
    'start' {
        Start-Wake
        Show-Status -Python (Resolve-Python)
    }
    'stop' {
        Stop-Wake
        Show-Status -Python (Resolve-Python)
    }
    'status' {
        Show-Status -Python (Resolve-Python)
    }
    'logs' {
        if (-not (Test-Path $OutLog)) {
            Write-Host '[错误] 没有唤醒日志，先执行 .\wake-daemon.ps1 start' -ForegroundColor Red
            exit 1
        }
        Write-Host ("跟踪 {0}（Ctrl+C 退出）" -f $OutLog) -ForegroundColor DarkGray
        Get-Content -Path $OutLog -Tail 40 -Wait
    }
}