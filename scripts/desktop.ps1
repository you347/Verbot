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

# PET-1：只读源码常量，不起进程、不查注册表。窗口由 Rust 建，capabilities 只是权限声明。
function Get-PetStatusLine {
    $petRs = Join-Path $Desktop 'src-tauri\src\pet.rs'
    if (-not (Test-Path $petRs)) { return 'pet 浮窗：未实现（缺少 src\pet.rs）' }
    $src = Get-Content $petRs -Raw
    $label  = if ($src -match 'PET_LABEL:\s*&str\s*=\s*"([^"]+)"')  { $Matches[1] } else { '?' }
    $hotkey = if ($src -match 'HOTKEY:\s*&str\s*=\s*"([^"]+)"')     { $Matches[1] } else { '?' }
    $cap = Join-Path $Desktop 'src-tauri\capabilities\default.json'
    $capOk = (Test-Path $cap) -and ((Get-Content $cap -Raw) -match '"pet"')
    return ("pet 浮窗：label={0} / 热键={1} / capabilities={2}（注册失败时降级为托盘菜单）" -f `
        $label, $hotkey, $(if ($capOk) { '已声明' } else { '未声明' }))
}

switch ($Action) {
    'status' {
        Write-Output ("Web 5175: " + $(if (Test-Web) { 'OK' } else { '未启动' }))
        Write-Output ("rustc: " + $(if (Get-Command rustc -ErrorAction SilentlyContinue) { (& rustc --version) } else { '缺失' }))
        Write-Output ("cargo: " + $(if (Get-Command cargo -ErrorAction SilentlyContinue) { (& cargo --version) } else { '缺失' }))
        Write-Output ("desktop: " + $(if (Test-Path (Join-Path $Desktop 'src-tauri\tauri.conf.json')) { '已初始化' } else { '缺失' }))
        $installer = Get-Installer
        Write-Output ("installer: " + $(if ($installer) { $installer.FullName } else { '未打包' }))
        Write-Output (Get-PetStatusLine)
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
