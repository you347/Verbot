<#
.SYNOPSIS
    Verbot 本地 ASR（SenseVoice-Small）独立服务启停

.DESCRIPTION
    P4 Wave 1 · C 卡。本地语音识别跑在独立环境，端口 8092，绝不进 conda verbot。

    服务端是 %USERPROFILE%\verbot-asr\svc_server.py（P1 G0-7 已落地并验证），
    对外契约必须与 ai-python/app/services/asr.py 的本地分支一致：
        GET  /health                    -> {"status":"ok","model":...,"device":...}
        POST /v1/audio/transcriptions   multipart: file + model=sensevoice + language
    返回 JSON 的 text 字段（已剔除 <|zh|><|NEUTRAL|> 这类富文本标签）。

    torch / funasr 只允许存在于 micromamba 环境 verbot-asr。
    conda verbot 的口径（2026-10-31 裁定）：允许 torch 存在，但**必须且仅能由 silero-vad 引入**
    （VAD 走 onnxruntime，仍需要该包元数据）；一旦出现 funasr 或被别的包引入 torch，
    即违反 ADR D40。本脚本 check 会按此口径给通过/警告，但不擅自改动环境。

.PARAMETER Action
    check    检查前置条件（服务脚本、独立环境、依赖、端口、主环境是否被污染）
    start    后台启动并等待 /health 就绪（已健康则幂等跳过）
    stop     按 pid 结束整棵进程树
    restart  先 stop 再 start
    status   三态：未启动 / 启动中 / 健康
    logs     跟踪服务日志（Ctrl+C 退出）
    probe    用真实 wav/mp3 调一次 /v1/audio/transcriptions 验证契约

.PARAMETER Port
    监听端口，默认 8092（与 doc/电子规划/p4/P4落地设计.md §2.2 端口表一致）。

.PARAMETER Device
    SenseVoice 推理设备，默认 cuda；无可用显卡时用 -Device cpu。

.PARAMETER File
    probe 用的音频文件（wav / mp3 / m4a）。请用预录音频，避免本脚本占用麦克风。

.EXAMPLE
    .\local-asr.ps1 check
    .\local-asr.ps1 start
    .\local-asr.ps1 status
    .\local-asr.ps1 probe -File .\fixtures\hello.wav
    .\local-asr.ps1 stop

.NOTES
    日志：.run\logs\asr.out.log / .run\logs\asr.err.log
    pid ：.run\asr.pid
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('check', 'start', 'stop', 'restart', 'status', 'logs', 'probe')]
    [string]$Action = 'status',

    [int]$Port = 8092,

    [ValidateSet('cuda', 'cpu')]
    [string]$Device = 'cuda',

    [string]$File
)

$ErrorActionPreference = 'Stop'

$Root      = Split-Path -Parent $PSScriptRoot
$RunDir    = Join-Path $Root '.run'
$LogDir    = Join-Path $RunDir 'logs'
$AsrHome   = if ($env:VERBOT_ASR_HOME) { $env:VERBOT_ASR_HOME } else { Join-Path $env:USERPROFILE 'verbot-asr' }
$ServerPy  = Join-Path $AsrHome 'svc_server.py'
$EnvName   = 'verbot-asr'
$EnvDir    = Join-Path $env:USERPROFILE 'AppData\Roaming\mamba\envs\verbot-asr'
$Name      = 'asr'

function Write-Head($text) {
    Write-Host ''
    Write-Host "=== $text ===" -ForegroundColor Cyan
}

