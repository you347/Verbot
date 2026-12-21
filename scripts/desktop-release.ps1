# Verbot 桌面端签名发布脚本（Tauri updater + Windows 代码签名）
#
# 用途：构建带 Tauri updater 签名产物的 Windows 安装包，校验 Authenticode 签名，
#       并生成 updater 清单 latest.json（可直接放到静态更新源）。
#
# 密钥/证书原则：
#   - 所有证书、私钥、更新源地址只从环境变量或 CI secrets 注入，本仓库不保存、不打印；
#   - 缺少必填凭据时直接失败（fail-closed），不会静默产出未签名的发布包；
#   - 本地开发构建请继续用 .\scripts\desktop.ps1 build（不生成 updater 产物）。
#
# 必需环境变量：
#   TAURI_UPDATER_PUBKEY          Tauri updater 公钥（tauri signer generate 生成的 .pub 内容）
#   TAURI_SIGNING_PRIVATE_KEY     Tauri updater 私钥（内容或文件路径）
#   TAURI_SIGNING_PRIVATE_KEY_PASSWORD  私钥口令（无口令可留空）
#   TAURI_UPDATER_ENDPOINT        前端检查更新读取的 latest.json 地址（如 https://updates.example.com/verbot/latest.json）
#   TAURI_UPDATER_DOWNLOAD_BASE   安装包下载根地址（如 https://updates.example.com/verbot/releases）
#   VERBOT_WIN_CERT_THUMBPRINT    Windows 代码签名证书指纹（证书须已导入当前用户/机器证书存储）
#   VERBOT_WIN_TIMESTAMP_URL      可选，默认 http://timestamp.digicert.com
#
# 用法：
#   .\scripts\desktop-release.ps1
#   .\scripts\desktop-release.ps1 -SkipFrontendBuild -Notes "修复若干问题"
[CmdletBinding()]
param(
    [switch]$SkipFrontendBuild,
    [switch]$SkipCodeSign,
    [string]$Notes = '',
    [string]$OutDir = ''
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Frontend = Join-Path $Root 'frontend'
$Desktop = Join-Path $Root 'desktop'
if (-not $OutDir) { $OutDir = Join-Path $Root 'dist-release\desktop' }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$RustBin = Join-Path $env:USERPROFILE '.cargo\bin'
if (Test-Path $RustBin) { $env:Path = "$RustBin;$env:Path" }

function Invoke-External([string]$FilePath, [string[]]$Arguments) {
    # 外置 CLI 会把进度信息写到 stderr；PowerShell 5 在 Stop 模式下会误判为终止错误，
    # 这里临时放宽 EAP，仅以退出码判定成败（GitHub Actions pwsh 下同样适用）。
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $FilePath @Arguments
    } finally {
        $ErrorActionPreference = $prev
    }
}

function Require-Env([string]$Name) {
    $value = [Environment]::GetEnvironmentVariable($Name)
    if ([string]::IsNullOrWhiteSpace($value)) {
        throw "缺少必需环境变量 $Name（签名/更新凭据只允许经环境变量或 CI secrets 注入）"
    }
    return $value.Trim()
}

# ---------- 1. 凭据校验（fail-closed） ----------
Write-Host '=== 校验发布凭据 ===' -ForegroundColor Cyan
$pubkey = Require-Env 'TAURI_UPDATER_PUBKEY'
$signingKey = Require-Env 'TAURI_SIGNING_PRIVATE_KEY'
$endpoint = Require-Env 'TAURI_UPDATER_ENDPOINT'
$downloadBase = (Require-Env 'TAURI_UPDATER_DOWNLOAD_BASE').TrimEnd('/')
$certThumbprint = if ($SkipCodeSign) { '' } else { Require-Env 'VERBOT_WIN_CERT_THUMBPRINT' }
$timestampUrl = if ($env:VERBOT_WIN_TIMESTAMP_URL) { $env:VERBOT_WIN_TIMESTAMP_URL } else { 'http://timestamp.digicert.com' }

try {
    $uri = [Uri]$endpoint
    if ($uri.Scheme -ne 'https') { throw 'TAURI_UPDATER_ENDPOINT 必须是 https 地址' }
} catch {
    throw "TAURI_UPDATER_ENDPOINT 非法：$endpoint"
}
try {
    $dlUri = [Uri]$downloadBase
    if ($dlUri.Scheme -ne 'https') { throw 'TAURI_UPDATER_DOWNLOAD_BASE 必须是 https 地址' }
} catch {
    throw "TAURI_UPDATER_DOWNLOAD_BASE 非法：$downloadBase"
}

# 传递到 Tauri CLI 环境（值不回显到日志）
$env:TAURI_SIGNING_PRIVATE_KEY = $signingKey

