<#
.SYNOPSIS
    WSL2 + Ubuntu 22.04 一键安装（国内镜像源）。

.DESCRIPTION
    同一个脚本需要跑两次，且必须「以管理员身份」运行：
      第 1 次：启用「适用于 Linux 的 Windows 子系统」+「虚拟机平台」，之后必须重启。
      第 2 次：重启后（WSL 本体已用官方 MSI 离线装好）导入 Ubuntu 22.04、配置 apt 国内源、创建默认用户。

    Ubuntu 22.04 rootfs 从清华 TUNA / 中科大镜像下载（约 325 MB），
    apt 源统一改为清华 TUNA jammy 源。

.PARAMETER Restart
    阶段 1 完成后自动重启。不加则手动重启，重启后再跑一次本脚本。

.PARAMETER InstallRoot
    发行版与 rootfs 存放目录；默认 D:\WSL（无 D 盘时为 %USERPROFILE%\WSL）。

.PARAMETER DistroName
    WSL 发行版名称，默认 Ubuntu-22.04。

.PARAMETER LinuxUser
    导入后创建的默认 Linux 用户，默认 verbot（本地开发机，sudo 免密）。

.PARAMETER SkipAptUpdate
    跳过 apt-get update 验证。

.PARAMETER InstallRuntime
    让脚本联网安装/更新 WSL 运行时（wsl --install --no-distribution 等）。
    默认关闭：请改用官方 MSI 离线安装，国内直连微软商店 CDN / GitHub 实测约 20 KB/s。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\setup-wsl2-ubuntu.ps1 -Restart
#>
[CmdletBinding()]
param(
    [switch]$Restart,
    [string]$InstallRoot = '',
    [string]$DistroName = 'Ubuntu-22.04',
    [string]$LinuxUser = 'verbot',
    [switch]$SkipAptUpdate,
    [switch]$InstallRuntime
)

$ErrorActionPreference = 'Stop'
# 让 wsl.exe 输出 UTF-8，避免 Windows PowerShell 5.1 里出现 NUL / 乱码
$env:WSL_UTF8 = '1'

function Say($m)  { Write-Host "`n=== $m ===" -ForegroundColor Cyan }
function Ok($m)   { Write-Host "  [OK] $m" -ForegroundColor Green }
function Info($m) { Write-Host "  $m" -ForegroundColor Gray }
function Warn($m) { Write-Host "  [!] $m" -ForegroundColor Yellow }

# Windows PowerShell 5.1 默认按系统 ANSI(GBK) 解码外部程序输出；
# wsl.exe 已被 WSL_UTF8 切成 UTF-8，不设置这里就会把中文提示读成乱码。
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = New-Object System.Text.UTF8Encoding $false
} catch {
    Write-Host "  [!] 控制台编码设置失败：$($_.Exception.Message)" -ForegroundColor Yellow
}

function To-WslPath {
    param([string]$WinPath)
    $p = $WinPath -replace '\\', '/'
    if ($p -match '^([A-Za-z]):/(.*)$') {
        return "/mnt/$($Matches[1].ToLowerInvariant())/$($Matches[2])"
    }
    return $p
}

# 一律用 UTF-8 无 BOM + LF 写脚本/配置，避免 PowerShell 管道给 wsl.exe 时
# 把 CRLF 的 \r 带进 bash（会导致 heredoc / 文件名带回车）。
function Write-LfFile {
    param([string]$Path, [string]$Content)
    $enc = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllText($Path, ($Content -replace "`r`n", "`n"), $enc)
}

# ---------------------------------------------------------------- 0. 权限
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host '[错误] 本脚本需要管理员权限。' -ForegroundColor Red
    Write-Host '  开始菜单搜索 PowerShell → 右键 →「以管理员身份运行」，然后执行：' -ForegroundColor Red
    Write-Host '  powershell -ExecutionPolicy Bypass -File .\scripts\setup-wsl2-ubuntu.ps1 -Restart' -ForegroundColor Yellow
    return
}

