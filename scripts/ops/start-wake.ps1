# 开机/登录后启动全局语音唤醒守护：等待个人部署 Redis 端口就绪，再拉起守护。
param(
    [string]$EnvFile = "",
    [int]$WaitSeconds = 240
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "../..")).Path
if (-not $EnvFile) {
    $EnvFile = Join-Path $env:LOCALAPPDATA "Programs\Verbot Personal\.env"
    if (-not (Test-Path $EnvFile)) { $EnvFile = Join-Path $RepoRoot "deploy\.env" }
}
if (-not (Test-Path $EnvFile)) { throw "未找到部署 env：$EnvFile" }

$port = 6380
$line = Get-Content -LiteralPath $EnvFile | Where-Object { $_ -match '^VERBOT_REDIS_PORT=' } | Select-Object -First 1
if ($line) { $port = [int](($line -split '=', 2)[1].Trim()) }

$deadline = (Get-Date).AddSeconds($WaitSeconds)
while ((Get-Date) -lt $deadline) {
    $ready = $false
    try {
        $client = New-Object Net.Sockets.TcpClient
        $ready = $client.ConnectAsync("127.0.0.1", $port).Wait(1000) -and $client.Connected
        $client.Close()
    } catch { }
    if ($ready) { break }
    Start-Sleep -Seconds 3
}
if (-not ((Get-Date) -lt $deadline)) { exit 0 }

Start-Sleep -Seconds 2
& (Join-Path $RepoRoot "scripts\wake-daemon.ps1") start -EnvFile $EnvFile