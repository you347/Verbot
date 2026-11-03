<#
.SYNOPSIS
    Verbot 本地 LLM（llama.cpp OpenAI 兼容端点）启停

.DESCRIPTION
    P4 Wave 1 · C 卡。断网兜底用的本地推理服务，端口 8090，只监听 127.0.0.1。

    服务端是 llama.cpp 的 llama-server，暴露 OpenAI 兼容接口：
        GET  /health      -> {"status":"ok"}            （模型加载完成才 ok）
        GET  /v1/models   -> 模型列表
        POST /v1/chat/completions
    ai-python/app/core/llm.py 在 LOCAL_LLM_ENABLED=true 时直接指向这里，
    不校验 API Key（脚本里传的 api_key 是占位串 "not-needed"）。

    默认档位是 **E4B Q4**（小显存、首字快，适合断网演示）。
    26B MoE A4B Q4 是质量档，只在本脚本里作为提示出现，**不默认启用**。

    llama.cpp 与 GGUF 权重都不在主环境里，也不进 conda verbot：
    llama-server 是独立可执行文件，模型是磁盘上的 .gguf 文件。

.PARAMETER Action
    check   检查 llama-server 与模型文件，打印缺失项的下载提示
    start   后台启动并等待 /health 就绪（已健康则幂等跳过）
    stop    按 pid 结束整棵进程树
    restart 先 stop 再 start
    status  三态：未启动 / 启动中 / 健康
    models  列出模型目录下的 .gguf
    logs    跟踪服务日志（Ctrl+C 退出）

.PARAMETER Port
    监听端口，默认 8090（与 doc/电子规划/p4/P4落地设计.md §2.2 端口表一致）。

.PARAMETER ModelFile
    GGUF 文件名（放在 -ModelDir 下）。不传时：目录里只有一个 .gguf 就用它，
    否则按默认 E4B Q4 文件名找。

.PARAMETER ModelDir
    模型目录，默认取环境变量 LOCAL_LLM_MODEL_DIR，否则 D:\models\llm（不存在则用 .\models）。

.PARAMETER Ngl
    卸载到 GPU 的层数，默认 99（整模上卡）。显存不够时调小或设 0 走 CPU。

.PARAMETER Ctx
    上下文长度，默认 4096。越大越吃显存。

.EXAMPLE
    .\local-llm.ps1 check
    .\local-llm.ps1 models
    .\local-llm.ps1 start
    .\local-llm.ps1 status
    .\local-llm.ps1 stop

.NOTES
    日志：.run\logs\llm.out.log / .run\logs\llm.err.log
    pid ：.run\llm.pid
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('check', 'start', 'stop', 'restart', 'status', 'models', 'logs')]
    [string]$Action = 'status',

    [int]$Port = 8090,

    [string]$ModelFile,

    [string]$ModelDir,

    [int]$Ngl = 99,

    [int]$Ctx = 4096
)

$ErrorActionPreference = 'Stop'

$Root     = Split-Path -Parent $PSScriptRoot
$RunDir   = Join-Path $Root '.run'
$LogDir   = Join-Path $RunDir 'logs'
$Name     = 'llm'
$Alias    = if ($env:LOCAL_LLM_MODEL) { $env:LOCAL_LLM_MODEL } else { 'gemma-4-e4b-q4' }
$DefFile  = 'gemma-4-e4b-q4_k_m.gguf'

if (-not $ModelDir) {
    $ModelDir = if ($env:LOCAL_LLM_MODEL_DIR) {
        $env:LOCAL_LLM_MODEL_DIR
    }
    elseif (Test-Path 'D:\models\llm') {
        'D:\models\llm'
    }
    else {
        Join-Path $Root 'models'
    }
}

function Write-Head($text) {
    Write-Host ''
    Write-Host "=== $text ===" -ForegroundColor Cyan
}