# ---------------------------------------------------------------- 1. 目录
if (-not $InstallRoot) {
    if (Test-Path 'D:\') { $InstallRoot = 'D:\WSL' }
    else { $InstallRoot = Join-Path $env:USERPROFILE 'WSL' }
}
New-Item -ItemType Directory -Force -Path $InstallRoot | Out-Null
Info "安装目录：$InstallRoot"

# ---------------------------------------------------------------- 2. 阶段一：启用功能
Say '阶段 1/2：检查并启用 WSL2 所需的 Windows 功能'
$needReboot = $false
foreach ($f in @('Microsoft-Windows-Subsystem-Linux', 'VirtualMachinePlatform')) {
    $state = (Get-WindowsOptionalFeature -Online -FeatureName $f).State
    Info "$f = $state"
    if ($state -eq 'EnablePending') {
        $needReboot = $true
    }
    elseif ($state -ne 'Enabled') {
        Write-Host "  正在启用 $f ..." -ForegroundColor White
        Enable-WindowsOptionalFeature -Online -FeatureName $f -All -NoRestart | Out-Null
        $needReboot = $true
    }
}
if ($needReboot) {
    Write-Host ''
    Write-Host '[需要重启] Windows 功能已启用，重启后 WSL2 才能工作。' -ForegroundColor Yellow
    Write-Host '  重启电脑后，再次以管理员身份运行本脚本，会自动进入阶段 2。' -ForegroundColor Yellow
    if ($Restart) {
        Write-Host '  10 秒后自动重启（Ctrl+C 可取消）...' -ForegroundColor Yellow
        Start-Sleep -Seconds 10
        Restart-Computer -Force
    }
    return
}
Ok '两个功能均已启用且重启已生效'

# ---------------------------------------------------------------- 3. 阶段二：运行时 / 内核
Say '阶段 2/2：安装 Ubuntu 22.04（国内镜像）'

# 从这里开始降级为 Continue：wsl.exe 会把进度/提示写到 stderr，
# Windows PowerShell 5.1 的 2>&1 会把它包成 ErrorRecord，配合 Stop 会抛
# NativeCommandError 直接中断脚本。所有结果改用 $LASTEXITCODE 显式判断。
# 所以下面如出现 wsl 的红色提示文字，只要脚本继续往下走就不是致命错误。
$ErrorActionPreference = 'Continue'

# 装完 WSL MSI / 启用 Windows 功能后若未重启，hypervisor 与 HCS(vmcompute)
# 尚未初始化，wsl --import 会报 HCS_E_SERVICE_NOT_AVAILABLE。只警告不阻断：
# CBS 的 RebootPending 有时是 Windows Update 留下的长期标记。
if (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') {
    Warn '系统有挂起的重启（CBS RebootPending）；若刚装完 WSL MSI 未重启，请先重启再跑本脚本，否则导入会报 HCS_E_SERVICE_NOT_AVAILABLE'
}

# 离线优先：WSL 运行时/内核请用官方 MSI 手动安装，脚本默认不再联网下载。
# 原因：wsl --install / --update 走微软商店 CDN 或 GitHub，国内直连实测约
# 20 KB/s（351 MB 要 4.6 小时），挂代理也只对 GitHub 有效，且过程不可控。
Write-Host '  检测 WSL 运行时（wsl --version）...' -ForegroundColor Gray
$runtimeOut = @(& wsl.exe --version 2>$null |
                ForEach-Object { ($_ -replace '[\s\x00]', '').Trim() } |
                Where-Object { $_ })
$runtimeOk = ($LASTEXITCODE -eq 0) -and ($runtimeOut.Count -gt 0)

if ($runtimeOk) {
    Ok 'WSL 运行时已就绪（wsl --version 返回 0）'
}
elseif (-not $InstallRuntime) {
    Write-Host ''
    Write-Host '[需要手动安装 WSL 本体] 未检测到 WSL 运行时。' -ForegroundColor Yellow
    Write-Host '  从官方 https://github.com/microsoft/WSL/releases 下载 wsl.<版本>.x64.msi' -ForegroundColor Yellow
    Write-Host '  双击安装（先确认 Authenticode 签名者为 Microsoft Corporation），装完重跑本脚本。' -ForegroundColor Yellow
    Write-Host '  确需脚本联网安装时加 -InstallRuntime（会连微软/GitHub，国内可能极慢）。' -ForegroundColor Yellow
    return
}
else {
    Write-Host '  在线安装/更新 WSL 运行时（-InstallRuntime）...' -ForegroundColor Gray
    & wsl.exe --install --no-distribution 2>&1 | ForEach-Object { Info "$_" }
    if ($LASTEXITCODE -ne 0) {
        Info '--install --no-distribution 不可用，改用 --update --web-download'
        & wsl.exe --update --web-download 2>&1 | ForEach-Object { Info "$_" }
        if ($LASTEXITCODE -ne 0) {
            & wsl.exe --update 2>&1 | ForEach-Object { Info "$_" }
        }
    }
}

& wsl.exe --set-default-version 2 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) {
    Warn 'wsl --set-default-version 2 返回非零；导入时会显式指定 --version 2'
}