# ---------- 2. 构建前端 ----------
if (-not $SkipFrontendBuild) {
    Write-Host '=== 构建前端 dist ===' -ForegroundColor Cyan
    Push-Location $Frontend
    try {
        if (-not (Test-Path (Join-Path $Frontend 'node_modules'))) {
            Invoke-External 'npm' @('ci', '--no-audit', '--no-fund')
            if ($LASTEXITCODE -ne 0) { throw 'frontend npm ci 失败' }
        }
        Invoke-External 'npm' @('run', 'build')
        if ($LASTEXITCODE -ne 0) { throw 'frontend 构建失败' }
    } finally { Pop-Location }
}

# ---------- 3. 生成发布期 Tauri 配置覆盖（不落仓库密钥） ----------
$config = @{
    bundle = @{
        createUpdaterArtifacts = $true
    }
    plugins = @{
        updater = @{
            pubkey = $pubkey
            endpoints = @($endpoint)
            windows = @{
                installMode = 'passive'
            }
        }
    }
}
if (-not $SkipCodeSign) {
    $config.bundle.windows = @{
        certificateThumbprint = $certThumbprint
        digestAlgorithm = 'sha256'
        timestampUrl = $timestampUrl
    }
}
$overridePath = Join-Path ([IO.Path]::GetTempPath()) ('verbot-tauri-release-' + [guid]::NewGuid().ToString('N') + '.json')
$overrideJson = $config | ConvertTo-Json -Depth 8
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($overridePath, $overrideJson, $utf8NoBom)

try {
    Write-Host '=== 构建 Tauri 安装包（签名 + updater 产物） ===' -ForegroundColor Cyan
    Push-Location $Desktop
    try {
        if (-not (Test-Path (Join-Path $Desktop 'node_modules'))) {
            Invoke-External 'npm' @('ci', '--no-audit', '--no-fund')
            if ($LASTEXITCODE -ne 0) { throw 'desktop npm ci 失败' }
        }
        # 直接调用 tauri CLI：避免 npm 把 --config 当成 npm 自身配置吞掉
        $tauriCli = Join-Path $Desktop 'node_modules\.bin\tauri.cmd'
        if (-not (Test-Path $tauriCli)) { throw "缺少 Tauri CLI：$tauriCli（先安装 desktop 依赖）" }
        Invoke-External $tauriCli @('build', '--config', $overridePath)
        if ($LASTEXITCODE -ne 0) { throw "Tauri 发布构建失败（exit=$LASTEXITCODE）" }
    } finally { Pop-Location }
} finally {
    Remove-Item $overridePath -Force -ErrorAction SilentlyContinue
}

# ---------- 4. 定位安装包 / 签名校验 ----------
$nsisDir = Join-Path $Desktop 'src-tauri\target\release\bundle\nsis'
$installer = Get-ChildItem $nsisDir -Filter '*.exe' -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $installer) { throw "未找到 NSIS 安装包：$nsisDir" }
$sigFile = Get-ChildItem $nsisDir -Filter '*.exe.sig' -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $sigFile) { throw '缺少 *.exe.sig（updater 签名产物）；请确认 createUpdaterArtifacts=true 且 TAURI_SIGNING_PRIVATE_KEY 有效' }

if (-not $SkipCodeSign) {
    $auth = Get-AuthenticodeSignature -LiteralPath $installer.FullName
    if ($auth.Status -ne 'Valid') {
        throw "安装包 Authenticode 签名未通过：Status=$($auth.Status) $($auth.StatusMessage)"
    }
    Write-Host "  [OK] Authenticode 签名有效：$($auth.SignerCertificate.Subject)" -ForegroundColor Green
} else {
    Write-Host '  [跳过] 未做 Windows 代码签名校验（-SkipCodeSign，仅限内部测试）' -ForegroundColor Yellow
}

# ---------- 5. 生成 latest.json 与归档产物 ----------
$version = (Get-Content (Join-Path $Desktop 'src-tauri\tauri.conf.json') -Raw | ConvertFrom-Json).version
$installerName = 'Verbot_' + $version + '_x64-setup.exe'
Copy-Item $installer.FullName (Join-Path $OutDir $installerName) -Force
Copy-Item $sigFile.FullName (Join-Path $OutDir ($installerName + '.sig')) -Force
$signature = (Get-Content $sigFile.FullName -Raw).Trim()
$manifest = @{
    version = $version
    notes = $Notes
    pub_date = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    platforms = @{
        'windows-x86_64' = @{
            signature = $signature
            url = "$downloadBase/$installerName"
        }
    }
}
$manifestPath = Join-Path $OutDir 'latest.json'
[System.IO.File]::WriteAllText($manifestPath, ($manifest | ConvertTo-Json -Depth 6), $utf8NoBom)

Write-Host ''
Write-Host '发布产物已生成：' -ForegroundColor Green
Write-Host "  安装包 : $(Join-Path $OutDir $installerName)"
Write-Host "  签名   : $(Join-Path $OutDir ($installerName + '.sig'))"
Write-Host "  更新清单: $manifestPath"
Write-Host '请将 latest.json 上传到 TAURI_UPDATER_ENDPOINT，并将安装包上传到 TAURI_UPDATER_DOWNLOAD_BASE 下。'
