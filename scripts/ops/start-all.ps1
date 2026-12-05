# 7×24 启动入口（Windows）。默认只拉起 Compose app profile；外部服务需显式开关。
param(
    [string]$EnvFile = "deploy/.env",
    [string]$Project = "scripts",
    [switch]$StartKwey,
    [switch]$StartDayMind,
    [string]$KweyVault = "",
    [switch]$DayMindBuild,
    [int]$KweyPort = 17630,
    [int]$DayMindPort = 3000
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "../..")).Path
Set-Location $RepoRoot

if (-not (Test-Path $EnvFile)) {
    throw "env 文件不存在：$EnvFile（先复制 deploy/.env.example）"
}

# Docker Desktop 未运行则尝试启动（路径可按本机调整）
try {
    docker info *> $null
} catch {
    $desktop = "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe"
    if (Test-Path $desktop) {
        Start-Process $desktop
        for ($i = 0; $i -lt 90; $i++) {
            Start-Sleep -Seconds 2
            try { docker info *> $null; break } catch {}
        }
    }
}
docker info *> $null
if ($LASTEXITCODE -ne 0) { throw "Docker daemon 不可用" }

docker compose --project-name $Project --env-file $EnvFile `
    -f scripts/docker-compose.yml --profile app up -d
if ($LASTEXITCODE -ne 0) { throw "compose up 失败" }

if ($StartKwey) {
    $kwey = Join-Path (Split-Path $RepoRoot -Parent) "Kwey"
    if (-not (Test-Path $kwey)) { throw "Kwey 目录不存在：$kwey" }
    $kweyArgs = @("-3.14", "main.py", "--server", "--no-browser", "--port", "$KweyPort")
    if ($KweyVault) { $kweyArgs += @("--vault", $KweyVault) }
    Start-Process -FilePath "py" -ArgumentList $kweyArgs -WorkingDirectory $kwey -WindowStyle Hidden
    $ok = $false
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 1
        try { Invoke-RestMethod "http://127.0.0.1:$KweyPort/api/health" -TimeoutSec 2 | Out-Null; $ok = $true; break } catch {}
    }
    if (-not $ok) { throw "Kwey 健康检查失败（port=$KweyPort）" }
}

if ($StartDayMind) {
    $daymind = Join-Path (Split-Path $RepoRoot -Parent) "DayMind"
    if (-not (Test-Path $daymind)) { throw "DayMind 目录不存在：$daymind" }
    if ($DayMindBuild) {
        Push-Location $daymind
        try { npm run build; if ($LASTEXITCODE -ne 0) { throw "DayMind build 失败" } }
        finally { Pop-Location }
    }
    Start-Process -FilePath "cmd.exe" `
        -ArgumentList "/c","npm run start -- -H 127.0.0.1 -p $DayMindPort" `
        -WorkingDirectory $daymind -WindowStyle Hidden
    $ok = $false
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 1
        try { Invoke-RestMethod "http://127.0.0.1:$DayMindPort/api/health" -TimeoutSec 2 | Out-Null; $ok = $true; break } catch {}
    }
    if (-not $ok) { throw "DayMind 健康检查失败（port=$DayMindPort）" }
}

Write-Host "Verbot 7x24 启动完成：project=$Project env=$EnvFile"
Write-Host "Java  http://127.0.0.1:8082/actuator/health"
Write-Host "Python http://127.0.0.1:8000/health"