# ---------------------------------------------------------------- 4. 是否已装
$list = @(& wsl.exe --list --quiet 2>$null |
          ForEach-Object { ($_ -replace '[\s\x00]', '').Trim() } |
          Where-Object { $_ })
$distroDir = Join-Path $InstallRoot $DistroName
$already = ($list -contains $DistroName) -or (Test-Path (Join-Path $distroDir 'ext4.vhdx'))

if ($already) {
    Ok "$DistroName 已存在，跳过下载与导入"
}
else {
    # ------------------------------------------------------------ 5. 下载 rootfs
    $rootfs = Join-Path $InstallRoot 'ubuntu-jammy-wsl-amd64.rootfs.tar.gz'
    $minSize = 100MB
    if ((Test-Path $rootfs) -and (Get-Item $rootfs).Length -gt $minSize) {
        Ok "已有 rootfs（$([math]::Round((Get-Item $rootfs).Length / 1MB)) MB），跳过下载"
    }
    else {
        $mirrors = @(
            'https://mirrors.tuna.tsinghua.edu.cn/ubuntu-cloud-images/wsl/jammy/current/ubuntu-jammy-wsl-amd64-ubuntu22.04lts.rootfs.tar.gz',
            'https://mirrors.ustc.edu.cn/ubuntu-cloud-images/wsl/jammy/current/ubuntu-jammy-wsl-amd64-ubuntu22.04lts.rootfs.tar.gz',
            'https://cloud-images.ubuntu.com/wsl/jammy/current/ubuntu-jammy-wsl-amd64-ubuntu22.04lts.rootfs.tar.gz'
        )
        $downloaded = $false
        foreach ($u in $mirrors) {
            Write-Host "  下载：$u" -ForegroundColor White
            & curl.exe -L --fail --retry 2 --connect-timeout 15 -o $rootfs $u
            if ($LASTEXITCODE -eq 0 -and (Test-Path $rootfs) -and (Get-Item $rootfs).Length -gt $minSize) {
                $downloaded = $true
                break
            }
            Warn '该镜像下载失败，尝试下一个'
        }
        if (-not $downloaded) {
            Write-Host "[错误] 三个镜像都下载失败。可手动下载后放到 $rootfs，再重跑本脚本。" -ForegroundColor Red
            return
        }
        Ok "下载完成：$([math]::Round((Get-Item $rootfs).Length / 1MB)) MB"
    }

    # ------------------------------------------------------------ 6. 导入
    New-Item -ItemType Directory -Force -Path $distroDir | Out-Null
    Write-Host "  导入到 $distroDir ..." -ForegroundColor White
    & wsl.exe --import $DistroName $distroDir $rootfs --version 2 2>&1 | ForEach-Object { Info "$_" }
    if ($LASTEXITCODE -ne 0) {
        Write-Host '[错误] wsl --import 失败，确认已重启、BIOS 虚拟化已开启、WSL 内核已安装。' -ForegroundColor Red
        return
    }
    Ok "发行版 $DistroName 已导入（WSL 2）"
}

# ---------------------------------------------------------------- 7. apt 源 + 默认用户
Say '配置 apt 国内镜像源 + 创建默认用户'
$mirror = 'https://mirrors.tuna.tsinghua.edu.cn/ubuntu/'
$staging = Join-Path $InstallRoot '_staging'
New-Item -ItemType Directory -Force -Path $staging | Out-Null
$sp = To-WslPath $staging

# Ubuntu 22.04 新镜像用 deb822 格式；两种格式只保留一个源定义，避免重复
& wsl.exe -d $DistroName -u root -- test -f /etc/apt/sources.list.d/ubuntu.sources 2>&1 | Out-Null
$deb822 = ($LASTEXITCODE -eq 0)