function Test-Port {
    param([int]$Port, [int]$TimeoutMs = 800)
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

function Invoke-Json {
    param([string]$Url, [int]$TimeoutSec = 2)
    try {
        $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec $TimeoutSec
        if ($resp.StatusCode -ne 200) { return $null }
        $body = $resp.Content
        if ($body -is [byte[]]) { $body = [System.Text.Encoding]::UTF8.GetString($body) }
        return ($body | ConvertFrom-Json)
    }
    catch { return $null }
}

function Get-Health { param([int]$Port) Invoke-Json -Url ('http://127.0.0.1:{0}/health' -f $Port) }

function Wait-Health {
    param([int]$Port, [int]$TimeoutSec = 240)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    $start = Get-Date
    while ((Get-Date) -lt $deadline) {
        $h = Get-Health -Port $Port
        if ($h -and $h.status -eq 'ok') {
            return [pscustomobject]@{ Ok = $true; Seconds = [math]::Round(((Get-Date) - $start).TotalSeconds, 1); Healthy = $h }
        }
        Start-Sleep -Milliseconds 800
    }
    return [pscustomobject]@{ Ok = $false; Seconds = $TimeoutSec; Healthy = $null }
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

function Resolve-LlamaServer {
    $candidates = @(
        $env:LLAMA_SERVER,
        (Join-Path $Root 'tools\llama.cpp\llama-server.exe'),
        'D:\llama.cpp\build\bin\llama-server.exe',
        'C:\llama.cpp\build\bin\llama-server.exe',
        (Join-Path $env:USERPROFILE 'llama.cpp\build\bin\llama-server.exe')
    )
    foreach ($c in $candidates) {
        if ($c -and (Test-Path $c)) { return $c }
    }
    $cmd = Get-Command 'llama-server.exe' -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

function Resolve-Model {
    if (-not (Test-Path $ModelDir)) { return $null }
    if ($ModelFile) {
        $explicit = Join-Path $ModelDir $ModelFile
        if (Test-Path $explicit) { return $explicit }
        return $null
    }
    $def = Join-Path $ModelDir $DefFile
    if (Test-Path $def) { return $def }
    $found = @(Get-ChildItem -Path $ModelDir -Filter '*.gguf' -File -ErrorAction SilentlyContinue)
    if ($found.Count -eq 1) { return $found[0].FullName }
    return $null
}

function Show-DownloadHint {
    Write-Head '缺失资产与获取方式（本机未内置任何 GGUF）'
    Write-Host '1) llama.cpp 可执行文件（llama-server.exe）'
    Write-Host '   - 官方 Release（Windows 预编译包）：https://github.com/ggml-org/llama.cpp/releases'
    Write-Host '   - 解压后把 llama-server.exe 所在目录写进 PATH，或设 $env:LLAMA_SERVER=<完整路径>'
    Write-Host '   - 本脚本也会自动探测 <repo>\tools\llama.cpp\llama-server.exe 与 D:\llama.cpp\build\bin\'
    Write-Host '2) 模型权重（GGUF）——默认档位 E4B Q4'
    Write-Host ("   - 放到：{0}" -f $ModelDir)
    Write-Host ("   - 期望文件名：{0}（或用 -ModelFile 指定实际文件名）" -f $DefFile)
    Write-Host '   - 下载源：huggingface.co 在本机不通时，用 https://hf-mirror.com 或 https://www.modelscope.cn/models'
    Write-Host '     （modelscope 上搜 Gemma 系列的 GGUF 量化仓；只下 *q4_k_m.gguf 单文件即可）'
    Write-Host '3) 质量档（不默认启用）：26B MoE A4B Q4'
    Write-Host '   - 显存与内存占用显著更高，仅在 E4B 效果不足时手动切换：'
    Write-Host '     .\local-llm.ps1 start -ModelFile <26b-a4b-q4_k_m.gguf> -Ctx 4096'
    Write-Host '   - 切换后同步改 ai-python/.env 的 LOCAL_LLM_MODEL（应与 -Alias 一致）'
    Write-Host ''
    Write-Host '显存估算（RTX 3080 Laptop 16G，Q4_K_M）：' -ForegroundColor DarkGray
    Write-Host '   E4B  ~4-6 GB（-ngl 99 可整模上卡）' -ForegroundColor DarkGray
    Write-Host '   26B MoE A4B ~13-15 GB（16G 卡几乎顶满，需 -Ctx 2048 并关掉其他占卡进程）' -ForegroundColor DarkGray
}

function Show-Status {
    Write-Head "本地 LLM（llama.cpp）: $Port"
    $portOpen = Test-Port -Port $Port
    $procId = Get-LivePid -Name $Name
    $health = Get-Health -Port $Port

    if ($health -and $health.status -eq 'ok') {
        $models = Invoke-Json -Url ('http://127.0.0.1:{0}/v1/models' -f $Port)
        $ids = if ($models -and $models.data) { ($models.data | ForEach-Object { $_.id }) -join ',' } else { '-' }
        Write-Host ("{0,-8} :{1}  pid={2}  models={3}" -f '[ 健康 ]', $Port, ($(if ($procId) { $procId } else { '-' })), $ids) -ForegroundColor Green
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
        $exe = Resolve-LlamaServer
        Write-Host ("llama-server : {0}" -f $(if ($exe) { $exe } else { '未找到' }))
        Write-Host ("模型目录     : {0}  {1}" -f $ModelDir, $(if (Test-Path $ModelDir) { '存在' } else { '不存在' }))
        $model = Resolve-Model
        Write-Host ("模型文件     : {0}" -f $(if ($model) { $model } else { '未找到' }))
        if ($model) {
            Write-Host ("               {0:N2} GB" -f ((Get-Item $model).Length / 1GB))
        }
        Write-Host ("端口 {0}    : {1}" -f $Port, $(if (Test-Port -Port $Port) { '已占用' } else { '空闲' }))
        Write-Host ("别名/模型名  : {0}" -f $Alias)
        Write-Host ("GPU 层数     : {0}  上下文: {1}" -f $Ngl, $Ctx)

        $missing = @()
        if (-not $exe) { $missing += 'llama-server.exe' }
        if (-not $model) { $missing += 'GGUF 模型文件' }
        if ($missing.Count -gt 0) {
            Show-DownloadHint
            Write-Host ''
            Write-Host ("[阻断] 缺少：{0}，无法启动本地 LLM（不会改走云端冒充本地）" -f ($missing -join '、')) -ForegroundColor Red
            exit 1
        }
        Write-Host ''
        Write-Host '[通过] 前置条件齐备，可执行 start' -ForegroundColor Green
    }

    'models' {
        Write-Head "模型目录 $ModelDir"
        if (-not (Test-Path $ModelDir)) {
            Write-Host '[提示] 目录不存在，执行 check 查看获取方式' -ForegroundColor Yellow
            exit 0
        }
        $files = @(Get-ChildItem -Path $ModelDir -Filter '*.gguf' -File -ErrorAction SilentlyContinue)
        if ($files.Count -eq 0) {
            Write-Host '[提示] 目录里没有 .gguf，执行 check 查看下载提示' -ForegroundColor Yellow
            exit 0
        }
        $files | Sort-Object Name | ForEach-Object {
            Write-Host ("{0,-52} {1,8:N2} GB" -f $_.Name, ($_.Length / 1GB))
        }
    }

    'start' {
        New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

        $exe = Resolve-LlamaServer
        if (-not $exe) {
            Write-Host '[错误] 未找到 llama-server.exe' -ForegroundColor Red
            Show-DownloadHint
            exit 1
        }
        $model = Resolve-Model
        if (-not $model) {
            Write-Host ("[错误] {0} 下没有可用 GGUF" -f $ModelDir) -ForegroundColor Red
            Show-DownloadHint
            exit 1
        }

        $health = Get-Health -Port $Port
        if ($health -and $health.status -eq 'ok') {
            Write-Host ("[跳过] {0} 已健康（:{1}），无需重复启动" -f $Name, $Port) -ForegroundColor DarkGray
            exit 0
        }
        if (Test-Port -Port $Port) {
            Write-Host ("[跳过] :{0} 已监听但 /health 未就绪，正在启动中，请稍后用 status 查看" -f $Port) -ForegroundColor Yellow
            exit 0
        }

        $outLog = Join-Path $LogDir "$Name.out.log"
        $errLog = Join-Path $LogDir "$Name.err.log"
        $args = @(
            '-m', $model,
            '--host', '127.0.0.1',
            '--port', [string]$Port,
            '-c', [string]$Ctx,
            '-ngl', [string]$Ngl,
            '--alias', $Alias
        )

        Write-Host ("[启动] {0} :{1} model={2}" -f $Name, $Port, (Split-Path -Leaf $model)) -ForegroundColor Green
        Write-Host ("       参数：{0}" -f ($args -join ' ')) -ForegroundColor DarkGray
        $proc = Start-Process -FilePath $exe -ArgumentList $args -WorkingDirectory $ModelDir `
            -RedirectStandardOutput $outLog -RedirectStandardError $errLog `
            -WindowStyle Hidden -PassThru
        if (-not $proc) {
            Write-Host '[错误] 启动失败，详见 .run\logs\llm.err.log' -ForegroundColor Red
            exit 1
        }
        Set-Content -Path (Get-PidFile -Name $Name) -Value $proc.Id -Encoding ascii
        Write-Host ("[启动] pid={0}  等待 /health ..." -f $proc.Id)

        $wait = Wait-Health -Port $Port -TimeoutSec 240
        if ($wait.Ok) {
            Write-Host ("[就绪] /health ok，用时 {0}s" -f $wait.Seconds) -ForegroundColor Green
        }
        else {
            Write-Host '[警告] 240 秒内 /health 未就绪，用 status 复查并查看 .run\logs\llm.err.log' -ForegroundColor Yellow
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
        & $PSCommandPath start -Port $Port -Ngl $Ngl -Ctx $Ctx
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
}