function Test-Port {
    param([int]$Port, [int]$TimeoutMs = 800)
    # 两个回环地址都探：服务若绑 ::1，只探 127.0.0.1 会误判成没起来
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

function Get-Health {
    param([int]$Port, [int]$TimeoutSec = 2)
    # 端口通 ≠ 模型加载完。只有 /health 返回 status=ok 才算健康
    try {
        $resp = Invoke-WebRequest -Uri ('http://127.0.0.1:{0}/health' -f $Port) -UseBasicParsing -TimeoutSec $TimeoutSec
        if ($resp.StatusCode -ne 200) { return $null }
        $body = $resp.Content
        if ($body -is [byte[]]) { $body = [System.Text.Encoding]::UTF8.GetString($body) }
        return ($body | ConvertFrom-Json)
    }
    catch { return $null }
}

function Wait-Health {
    param([int]$Port, [int]$TimeoutSec = 240)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    $start = Get-Date
    while ((Get-Date) -lt $deadline) {
        $h = Get-Health -Port $Port
        if ($h -and $h.status -eq 'ok') {
            return [pscustomobject]@{ Ok = $true; Seconds = [math]::Round(((Get-Date) - $start).TotalSeconds, 1); Health = $h }
        }
        Start-Sleep -Milliseconds 800
    }
    return [pscustomobject]@{ Ok = $false; Seconds = $TimeoutSec; Health = $null }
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

function Resolve-Mamba {
    $candidates = @(
        $env:VERBOT_MAMBA,
        (Join-Path $env:USERPROFILE 'AppData\Local\Programs\anaconda-desktop\resources\micromamba.exe'),
        'C:\Users\Lenovo\AppData\Local\Programs\anaconda-desktop\resources\micromamba.exe',
        (Join-Path $env:USERPROFILE '.local\bin\micromamba.exe')
    )
    foreach ($c in $candidates) {
        if ($c -and (Test-Path $c)) { return $c }
    }
    $cmd = Get-Command 'micromamba.exe' -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

function Get-AsrCommand {
    # 优先 micromamba run：它会补齐 env 的 PATH / DLL 目录；
    # 只有找不到 micromamba 时才退回直接调用环境内的 python.exe
    $mamba = Resolve-Mamba
    if ($mamba) {
        return @{ Exe = $mamba; Args = @('run', '-n', $EnvName, 'python', $ServerPy) }
    }
    $py = Join-Path $EnvDir 'python.exe'
    if (Test-Path $py) {
        return @{ Exe = $py; Args = @($ServerPy) }
    }
    return $null
}

function Test-Preconditions {
    $problems = @()
    if (-not (Test-Path $ServerPy)) {
        $problems += "缺少服务脚本：$ServerPy（P1 G0-7 产出的 svc_server.py，需先落地）"
    }
    if (-not (Test-Path $EnvDir)) {
        $problems += "缺少独立环境：$EnvDir（应创建 micromamba 环境 $EnvName，禁止装进 conda verbot）"
    }
    if (-not (Get-AsrCommand)) {
        $problems += '既没有 micromamba，也没有 verbot-asr 环境内的 python.exe'
    }
    return $problems
}

function Show-Status {
    Write-Head "本地 ASR（SenseVoice）: $Port"
    $portOpen = Test-Port -Port $Port
    $procId = Get-LivePid -Name $Name
    $health = Get-Health -Port $Port

    if ($health -and $health.status -eq 'ok') {
        Write-Host ("{0,-8} :{1}  pid={2}  model={3}  device={4}" -f '[ 健康 ]', $Port, ($(if ($procId) { $procId } else { '-' })), $health.model, $health.device) -ForegroundColor Green
        if ($health.PSObject.Properties.Name -contains 'cuda_available') {
            Write-Host ("          cuda_available={0}  device_name={1}" -f $health.cuda_available, $health.device_name) -ForegroundColor DarkGray
        }
    }
    elseif ($portOpen -or $procId) {
        $why = if ($portOpen) { '端口已监听，但 /health 未就绪（模型加载中）' } else { '进程存活，端口尚未监听（启动中）' }
        Write-Host ("{0,-8} :{1}  pid={2}  {3}" -f '[启动中]', $Port, ($(if ($procId) { $procId } else { '-' })), $why) -ForegroundColor Yellow
        if ($portOpen -and -not $procId) {
            Write-Host '          端口被占用但不是本脚本启动的（stop 不会杀它）' -ForegroundColor Yellow
        }
    }
    else {
        Write-Host ("{0,-8} :{1}  pid=-" -f '[ 未启动 ]', $Port) -ForegroundColor DarkGray
    }
}

switch ($Action) {
    'check' {
        Write-Head '前置条件'
        Write-Host ("服务脚本   : {0}  {1}" -f $ServerPy, $(if (Test-Path $ServerPy) { '存在' } else { '缺失' }))
        Write-Host ("独立环境   : {0}  {1}" -f $EnvDir, $(if (Test-Path $EnvDir) { '存在' } else { '缺失' }))
        $cmdInfo = Get-AsrCommand
        if ($cmdInfo) {
            Write-Host ("启动方式   : {0} {1}" -f $cmdInfo.Exe, ($cmdInfo.Args -join ' '))
        }
        else {
            Write-Host '启动方式   : 无（缺 micromamba 与 verbot-asr python.exe）' -ForegroundColor Red
        }
        Write-Host ("端口 {0}    : {1}" -f $Port, $(if (Test-Port -Port $Port) { '已占用' } else { '空闲' }))
        Write-Host ("设备       : {0}" -f $Device)

        Write-Head '环境依赖（verbot-asr 内应有 funasr / torch）'
        $mamba = Resolve-Mamba
        if ($mamba -and (Test-Path $EnvDir)) {
            $prev = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            try {
                & $mamba run -n $EnvName python -c "import importlib.util as u; print('funasr', bool(u.find_spec('funasr'))); print('torch', bool(u.find_spec('torch')))" 2>&1 | Out-Host
            }
            finally { $ErrorActionPreference = $prev }
        }
        else {
            Write-Host '[跳过] 无法在 verbot-asr 内探测依赖' -ForegroundColor DarkGray
        }

        Write-Head '主环境审查（口径：torch 仅允许由 silero-vad 引入，不得有 funasr）'
        $verbotPy = @(
            $env:VERBOT_PYTHON,
            (Join-Path $env:USERPROFILE '.conda\envs\verbot\python.exe'),
            (Join-Path $env:USERPROFILE 'AppData\Local\conda\conda\envs\verbot\python.exe'),
            (Join-Path $env:USERPROFILE 'anaconda3\envs\verbot\python.exe')
        ) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1

        if ($verbotPy) {
            $prev = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            try {
                $probe = & $verbotPy -c "import importlib.util as u; print('torch=' + str(bool(u.find_spec('torch')))); print('funasr=' + str(bool(u.find_spec('funasr'))))" 2>&1
            }
            finally { $ErrorActionPreference = $prev }
            $probe | Out-Host

            $hasTorch = (($probe -join "`n") -match 'torch=True')
            $hasFunasr = (($probe -join "`n") -match 'funasr=True')

            if ($hasFunasr) {
                Write-Host '[违反] conda verbot 内出现 funasr：ASR 依赖只允许在 verbot-asr，违反 ADR D40' -ForegroundColor Red
            }
            elseif (-not $hasTorch) {
                Write-Host '[通过] conda verbot 内无 torch / funasr' -ForegroundColor Green
            }
            else {
                $ErrorActionPreference = 'Continue'
                try {
                    $show = & $verbotPy -m pip show torch 2>&1
                }
                finally { $ErrorActionPreference = $prev }
                $requiredBy = @($show | Select-String -Pattern '^Required-by:' | ForEach-Object { ($_ -replace '^Required-by:\s*', '').Trim() })
                $requirers = @()
                if ($requiredBy.Count -gt 0 -and $requiredBy[0]) { $requirers = @($requiredBy[0] -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ }) }
                Write-Host ("torch 引入方 : {0}" -f $(if ($requirers.Count -gt 0) { $requirers -join ',' } else { '（无，可能是直接安装）' }))

                $others = @($requirers | Where-Object { $_ -ne 'silero-vad' })
                if ($requirers.Count -gt 0 -and $others.Count -eq 0) {
                    Write-Host '[通过] torch 仅由 silero-vad 引入，符合 2026-10-31 裁定口径（VAD 走 onnxruntime 仍需该包元数据）' -ForegroundColor Green
                }
                elseif ($requirers.Count -eq 0) {
                    Write-Host '[警告] torch 在 conda verbot 内且没有依赖方记录（可能是手动安装），请确认来源' -ForegroundColor Yellow
                }
                else {
                    Write-Host ("[警告] torch 还被 {0} 引入，超出裁定范围；本脚本不擅自卸载，请按报告处理" -f ($others -join ',')) -ForegroundColor Yellow
                }
            }
        }
        else {
            Write-Host '[跳过] 未定位到 conda verbot 的 python.exe' -ForegroundColor DarkGray
        }

        $problems = Test-Preconditions
        if ($problems.Count -gt 0) {
            Write-Host ''
            foreach ($p in $problems) { Write-Host ("[阻断] {0}" -f $p) -ForegroundColor Red }
            exit 1
        }
        Write-Host ''
        Write-Host '[通过] 前置条件齐备，可执行 start' -ForegroundColor Green
    }

    'start' {
        New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

        $problems = Test-Preconditions
        if ($problems.Count -gt 0) {
            foreach ($p in $problems) { Write-Host ("[错误] {0}" -f $p) -ForegroundColor Red }
            exit 1
        }

        $health = Get-Health -Port $Port
        if ($health -and $health.status -eq 'ok') {
            Write-Host ("[跳过] {0} 已健康（:{1}，model={2}），无需重复启动" -f $Name, $Port, $health.model) -ForegroundColor DarkGray
            exit 0
        }
        if (Test-Port -Port $Port) {
            Write-Host ("[跳过] :{0} 已监听但 /health 未就绪，正在启动中，请稍后用 status 查看" -f $Port) -ForegroundColor Yellow
            exit 0
        }

        $cmdInfo = Get-AsrCommand
        $outLog = Join-Path $LogDir "$Name.out.log"
        $errLog = Join-Path $LogDir "$Name.err.log"

        # 子进程继承当前环境变量，先临时改再还原，避免污染本 shell
        $svEnv = @{ SV_PORT = [string]$Port; SV_DEVICE = $Device }
        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            # micromamba 需要知道 env 根目录；未显式设置时按默认位置补上
            $rootPrefix = $env:MAMBA_ROOT_PREFIX
            if (-not $rootPrefix) {
                $guess = Join-Path $env:USERPROFILE 'AppData\Roaming\mamba'
                if (Test-Path (Join-Path $guess 'envs')) {
                    $svEnv['MAMBA_ROOT_PREFIX'] = $guess
                }
            }
            $backup = @{}
            foreach ($k in $svEnv.Keys) {
                $backup[$k] = [Environment]::GetEnvironmentVariable($k, 'Process')
                [Environment]::SetEnvironmentVariable($k, [string]$svEnv[$k], 'Process')
            }
            try {
                $proc = Start-Process -FilePath $cmdInfo.Exe -ArgumentList $cmdInfo.Args -WorkingDirectory $AsrHome `
                    -RedirectStandardOutput $outLog -RedirectStandardError $errLog `
                    -WindowStyle Hidden -PassThru
            }
            finally {
                foreach ($k in $backup.Keys) {
                    [Environment]::SetEnvironmentVariable($k, $backup[$k], 'Process')
                }
            }
        }
        finally { $ErrorActionPreference = $prev }

        if (-not $proc) {
            Write-Host '[错误] 启动失败，详见 .run\logs\asr.err.log' -ForegroundColor Red
            exit 1
        }

        Set-Content -Path (Get-PidFile -Name $Name) -Value $proc.Id -Encoding ascii
        Write-Host ("[启动] {0} pid={1} :{2} device={3}  日志 .run\logs\{0}.out.log" -f $Name, $proc.Id, $Port, $Device) -ForegroundColor Green
        Write-Host '       首次启动要加载 SenseVoice 权重（本机约 7 秒），等待 /health ...'

        $wait = Wait-Health -Port $Port -TimeoutSec 240
        if ($wait.Ok) {
            Write-Host ("[就绪] /health ok，用时 {0}s  model={1} device={2}" -f $wait.Seconds, $wait.Health.model, $wait.Health.device) -ForegroundColor Green
        }
        else {
            Write-Host '[警告] 240 秒内 /health 未就绪，用 status 复查并查看 .run\logs\asr.err.log' -ForegroundColor Yellow
            exit 1
        }
    }

    'stop' {
        $procId = Get-LivePid -Name $Name
        $pidFile = Get-PidFile -Name $Name
        if (-not $procId) {
            if (Test-Path $pidFile) { Remove-Item $pidFile -Force -ErrorAction SilentlyContinue }
            if (Test-Port -Port $Port) {
                Write-Host ("[警告] {0} 无 pid 记录，但 :{1} 仍被占用（非本脚本启动，请自行确认）" -f $Name, $Port) -ForegroundColor Yellow
            }
            else {
                Write-Host ("[跳过] {0} 未运行" -f $Name) -ForegroundColor DarkGray
            }
        }
        else {
            # /T 连带子进程：micromamba run 会 fork python，只杀父进程会留端口
            & taskkill /PID $procId /T /F *> $null
            Start-Sleep -Milliseconds 800
            Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
            if (Test-Port -Port $Port) {
                Write-Host ("[警告] 已结束 pid={0}，但 :{1} 仍在监听（可能是别的实例）" -f $procId, $Port) -ForegroundColor Yellow
            }
            else {
                Write-Host ("[停止] {0}（pid={1}）" -f $Name, $procId) -ForegroundColor Green
            }
        }
    }

    'restart' {
        & $PSCommandPath stop -Port $Port
        Start-Sleep -Milliseconds 500
        & $PSCommandPath start -Port $Port -Device $Device
    }

    'status' {
        Show-Status
    }

    'logs' {
        $outLog = Join-Path $LogDir "$Name.out.log"
        $errLog = Join-Path $LogDir "$Name.err.log"
        if (-not (Test-Path $outLog) -and -not (Test-Path $errLog)) {
            Write-Host '[提示] 还没有日志，先执行 start' -ForegroundColor Yellow
            exit 0
        }
        Write-Host "[提示] 跟踪 .run\logs\$Name.out.log / $Name.err.log，Ctrl+C 退出" -ForegroundColor DarkGray
        Get-Content -Path $outLog, $errLog -Wait -Tail 40
    }

    'probe' {
        # 真实走一次 ai-python 侧的同款契约：multipart file + model=sensevoice
        if (-not $File) {
            Write-Host '[错误] probe 需要 -File <音频路径>' -ForegroundColor Red
            exit 1
        }
        if (-not (Test-Path $File)) {
            Write-Host ("[错误] 文件不存在：{0}" -f $File) -ForegroundColor Red
            exit 1
        }
        $health = Get-Health -Port $Port
        if (-not ($health -and $health.status -eq 'ok')) {
            Write-Host ("[错误] :{0} 未就绪，先执行 start" -f $Port) -ForegroundColor Red
            exit 1
        }

        $url = 'http://127.0.0.1:{0}/v1/audio/transcriptions' -f $Port
        $abs = (Resolve-Path $File).Path
        Write-Head "probe $url"
        Write-Host ("file={0}" -f $abs)

        $curl = Get-Command 'curl.exe' -ErrorAction SilentlyContinue
        if (-not $curl) {
            Write-Host '[错误] 未找到 curl.exe（Win10 1803+ 自带），无法执行 multipart 上传' -ForegroundColor Red
            exit 1
        }

        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            $sw = [System.Diagnostics.Stopwatch]::StartNew()
            # -s 静默、-S 出错仍报错；响应体是 JSON，直接打印原文便于核对 text 字段
            $out = & $curl.Source -sS -X POST -F "file=@$abs" -F 'model=sensevoice' -F 'language=zh' $url 2>&1
            $sw.Stop()
        }
        finally { $ErrorActionPreference = $prev }

        Write-Host ("耗时 {0} ms" -f $sw.ElapsedMilliseconds)
        Write-Host $out
        try {
            $json = ($out -join "`n") | ConvertFrom-Json
            if ($json.text) {
                Write-Host ''
                Write-Host ("[识别] {0}" -f $json.text) -ForegroundColor Green
            }
            else {
                Write-Host '[警告] 响应里没有 text 字段，契约不符' -ForegroundColor Yellow
            }
        }
        catch {
            Write-Host '[警告] 响应不是合法 JSON' -ForegroundColor Yellow
        }
    }
}