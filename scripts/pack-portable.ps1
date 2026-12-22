<#
.SYNOPSIS
    Verbot 便携包重新打包（同步产物 + Python 编译为 .pyc + 内置默认登录账号）

.DESCRIPTION
    一次性完成「把当前仓库打成可分发的便携包」：
      1. 构建并替换 backend\verbot-backend.jar；
      2. 用仓库 ai-python\app 覆盖 staging，并删除旧字节码缓存；
      3. 用 staging 自带 Python 把 app 下所有 .py 编译成 .pyc（-b 同目录），然后删掉 .py，
         普通用户拿不到源码（.pyc 仍可被专业工具反编译，属已知边界）；
      4. 同步 database 的 schema/seed/demo/migrations；
      5. 首次初始化数据库时内置一个默认登录账号（随机密码写入 launcher\default-account.txt，
         并注入 staging database\seed.sql）；不再内置任何 SMTP 凭据（旧 mail-secret.dat 会被清理）；
      6. 做一次「不应出现的东西」检查（.env / config.env / data / .py）。

.PARAMETER StageRoot
    staging 目录，默认 <仓库>\.run\portable-stage。

.PARAMETER DefaultAccountUser
    默认登录账号用户名，默认 verbot。

.PARAMETER DefaultAccountPassword
    默认登录账号密码；留空则每次打包随机生成 16 位强密码（推荐）。

.PARAMETER SkipDefaultAccount
    不写默认登录账号（安装后需用本机验证码回显注册）。

.PARAMETER SkipBuild
    跳过 Maven 构建，直接复用 backend-java\target 下已有 jar。

.PARAMETER SkipPythonCompile
    保留 .py 源码（仅同步，不做源码隐藏）。

.EXAMPLE
    .\scripts\pack-portable.ps1
    .\scripts\pack-portable.ps1 -SkipBuild
#>
[CmdletBinding()]
param(
    [string]$StageRoot = '',
    [string]$DefaultAccountUser = 'verbot',
    [string]$DefaultAccountPassword = '',
    [switch]$SkipBuild,
    [switch]$SkipDefaultAccount,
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
    # 优先用 staging 自带解释器编译（.pyc 字节码版本须与运行期一致）。
    # 若该路径在当前环境无法执行（例如受限目录/终端策略），回退到同 3.14 系统 Python，
    # 并校验主次版本与 runtime\python\python3XX.dll 一致，避免跨版本字节码。
    $candidates = New-Object System.Collections.Generic.List[string]
    if (Test-Path $RuntimePy) { $candidates.Add($RuntimePy) }
    $pyRoot = Join-Path $env:LOCALAPPDATA 'Programs\Python'
    if (Test-Path $pyRoot) {
        Get-ChildItem $pyRoot -Directory -ErrorAction SilentlyContinue | ForEach-Object {
            $exe = Join-Path $_.FullName 'python.exe'
            if (Test-Path $exe) { $candidates.Add($exe) }
        }
    }
    $cmdPy = Get-Command 'python.exe' -ErrorAction SilentlyContinue
    if ($cmdPy -and $cmdPy.Source -and (Test-Path $cmdPy.Source)) { $candidates.Add($cmdPy.Source) }

    $want = $null
    $runtimeDll = Get-ChildItem (Join-Path $Stage 'runtime\python') -Filter 'python3*.dll' -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^python(\d)(\d+)\.dll$' } | Select-Object -First 1
    if ($runtimeDll -and $runtimeDll.Name -match '^python(\d)(\d+)\.dll$') { $want = "$($Matches[1]).$($Matches[2])" }

    foreach ($cand in ($candidates | Select-Object -Unique)) {
        try {
            $verRaw = & $cand -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
            $verExit = $LASTEXITCODE
            if ($verExit -eq 0 -and $verRaw) {
                $ver = (($verRaw | Select-Object -First 1) -as [string]).Trim()
                if ($want -and $ver -ne $want) { continue }
                if ($cand -ne $RuntimePy) {
                    Write-Host "  [提示] staging Python 在当前路径无法执行，改用同版本系统 Python $cand（$ver）" -ForegroundColor Yellow
                }
                return $cand
            }
        } catch { }
    }
    throw "staging 缺少可执行的 runtime\python\python.exe，且未找到同版本系统 Python（需 $want）"
}

Write-Host "仓库：$Root"
Write-Host "staging：$Stage"

