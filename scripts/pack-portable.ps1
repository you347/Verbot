<#
.SYNOPSIS
    Verbot 便携包重新打包（同步产物 + Python 编译为 .pyc + 内置加密发件凭据）

.DESCRIPTION
    一次性完成「把当前仓库打成可分发的便携包」：
      1. 构建并替换 backend\verbot-backend.jar；
      2. 用仓库 ai-python\app 覆盖 staging，并删除旧字节码缓存；
      3. 用 staging 自带 Python 把 app 下所有 .py 编译成 .pyc（-b 同目录），然后删掉 .py，
         普通用户拿不到源码（.pyc 仍可被专业工具反编译，属已知边界）；
      4. 同步 database 的 schema/seed/demo/migrations；
      5. 可选：把发件邮箱与 SMTP 授权码加密写入 launcher\mail-secret.dat，
         由 Java 进程启动时解密，启动脚本与安装目录中不出现明文授权码；
      6. 做一次「不应出现的东西」检查（.env / config.env / data / .py）。

.PARAMETER StageRoot
    staging 目录，默认 <仓库>\.run\portable-stage。

.PARAMETER MailAddress
    发件邮箱（如 xxx@qq.com）。不传则依次读 VERBOT_MAIL_USERNAME 或交互输入。

.PARAMETER AuthCode
    SMTP 授权码（QQ 邮箱为「授权码」而非登录密码）。不传则依次读
    VERBOT_MAIL_AUTH_CODE / QQ_Mail，或交互输入（不回显，不写入历史）。

.PARAMETER SkipBuild
    跳过 Maven 构建，直接复用 backend-java\target 下已有 jar。

.PARAMETER SkipMail
    不写内置发件凭据（安装后需自行配置 VERBOT_MAIL_* 环境变量）。

.PARAMETER SkipPythonCompile
    保留 .py 源码（仅同步，不做源码隐藏）。

.EXAMPLE
    .\scripts\pack-portable.ps1
    .\scripts\pack-portable.ps1 -SkipBuild -MailAddress me@qq.com
#>
[CmdletBinding()]
param(
    [string]$StageRoot = '',
    [string]$MailAddress = '',
    [string]$AuthCode = '',
    [switch]$SkipBuild,
    [switch]$SkipMail,
    [switch]$SkipPythonCompile
)

$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $PSScriptRoot
if (-not $StageRoot) { $StageRoot = Join-Path $Root '.run\portable-stage' }
if (-not (Test-Path $StageRoot)) { throw "staging 目录不存在：$StageRoot" }

$Stage     = (Resolve-Path $StageRoot).Path
$StageApp  = Join-Path $Stage 'ai-python\app'
$StagePy   = Join-Path $Stage 'ai-python'
$Launcher  = Join-Path $Stage 'launcher'
$RuntimePy = Join-Path $Stage 'runtime\python\python.exe'
$Backend   = Join-Path $Stage 'backend'
$Database  = Join-Path $Stage 'database'

function Write-Head($text) {
    Write-Host ''
    Write-Host "=== $text ===" -ForegroundColor Cyan
}

function Copy-Tree($Source, $Destination, [string[]]$ExtraArgs = @()) {
    $rcArgs = @($Source, $Destination, '/MIR', '/NFL', '/NDL', '/NJH', '/NJS', '/NP') + $ExtraArgs
    robocopy @rcArgs | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy 失败（$LASTEXITCODE）：$Source -> $Destination" }
}

function Resolve-Python {
    # 必须用 staging 自带解释器编译：.pyc 的字节码版本与运行期 Python 必须一致。
    if (Test-Path $RuntimePy) { return $RuntimePy }
    throw "staging 缺少 runtime\python\python.exe，无法按运行期版本编译 .pyc"
}

Write-Host "仓库：$Root"
Write-Host "staging：$Stage"