if ($deb822) {
    $sources822 = @(
        'Types: deb',
        "URIs: $mirror",
        'Suites: jammy jammy-updates jammy-backports',
        'Components: main restricted universe multiverse',
        'Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg',
        '',
        'Types: deb',
        "URIs: $mirror",
        'Suites: jammy-security',
        'Components: main restricted universe multiverse',
        'Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg',
        ''
    ) -join "`n"
    $sourcesList = ''
    $copyLines = @(
        "cp '$sp/ubuntu.sources' /etc/apt/sources.list.d/ubuntu.sources",
        "cp '$sp/sources.list' /etc/apt/sources.list"
    )
    Info '检测到 deb822 格式（ubuntu.sources）'
}
else {
    $sources822 = ''
    $sourcesList = (@(
        "deb $mirror jammy main restricted universe multiverse",
        "deb $mirror jammy-updates main restricted universe multiverse",
        "deb $mirror jammy-backports main restricted universe multiverse",
        "deb $mirror jammy-security main restricted universe multiverse",
        ''
    ) -join "`n")
    $copyLines = @(
        'rm -f /etc/apt/sources.list.d/ubuntu.sources',
        "cp '$sp/sources.list' /etc/apt/sources.list"
    )
    Info '使用传统 sources.list 格式'
}

Write-LfFile (Join-Path $staging 'ubuntu.sources') $sources822
Write-LfFile (Join-Path $staging 'sources.list')  $sourcesList

$initLines = @(
    '#!/bin/bash',
    'set -e',
    'mkdir -p /etc/apt/sources.list.d'
) + $copyLines + @(
    "id -u $LinuxUser >/dev/null 2>&1 || useradd -m -s /bin/bash $LinuxUser",
    "usermod -aG sudo $LinuxUser 2>/dev/null || true",
    "echo '$LinuxUser ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/$LinuxUser",
    "chmod 440 /etc/sudoers.d/$LinuxUser",
    "printf '[user]\ndefault=$LinuxUser\n' > /etc/wsl.conf",
    'chmod 644 /etc/apt/sources.list /etc/apt/sources.list.d/ubuntu.sources 2>/dev/null || true'
)
Write-LfFile (Join-Path $staging 'init.sh') (($initLines -join "`n") + "`n")

& wsl.exe -d $DistroName -u root -- bash (To-WslPath (Join-Path $staging 'init.sh')) 2>&1 |
    ForEach-Object { Info "$_" }
if ($LASTEXITCODE -ne 0) {
    Write-Host '[错误] 初始化脚本执行失败，请看上面的输出。' -ForegroundColor Red
    return
}
Ok 'apt 源 → 清华 TUNA jammy'
Ok "默认用户：$LinuxUser（sudo 免密，仅本地开发机）"

# ---------------------------------------------------------------- 8. 验证源
if (-not $SkipAptUpdate) {
    Say '验证 apt 源（apt-get update）'
    & wsl.exe -d $DistroName -u root -- apt-get update 2>&1 |
        Select-Object -Last 10 | ForEach-Object { Info "$_" }
    if ($LASTEXITCODE -ne 0) { Warn 'apt-get update 失败，多为 DNS 问题，见手册 1.4 节' }
    else { Ok 'apt 源可用' }
}

# ---------------------------------------------------------------- 9. 生效 + 验证
& wsl.exe --terminate $DistroName 2>&1 | Out-Null
Say '验证'
$verifySh = Join-Path $staging 'verify.sh'
Write-LfFile $verifySh @'
. /etc/os-release
echo "系统: $PRETTY_NAME"
echo "用户: $(id -un)"
grep -m1 -h -E '^(deb |URIs:)' /etc/apt/sources.list /etc/apt/sources.list.d/ubuntu.sources 2>/dev/null | head -1
'@
& wsl.exe -d $DistroName -- bash (To-WslPath $verifySh) 2>&1 |
    ForEach-Object { Write-Host "  $_" -ForegroundColor White }

Remove-Item -Recurse -Force $staging -ErrorAction SilentlyContinue

Say '完成'
Write-Host "  进入系统：wsl -d $DistroName" -ForegroundColor White
Write-Host '  查看版本：wsl --list --verbose' -ForegroundColor White
Write-Host "  下一步：安装 Docker Desktop → Settings → Resources → WSL Integration 勾选 $DistroName" -ForegroundColor White