# ---------- 0. 同步启动器（版本库 scripts\launcher 为唯一真源） ----------
Write-Head '同步启动器'
$LauncherSrc = Join-Path $Root 'scripts\launcher'
if (-not (Test-Path $LauncherSrc)) { throw "缺少启动器目录：$LauncherSrc" }
New-Item -ItemType Directory -Force -Path $Launcher | Out-Null
foreach ($name in @('start.ps1', 'start.vbs', 'stop.ps1')) {
    $src = Join-Path $LauncherSrc $name
    if (-not (Test-Path $src)) { throw "缺少启动器文件：$src" }
    Copy-Item $src (Join-Path $Launcher $name) -Force
}
Write-Host '  [已同步] launcher\start.ps1 / start.vbs / stop.ps1（来自 scripts\launcher）'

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
    ForEach-Object { Remove-Item $_.FullName -Recurse -Force }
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
        ForEach-Object { Remove-Item $_.FullName -Recurse -Force }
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

# ---------- 5. 内置默认登录账号（不再内置 SMTP 凭据） ----------
$mailSecretOld = Join-Path $Launcher 'mail-secret.dat'
if (Test-Path $mailSecretOld) {
    # 安全改造：旧版内置加密邮件凭据（硬编码密钥混淆）不再随包分发，重打包时强制清理
    Remove-Item $mailSecretOld -Force
    Write-Host '  [已移除] 旧版 launcher\mail-secret.dat（不再随包分发 SMTP 凭据）' -ForegroundColor Yellow
}

$seedPath = Join-Path $Database 'seed.sql'
$defaultAccountFile = Join-Path $Launcher 'default-account.txt'
$defaultAccountBlockPattern = '(?s)\r?\n?-- BEGIN VERBOT DEFAULT ACCOUNT.*?-- END VERBOT DEFAULT ACCOUNT\r?\n?'

function New-DefaultPassword {
    $alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $buf = New-Object 'byte[]' 32
    try { $rng.GetBytes($buf) } finally { $rng.Dispose() }
    $chars = New-Object 'System.Text.StringBuilder'
    foreach ($b in $buf) {
        if ($chars.Length -ge 16) { break }
        # 取低 5 位映射到 56 字符表（拒绝采样可避免偏差；此处只用于默认口令，简单取模即可）
        [void]$chars.Append($alphabet[$b % $alphabet.Length])
    }
    return $chars.ToString()
}