# ---------- 1. Java 后端 ----------
if (-not $SkipBuild) {
    Write-Head '构建 Java 后端'
    $mvn = Get-Command 'mvn.cmd' -ErrorAction SilentlyContinue
    if (-not $mvn) {
        $fallback = 'D:\apache-maven-3.9.16\bin\mvn.cmd'
        if (Test-Path $fallback) { $mvn = [pscustomobject]@{ Source = $fallback } }
    }
    if (-not $mvn) { throw '未找到 mvn.cmd，请把 Maven 加进 PATH 或先手工构建' }
    Push-Location (Join-Path $Root 'backend-java')
    try {
        & $mvn.Source -B '-DskipTests' package
        if ($LASTEXITCODE -ne 0) { throw "Maven 构建失败（$LASTEXITCODE）" }
    }
    finally { Pop-Location }
}

Write-Head '同步后端 jar'
$jar = Join-Path $Root 'backend-java\target\verbot-backend-0.1.0.jar'
if (-not (Test-Path $jar)) { throw "jar 不存在：$jar（去掉 -SkipBuild 重新构建）" }
New-Item -ItemType Directory -Force -Path $Backend | Out-Null
Copy-Item $jar (Join-Path $Backend 'verbot-backend.jar') -Force
Write-Host ("  [已更新] backend\verbot-backend.jar  {0:N1} MB" -f ((Get-Item $jar).Length / 1MB))

# ---------- 2. Python 源码同步 ----------
Write-Head '同步 Python 应用'
if (-not (Test-Path (Join-Path $Root 'ai-python\app'))) { throw '仓库 ai-python\app 不存在' }
Copy-Tree (Join-Path $Root 'ai-python\app') $StageApp @('/XD', '__pycache__')
Get-ChildItem $StageApp -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force
$fileCount = (Get-ChildItem $StageApp -Recurse -File).Count
Write-Host "  [已同步] ai-python\app  文件数=$fileCount"

# ---------- 3. Python 编译为 .pyc ----------
if (-not $SkipPythonCompile) {
    Write-Head 'Python 编译为 .pyc（删除 .py）'
    $py = Resolve-Python
    & $py -m compileall -b -q $StageApp
    if ($LASTEXITCODE -ne 0) { throw "compileall 失败（$LASTEXITCODE）" }
    $pyFiles = @(Get-ChildItem $StageApp -Recurse -File -Filter '*.py')
    foreach ($f in $pyFiles) { Remove-Item $f.FullName -Force }
    Get-ChildItem $StageApp -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue |
        Remove-Item -Recurse -Force
    $pycCount = (Get-ChildItem $StageApp -Recurse -File -Filter '*.pyc').Count
    Write-Host "  [已编译] .pyc=$pycCount，已删除 .py=$($pyFiles.Count)"
} else {
    Write-Host '  [跳过] 按参数保留 .py 源码' -ForegroundColor Yellow
}

# ---------- 4. 数据库脚本 ----------
Write-Head '同步数据库脚本'
Copy-Tree (Join-Path $Root 'database\migrations') (Join-Path $Database 'migrations')
Copy-Tree (Join-Path $Root 'database\demo') (Join-Path $Database 'demo')
foreach ($name in @('schema.sql', 'seed.sql', 'seed-daymind-skills.sql')) {
    $src = Join-Path $Root "database\$name"
    if (Test-Path $src) { Copy-Item $src (Join-Path $Database $name) -Force }
}
$migCount = (Get-ChildItem (Join-Path $Database 'migrations') -File -Filter '*.sql').Count
Write-Host "  [已同步] database（迁移 $migCount 个）"

