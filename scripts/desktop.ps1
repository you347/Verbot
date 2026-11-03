# Verbot Desktop (Tauri) 开发/打包脚本（P4-B）
# 用法：.\scripts\desktop.ps1 dev | build | install | status
# 前置：Web 开发服务器已在 5175；Rust MSVC 工具链 + WebView2 已安装。
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [ValidateSet('dev', 'build', 'install', 'status')]
    [string]$Action = 'status'
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Desktop = Join-Path $Root 'desktop'
$RustBin = Join-Path $env:USERPROFILE '.cargo\bin'
if (Test-Path $RustBin) {
    $env:Path = "$RustBin;$env:Path"
}

function Test-Web {
    try {
        $r = Invoke-WebRequest -Uri 'http://localhost:5175/' -UseBasicParsing -TimeoutSec 3
        return $r.StatusCode -eq 200
    } catch { return $false }
}

function Get-Installer {
    $nsis = Join-Path $Desktop 'src-tauri\target\release\bundle\nsis'
    if (-not (Test-Path $nsis)) { return $null }
    Get-ChildItem $nsis -Filter '*.exe' | Sort-Object LastWriteTime -Descending | Select-Object -First 1
}

switch ($Action) {
    'status' {
        Write-Output ("Web 5175: " + $(if (Test-Web) { 'OK' } else { '未启动' }))
        Write-Output ("rustc: " + $(if (Get-Command rustc -ErrorAction SilentlyContinue) { (& rustc --version) } else { '缺失' }))
        Write-Output ("cargo: " + $(if (Get-Command cargo -ErrorAction SilentlyContinue) { (& cargo --version) } else { '缺失' }))
        Write-Output ("desktop: " + $(if (Test-Path (Join-Path $Desktop 'src-tauri\tauri.conf.json')) { '已初始化' } else { '缺失' }))
        $installer = Get-Installer
        Write-Output ("installer: " + $(if ($installer) { $installer.FullName } else { '未打包' }))
    }
    'dev' {
        if (-not (Test-Web)) {
            throw 'Web 5175 未启动：先运行 .\scripts\stack.ps1 start -WithAi'
        }
        Push-Location $Desktop
        try { & npm run tauri dev } finally { Pop-Location }
    }
    'build' {
        Push-Location $Desktop
        try { & npm run tauri build } finally { Pop-Location }
        $installer = Get-Installer
        if ($installer) { Write-Output ("安装包：" + $installer.FullName) }
        else { throw '打包完成但未找到 NSIS 安装包' }
    }
    'install' {
        $installer = Get-Installer
        if (-not $installer) { throw '没有安装包：先运行 .\scripts\desktop.ps1 build' }
        Start-Process -FilePath $installer.FullName -ArgumentList '/S' -Wait
        Write-Output '安装完成（静默 /S）'
    }
}