if (-not $SkipDefaultAccount) {
    Write-Head '内置默认登录账号'
    if ($DefaultAccountUser -notmatch '^[A-Za-z0-9_-]{2,32}$') {
        throw "默认账号用户名不合法（需 2-32 位字母/数字/下划线/连字符）：$DefaultAccountUser"
    }
    if (-not $DefaultAccountPassword) {
        $DefaultAccountPassword = New-DefaultPassword
    }
    if ($DefaultAccountPassword.Length -lt 8) { throw '默认账号密码至少 8 位' }

    # BCrypt 哈希在子进程内计算：明文经标准输入传递，不落盘、不出现在命令行参数里
    $pyCode = @'
import sys
import bcrypt
raw = sys.stdin.buffer.read().decode("utf-8").split("\n", 1)
if len(raw) != 2 or not raw[0].strip() or not raw[1]:
    raise SystemExit("bad payload")
hashed = bcrypt.hashpw(raw[1].encode("utf-8"), bcrypt.gensalt(rounds=10)).decode("ascii")
sys.stdout.write(hashed)
'@
    $tmpPy = Join-Path ([IO.Path]::GetTempPath()) ("verbot-default-account-" + [guid]::NewGuid().ToString('N') + ".py")
    Set-Content -Path $tmpPy -Value $pyCode -Encoding ascii
    $prevEncoding = $OutputEncoding
    $OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    try {
        $hash = ("$DefaultAccountUser`n$DefaultAccountPassword" | & (Resolve-Python) $tmpPy)
    }
    finally {
        $OutputEncoding = $prevEncoding
        Remove-Item $tmpPy -Force -ErrorAction SilentlyContinue
    }
    if (-not $hash -or -not $hash.StartsWith('$2')) { throw '默认账号密码哈希失败（staging 的 Python 需带 bcrypt）' }
    $hash = $hash.Trim()
    if ($hash.Contains("'")) { throw '哈希结果包含非法字符' }

    New-Item -ItemType Directory -Force -Path $Launcher | Out-Null
    $escapedUser = $DefaultAccountUser.Replace("'", "''")
    $sqlBlock = @"

-- BEGIN VERBOT DEFAULT ACCOUNT
-- 由 scripts/pack-portable.ps1 生成：仅首次初始化数据库时导入；使用 INSERT IGNORE，
-- 重复执行 seed 也不会覆盖已有用户（含已改密/已禁用的账号）。
-- 明文口令随安装包放在 launcher\default-account.txt，首次成功登录后自动删除，请登录后立即修改密码。
INSERT IGNORE INTO users (username, password_hash, phone_code, status, is_deleted)
VALUES ('$escapedUser', '$hash', '+86', 1, 0);
-- END VERBOT DEFAULT ACCOUNT
"@
    $seedRaw = [System.IO.File]::ReadAllText($seedPath, [System.Text.Encoding]::UTF8)
    $seedRaw = [System.Text.RegularExpressions.Regex]::Replace($seedRaw, $defaultAccountBlockPattern, "`n")
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($seedPath, ($seedRaw.TrimEnd() + "`n" + $sqlBlock + "`n"), $utf8NoBom)

    $accountText = @"
Verbot 默认登录账号（仅首次初始化数据库时创建；首次成功登录后本文件会自动删除，请登录后立即修改密码）
用户名: $DefaultAccountUser
密码: $DefaultAccountPassword
"@
    [System.IO.File]::WriteAllText($defaultAccountFile, $accountText, $utf8NoBom)
    Write-Host "  [已写入] launcher\default-account.txt（用户名 $DefaultAccountUser，随机口令已写入文件）"
    Write-Host '  [提示] 默认账号口令为明文随包分发，建议首次登录后立即修改；升级安装不会覆盖已有数据。' -ForegroundColor Yellow
} else {
    Write-Host ''
    Write-Host '[跳过] 未内置默认登录账号：安装后需用本机验证码回显注册' -ForegroundColor Yellow
    if (Test-Path $defaultAccountFile) { Remove-Item $defaultAccountFile -Force }
    if (Test-Path $seedPath) {
        $seedRaw = [System.IO.File]::ReadAllText($seedPath, [System.Text.Encoding]::UTF8)
        $seedClean = [System.Text.RegularExpressions.Regex]::Replace($seedRaw, $defaultAccountBlockPattern, "`n").TrimEnd() + "`n"
        [System.IO.File]::WriteAllText($seedPath, $seedClean, (New-Object System.Text.UTF8Encoding($false)))
    }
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

if (Test-Path (Join-Path $Launcher 'mail-secret.dat')) {
    $problems += '仍存在旧版 mail-secret.dat（不得随包分发 SMTP 凭据）'
}
$launcherStartSrc = Join-Path $Root 'scripts\launcher\start.ps1'
$launcherStartDst = Join-Path $Launcher 'start.ps1'
if (-not (Test-Path $launcherStartDst)) {
    $problems += '缺少 launcher\start.ps1'
} elseif ((Get-FileHash $launcherStartSrc -Algorithm SHA256).Hash -ne (Get-FileHash $launcherStartDst -Algorithm SHA256).Hash) {
    $problems += 'launcher\start.ps1 与 scripts\launcher\start.ps1 不一致（启动器未同步）'
}
if (-not $SkipDefaultAccount -and -not (Test-Path $defaultAccountFile)) {
    $problems += '缺少 launcher\default-account.txt（内置默认登录账号）'
}

if ($problems.Count -gt 0) {
    Write-Host '[警告] 出厂检查发现问题：' -ForegroundColor Yellow
    $problems | ForEach-Object { Write-Host "  - $_" -ForegroundColor Yellow }
} else {
    Write-Host '  [通过] 无 .env / data / .py 残留，无内置 SMTP 凭据' -ForegroundColor Green
}

Write-Host ''
Write-Host '打包完成。分发前请确认：' -ForegroundColor Green
Write-Host '  1) 整个 portable-stage 目录（或重新生成的安装器）一起分发；'
Write-Host '  2) 不要把 %LOCALAPPDATA%\Verbot\data\config.env 发给别人；'
Write-Host '  3) 收件人首次启动会自动生成自己的一套密钥；'
Write-Host '  4) 默认登录账号在 launcher\default-account.txt（首次成功登录后自动删除，登录后请立即修改密码）。'