# ---------- 5. 内置发件凭据（加密） ----------
if (-not $SkipMail) {
    Write-Head '内置邮件发件凭据'
    if (-not $MailAddress) { $MailAddress = $env:VERBOT_MAIL_USERNAME }
    if (-not $MailAddress) {
        $MailAddress = Read-Host '请输入发件邮箱（如 xxx@qq.com）'
    }
    if (-not $AuthCode) { $AuthCode = $env:VERBOT_MAIL_AUTH_CODE }
    if (-not $AuthCode) { $AuthCode = $env:QQ_Mail }
    if (-not $AuthCode) {
        $secure = Read-Host '请输入邮箱 SMTP 授权码（输入不回显）' -AsSecureString
        $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        try { $AuthCode = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
        finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
    }
    if (-not $MailAddress -or -not $AuthCode) { throw '发件邮箱或授权码为空，已取消' }

    # 明文只经标准输入交给子进程，不落盘、不出现在命令行参数里。
    # 代码写到临时脚本再执行：PowerShell 5 直接 -c 传多行/带引号代码会被拆坏。
    $pyCode = @'
import sys, os, base64, hashlib
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
plain = sys.stdin.buffer.read().strip()
if b"\n" not in plain:
    raise SystemExit("bad payload")
key = hashlib.sha256(b"verbot-mail-secret-v1|portable-mailbox").digest()
nonce = os.urandom(12)
ct = AESGCM(key).encrypt(nonce, plain, None)
sys.stdout.write(base64.b64encode(nonce + ct).decode("ascii"))
'@
    $tmpPy = Join-Path ([IO.Path]::GetTempPath()) ("verbot-mail-" + [guid]::NewGuid().ToString('N') + ".py")
    Set-Content -Path $tmpPy -Value $pyCode -Encoding ascii
    $prevEncoding = $OutputEncoding
    $OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    try {
        $b64 = ("$MailAddress`n$AuthCode" | & (Resolve-Python) $tmpPy)
    }
    finally {
        $OutputEncoding = $prevEncoding
        Remove-Item $tmpPy -Force -ErrorAction SilentlyContinue
    }
    if (-not $b64) { throw '邮件凭据加密失败（staging 的 Python 需带 cryptography）' }

    New-Item -ItemType Directory -Force -Path $Launcher | Out-Null
    Set-Content -Path (Join-Path $Launcher 'mail-secret.dat') -Value $b64 -Encoding ascii
    $masked = if ($MailAddress.Contains('@')) {
        $MailAddress.Substring(0, 1) + '***' + $MailAddress.Substring($MailAddress.IndexOf('@'))
    } else { '***' }
    Write-Host "  [已写入] launcher\mail-secret.dat（发件人 $masked，授权码已加密）"
} else {
    Write-Host ''
    Write-Host '[跳过] 未内置发件凭据：安装后需配置 VERBOT_MAIL_USERNAME / VERBOT_MAIL_AUTH_CODE' -ForegroundColor Yellow
}

# ---------- 6. 出厂检查 ----------
Write-Head '出厂检查'
$problems = @()

$secretFiles = @(Get-ChildItem $Stage -Force | Where-Object { $_.Name -ne 'runtime' } | ForEach-Object {
    if ($_.PSIsContainer) { Get-ChildItem $_.FullName -Recurse -File -Force -ErrorAction SilentlyContinue }
    else { $_ }
} | Where-Object {
    $_.Name -eq '.env' -or $_.Name -eq 'config.env' -or $_.Name -like '*.env'
})
if ($secretFiles.Count -gt 0) { $problems += "发现环境变量文件：$($secretFiles[0].FullName)" }

if (Test-Path (Join-Path $Stage 'data')) { $problems += '发现 data 目录（本机运行数据不应随包分发）' }

if (-not $SkipPythonCompile) {
    $leftover = @(Get-ChildItem $StageApp -Recurse -File -Filter '*.py' -ErrorAction SilentlyContinue)
    if ($leftover.Count -gt 0) { $problems += "仍有 .py 源码：$($leftover.Count) 个" }
}

$mailSecret = Join-Path $Launcher 'mail-secret.dat'
if (Test-Path $mailSecret) {
    $size = (Get-Item $mailSecret).Length
    if ($size -lt 32) { $problems += 'mail-secret.dat 内容异常（过短）' }
}

if ($problems.Count -gt 0) {
    Write-Host '[警告] 出厂检查发现问题：' -ForegroundColor Yellow
    $problems | ForEach-Object { Write-Host "  - $_" -ForegroundColor Yellow }
} else {
    Write-Host '  [通过] 无 .env / data / .py 残留' -ForegroundColor Green
}

Write-Host ''
Write-Host '打包完成。分发前请确认：' -ForegroundColor Green
Write-Host '  1) 整个 portable-stage 目录（或重新生成的安装器）一起分发；'
Write-Host '  2) 不要把 %LOCALAPPDATA%\Verbot\data\config.env 发给别人；'
Write-Host '  3) 收件人首次启动会自动生成自己的一套密钥。'
