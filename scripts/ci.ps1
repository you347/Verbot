<#
.SYNOPSIS
    Verbot 最小 CI 门禁（本地权威脚本；Gitee Go 只做包装）。

.DESCRIPTION
    不依赖运行中的 MySQL/Redis/8000/8082/5175：
      Environment  环境自检（Python 3.13/3.14、JDK21、Node 20+、mvn/npm）
      Contracts    scripts/check_contracts.py + git diff --check + 冲突标记
      Secrets      gitleaks（未安装则正则回退，只报 文件:行号，不打印值）
      Python       pytest -m "not live and not e2e"（ai-python）
      Java         mvn -q -f backend-java/pom.xml test -DskipTests=false
      Frontend     npm run type-check / type-check:tests / lint / test:run
      Migrations   scripts/check_migrations.py（只读，不连 DB；与 Linux CI 共用）

    任一步骤失败 → 退出码 1；总耗时超过 -TimeoutMinutes → 退出码 1。
    -Fast（默认）：任一步失败即停止后续步骤；-Full：继续跑完以收集全部失败。
    -SkipPython/-SkipJava/-SkipFrontend 用于静态门禁调试或分端执行。
    -DockerGates：额外跑多 worker（gate_harness_multiwoker.py）、P1 stop/WS
    （gate_p1_stop_ws.py）、outbox→WS（gate_outbox_ws_e2e.py）、reconciler
    （gate_harness_reconciler_e2e.py）、H3-02 恢复全栈（gate_h3_recovery_e2e.py）、
    W6 真实告警 firing（gate_w6_alert_e2e.py）与 W8 迁移/升级
    （gate_w8_migrations_e2e.py）；需要 Docker daemon 与沙箱镜像，默认关闭。
    -BrowserGates：额外跑 WebSocket 重连 + 系统 Edge 浏览器维度
    （gate_ws_reconnect_e2e.py）；需要 Playwright + Edge，默认关闭。

    退出码：0 = 通过；1 = 失败/超时。
#>
[CmdletBinding()]
param(
    [switch]$Fast,
    [switch]$Full,
    [switch]$SkipPython,
    [switch]$SkipJava,
    [switch]$SkipFrontend,
    [switch]$DockerGates,
    [switch]$BrowserGates,
    [int]$TimeoutMinutes = 15
)

$ErrorActionPreference = 'Continue'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

$RepoRoot = Split-Path -Parent $PSScriptRoot
$Started = [System.Diagnostics.Stopwatch]::StartNew()
$script:Results = New-Object System.Collections.ArrayList
$script:FailCount = 0
$script:Abort = $false
$script:BudgetExceeded = $false
$script:PythonCmd = $null

function Add-StepResult {
    param([string]$Step, [string]$Status, [double]$Seconds, [string]$Detail)
    [void]$script:Results.Add([pscustomobject]@{
        Step    = $Step
        Status  = $Status
        Seconds = [math]::Round($Seconds, 1)
        Detail  = $Detail
    })
}

function Assert-LastExit {
    param([string]$What)
    if ($LASTEXITCODE -ne 0) {
        throw ("{0} 退出码 {1}" -f $What, $LASTEXITCODE)
    }
}

function Run-Step {
    param([string]$Name, [scriptblock]$Body)
    if ($script:Abort) {
        Add-StepResult $Name 'SKIP' 0 '前序失败或超出预算，未执行'
        return
    }
    Write-Host ""
    Write-Host ("--- " + $Name + " ---")
    $stepWatch = [System.Diagnostics.Stopwatch]::StartNew()
    try {
        & $Body
        $stepWatch.Stop()
        Add-StepResult $Name 'PASS' $stepWatch.Elapsed.TotalSeconds ''
    } catch {
        $stepWatch.Stop()
        Add-StepResult $Name 'FAIL' $stepWatch.Elapsed.TotalSeconds $_.Exception.Message
        $script:FailCount++
        if (-not $Full) { $script:Abort = $true }
    }
    if ($Started.Elapsed.TotalMinutes -gt $TimeoutMinutes) {
        $script:BudgetExceeded = $true
        $script:Abort = $true
    }
}

# ---------------------------------------------------------------------------
# Python 探测：优先带 pytest 的解释器，避免选到空 .venv
# ---------------------------------------------------------------------------
function Get-CandidatePrefix {
    param([object[]]$Command)
    if ($Command.Count -gt 1) { return @($Command[1..($Command.Count - 1)]) }
    return @()
}

function Test-PythonCandidate {
    param([object[]]$Command)
    $prefix = Get-CandidatePrefix $Command
    $nativeArgs = @($prefix) + @('-c', 'import sys; print(str(sys.version_info[0]) + chr(46) + str(sys.version_info[1]))')
    try {
        $output = & $Command[0] @nativeArgs 2>$null
        if ($LASTEXITCODE -eq 0) {
            $version = [string]($output | Select-Object -Last 1)
            if ($version -match '^\d+\.\d+$') {
                return $version.Trim()
            }
        }
    } catch { }
    return $null
}

function Test-PythonPytest {
    param([object[]]$Command)
    $prefix = Get-CandidatePrefix $Command
    $nativeArgs = @($prefix) + @('-c', 'import pytest')
    try {
        & $Command[0] @nativeArgs 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

function Resolve-PythonCommand {
    $candidates = New-Object System.Collections.ArrayList

    if ($env:VERBOT_PYTHON) {
        [void]$candidates.Add(@($env:VERBOT_PYTHON))
    }
    $python = Get-Command python -ErrorAction SilentlyContinue
    if ($python) { [void]$candidates.Add(@($python.Source)) }
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) { [void]$candidates.Add(@($pyLauncher.Source, '-3')) }
    $venvWindows = Join-Path (Join-Path $RepoRoot '.venv') 'Scripts\python.exe'
    $venvUnix = Join-Path (Join-Path $RepoRoot '.venv') 'bin/python'
    if (Test-Path -LiteralPath $venvWindows -PathType Leaf) { [void]$candidates.Add(@($venvWindows)) }
    if (Test-Path -LiteralPath $venvUnix -PathType Leaf) { [void]$candidates.Add(@($venvUnix)) }
    $python3 = Get-Command python3 -ErrorAction SilentlyContinue
    if ($python3) { [void]$candidates.Add(@($python3.Source)) }

    $fallback = $null
    foreach ($candidate in $candidates) {
        $version = Test-PythonCandidate $candidate
        if (-not $version) { continue }
        $hasPytest = Test-PythonPytest $candidate
        if ($hasPytest) {
            return [pscustomobject]@{ Command = $candidate; Version = $version; HasPytest = $true }
        }
        if ($null -eq $fallback) {
            $fallback = [pscustomobject]@{ Command = $candidate; Version = $version; HasPytest = $false }
        }
    }
    return $fallback
}

function Invoke-Python {
    param([string[]]$Arguments)
    if ($null -eq $script:PythonCmd) {
        throw "Python 未就绪（Environment 步骤失败）"
    }
    $command = $script:PythonCmd.Command
    $all = @(Get-CandidatePrefix $command) + @($Arguments)
    & $command[0] @all
}

# ---------------------------------------------------------------------------
# 步骤实现
# ---------------------------------------------------------------------------
function Step-Environment {
    Write-Host ("repo = " + $RepoRoot)

    $git = Get-Command git -ErrorAction SilentlyContinue
    if (-not $git) { throw "git 未安装" }
    $gitVersion = & git --version
    Assert-LastExit 'git --version'
    Write-Host ("git = " + ($gitVersion -join ' '))

    $resolved = Resolve-PythonCommand
    if ($null -eq $resolved) { throw "未找到可用 Python（需要 3.13/3.14）" }
    $script:PythonCmd = $resolved
    Write-Host ("Python {0} = {1}" -f $resolved.Version, ($resolved.Command -join ' '))
    if ($resolved.Version -notmatch '^3\.(13|14)$') {
        throw ("Python 版本 {0} 不在 CI 约定范围（3.13/3.14）" -f $resolved.Version)
    }
    if (-not $SkipPython -and -not $resolved.HasPytest) {
        throw "所选 Python 未安装 pytest（先 pip install -r ai-python/requirements.txt）"
    }

    if (-not $SkipJava) {
        $java = Get-Command java -ErrorAction SilentlyContinue
        if (-not $java) { throw "java 未安装（需要 JDK21）" }
        $javaOutput = & java -version 2>&1
        Assert-LastExit 'java -version'
        $javaText = ($javaOutput | ForEach-Object { "$_" }) -join "`n"
        if ($javaText -notmatch 'version "(\d+)') { throw "无法解析 java -version 输出" }
        $javaMajor = [int]$Matches[1]
        Write-Host ("Java major = " + $javaMajor)
        if ($javaMajor -ne 21) { throw ("JDK 21 required, found " + $javaMajor) }

        $maven = Get-Command mvn -ErrorAction SilentlyContinue
        if (-not $maven) { throw "mvn 未安装（需要 Maven 3.9+）" }
        $mavenOutput = & mvn -v 2>&1
        Assert-LastExit 'mvn -v'
        Write-Host (($mavenOutput | Select-Object -First 2) -join ' | ')
    }

    if (-not $SkipFrontend) {
        $node = Get-Command node -ErrorAction SilentlyContinue
        if (-not $node) { throw "node 未安装（需要 Node 20+）" }
        $nodeVersion = & node --version
        Assert-LastExit 'node --version'
        Write-Host ("node = " + $nodeVersion)
        if ($nodeVersion -notmatch '^v(\d+)') { throw "无法解析 node --version" }
        $nodeMajor = [int]$Matches[1]
        if ($nodeMajor -lt 20) { throw ("Node 20+ required, found " + $nodeMajor) }

        $npm = Get-Command npm -ErrorAction SilentlyContinue
        if (-not $npm) { throw "npm 未安装" }
        $npmVersion = & npm --version
        Assert-LastExit 'npm --version'
        Write-Host ("npm = " + $npmVersion)

        if (-not (Test-Path -LiteralPath (Join-Path (Join-Path $RepoRoot 'frontend') 'node_modules') -PathType Container)) {
            throw "frontend/node_modules 缺失（先执行 npm --prefix frontend ci）"
        }
    }
}

function Step-Contracts {
    $contractScript = Join-Path $PSScriptRoot 'check_contracts.py'
    Write-Host ("python " + $contractScript)
    Invoke-Python @($contractScript) | Out-Host
    Assert-LastExit 'check_contracts.py'

    Write-Host "git diff --check ..."
    # 仓库存在历史 CRLF 文件：CR 视为行尾，避免误报 trailing whitespace
    & git -c core.whitespace=cr-at-eol diff --check 2>$null
    Assert-LastExit 'git diff --check'
    & git -c core.whitespace=cr-at-eol diff --cached --check 2>$null
    Assert-LastExit 'git diff --cached --check'

    $conflicts = & git grep -n -E '^(<<<<<<< |>>>>>>> )' -- . 2>$null
    $conflictExit = $LASTEXITCODE
    if ($conflictExit -eq 0) {
        $conflicts | ForEach-Object { Write-Host ("  " + $_) }
        throw "发现 Git 冲突标记"
    } elseif ($conflictExit -ne 1) {
        throw ("git grep 冲突标记扫描退出码 " + $conflictExit)
    }
    Write-Host "未发现空白错误/冲突标记"
}

function Find-SecretHits {
    $files = & git ls-files -co --exclude-standard
    Assert-LastExit 'git ls-files'

    $excludeFragments = @(
        '/node_modules/', '/.venv/', '/target/', '/doc/', '/.git/',
        '/__pycache__/', '/dist/', '/.run/', '/.workbuddy', '/.pytest_cache/'
    )
    $excludeNames = @('package-lock.json', 'pnpm-lock.yaml')
    $binaryExtensions = @(
        '.png', '.jpg', '.jpeg', '.gif', '.ico', '.webp', '.bmp',
        '.pdf', '.zip', '.gz', '.7z', '.jar', '.class', '.war',
        '.woff', '.woff2', '.ttf', '.eot', '.mp3', '.wav', '.mp4', '.webm',
        '.onnx', '.bin', '.exe', '.dll', '.so', '.dylib', '.sqlite', '.db',
        '.pyc', '.pyo', '.xlsx', '.docx', '.pptx'
    )
    # 只放行字面量假 key/占位值；不按目录整体放行
    $allowExact = @(
        'sk-ABCDEFGHIJK123456', 'sk-supersecret123456', 'sk-abcdefghijklmnop',
        'change-me-shared-with-java', 'unit-internal-key', 'hunter2secret'
    )
    $patterns = @(
        [pscustomobject]@{ Name = 'openai-sk'; Regex = 'sk-[A-Za-z0-9]{16,}' },
        [pscustomobject]@{
            Name = 'secret-assignment'
            Regex = '(?<![A-Za-z0-9_])(DASHSCOPE_API_KEY|INTERNAL_KEY|JWT_SECRET|MYSQL_PASSWORD|REDIS_PASSWORD|API_KEY_SECRET|VERBOT_INTERNAL_KEY)\s*[=:]\s*[''"]?([A-Za-z0-9_\-\.]{12,})'
        },
        [pscustomobject]@{ Name = 'private-key'; Regex = '-----BEGIN [A-Z ]*PRIVATE KEY-----' },
        [pscustomobject]@{ Name = 'aws-access-key'; Regex = 'AKIA[0-9A-Z]{16}' }
    )

    $hits = New-Object System.Collections.ArrayList
    foreach ($relative in $files) {
        $normalized = $relative -replace '\\', '/'
        $lower = $normalized.ToLowerInvariant()
        $probe = '/' + $lower
        $leaf = [System.IO.Path]::GetFileName($normalized)
        if ($excludeNames -contains $leaf) { continue }
        if ($leaf -like '.env*') { continue }  # 不读取任何 .env / .env.example

        $skip = $false
        foreach ($fragment in $excludeFragments) {
            if ($probe.Contains($fragment)) { $skip = $true; break }
        }
        if ($skip) { continue }

        $extension = [System.IO.Path]::GetExtension($normalized).ToLowerInvariant()
        if ($binaryExtensions -contains $extension) { continue }

        $fullPath = Join-Path $RepoRoot $relative
        if (-not (Test-Path -LiteralPath $fullPath -PathType Leaf)) { continue }
        $fileInfo = Get-Item -LiteralPath $fullPath
        if ($fileInfo.Length -gt 2MB) { continue }

        try {
            $lines = @(Get-Content -LiteralPath $fullPath -Encoding UTF8 -ErrorAction Stop)
        } catch {
            continue
        }

        for ($index = 0; $index -lt $lines.Count; $index++) {
            $line = [string]$lines[$index]
            foreach ($pattern in $patterns) {
                $found = [regex]::Matches($line, $pattern.Regex)
                foreach ($match in $found) {
                    if ($pattern.Name -eq 'secret-assignment') {
                        $value = $match.Groups[2].Value
                        if ($allowExact -contains $value) { continue }
                        if ($value -match '^(change-me|unit-|test-|fake|dummy|example|placeholder|your-|xxxx|\$|<|%|\{)') { continue }
                    } elseif ($pattern.Name -eq 'private-key') {
                        # 测试夹具：server.pem 内容为 "-----BEGIN PRIVATE KEY-----\nPEM_MARKER\n"
                        if ($line -match 'PEM_MARKER') { continue }
                    } else {
                        if ($allowExact -contains $match.Value) { continue }
                    }
                    [void]$hits.Add(("{0}:{1} [{2}]" -f $normalized, ($index + 1), $pattern.Name))
                }
            }
        }
    }
    return $hits
}

function Step-Secrets {
    $gitleaks = Get-Command gitleaks -ErrorAction SilentlyContinue
    if ($gitleaks) {
        Write-Host "gitleaks 已安装，使用 .gitleaks.toml"
        & gitleaks detect --no-git --redact --config (Join-Path $RepoRoot '.gitleaks.toml') --source $RepoRoot --exit-code 1
        Assert-LastExit 'gitleaks detect'
        Write-Host "gitleaks 未发现密钥"
        return
    }

    Write-Host "[WARN] gitleaks 未安装，回退 PowerShell 正则扫描（只报位置，不打印命中值）"
    $hits = @(Find-SecretHits)
    if ($hits.Count -gt 0) {
        $hits | ForEach-Object { Write-Host ("  " + $_) }
        throw ("疑似密钥命中 {0} 处（值已省略）" -f $hits.Count)
    }
    Write-Host "正则回退扫描未发现密钥"
}

function Step-Python {
    if ($SkipPython) {
        Write-Host "SkipPython: 跳过 pytest"
        return
    }
    Push-Location (Join-Path $RepoRoot 'ai-python')
    try {
        # 已知 Python 3.14 原生 flake：TestClient 关闭与 Effect 队列线程在**全量套件**
        # 中偶发 access violation（单跑/小组合稳定）。CI 将使用 TestClient 的 16 个
        # 文件从主套件排除并逐文件单跑；不修测试语义、不跳过用例。
        $isolatedFiles = @(
            'tests/test_effect_queue.py',
            'tests/test_health.py',
            'tests/test_internal_memory_reindex.py',
            'tests/test_internal_memory_search.py',
            'tests/test_m1_acceptance.py',
            'tests/test_mandate_enforcement.py',
            'tests/test_p1_acceptance.py',
            'tests/test_v2a6_ws_ticket.py',
            'tests/test_voice_asr.py',
            'tests/test_voice_stream_endpoint.py',
            'tests/test_voice_tts.py',
            'tests/test_wake_endpoint.py',
            'tests/test_wb14_team_plan.py',
            'tests/test_wb15_team_run.py',
            'tests/test_wb7a_decompose.py',
            'tests/test_ws_auth.py'
        )
        $pytestArgs = @('-m', 'pytest', '-m', 'not live and not e2e', '-q', '--maxfail=1')
        foreach ($f in $isolatedFiles) { $pytestArgs += "--ignore=$f" }
        Invoke-Python @('-c', 'import pytest_timeout') 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
            $pytestArgs += '--timeout=180'
            Write-Host "pytest-timeout 已安装：追加 --timeout=180"
        }
        Write-Host ("python -m pytest " + ($pytestArgs -join ' '))
        Invoke-Python $pytestArgs | Out-Host
        Assert-LastExit 'pytest'

        foreach ($f in $isolatedFiles) {
            Write-Host ("python -m pytest {0} -q  # TestClient/effect native-flake isolation" -f $f)
            Invoke-Python @('-m', 'pytest', $f, '-q', '--maxfail=1') | Out-Host
            Assert-LastExit ("pytest " + $f)
        }
        Write-Host "（pytest -q 摘要行中的 skipped 数量即 live/e2e 排除后的跳过计数）"
    } finally {
        Pop-Location
    }
}

function Step-Java {
    if ($SkipJava) {
        Write-Host "SkipJava: 跳过 Maven"
        return
    }
    Push-Location $RepoRoot
    try {
        Write-Host "mvn -q -f backend-java/pom.xml test -DskipTests=false"
        & mvn -q -f backend-java/pom.xml test -DskipTests=false
        Assert-LastExit 'mvn test'
    } finally {
        Pop-Location
    }
}

function Step-Frontend {
    if ($SkipFrontend) {
        Write-Host "SkipFrontend: 跳过前端检查"
        return
    }
    Push-Location $RepoRoot
    try {
        foreach ($task in @('type-check', 'type-check:tests', 'lint')) {
            Write-Host ("npm --prefix frontend run " + $task)
            & npm --prefix frontend run $task
            Assert-LastExit ("npm run " + $task)
        }
        Write-Host "npm --prefix frontend run test:run -- --reporter=dot"
        & npm --prefix frontend run test:run -- --reporter=dot
        Assert-LastExit 'npm run test:run'
    } finally {
        Pop-Location
    }
}

function Step-Migrations {
    # 跨平台实现：与 GitHub Actions 共用同一份校验逻辑；.ps1 仅保留作旧入口。
    $migrationScript = Join-Path $PSScriptRoot 'check_migrations.py'
    Write-Host ("python " + $migrationScript)
    Invoke-Python @($migrationScript) | Out-Host
    Assert-LastExit 'check_migrations.py'
}

function Step-DockerGates {
    $docker = Get-Command docker -ErrorAction SilentlyContinue
    if (-not $docker) {
        throw "Docker 不可用：-DockerGates 需要 Docker daemon（MySQL/Redis/沙箱镜像）"
    }
    & docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        throw "Docker daemon 不可用：请先启动 Docker Desktop/daemon"
    }
    Push-Location $RepoRoot
    try {
        Write-Host "mvn -q -f backend-java/pom.xml -DskipTests package"
        & mvn -q -f backend-java/pom.xml -DskipTests package
        Assert-LastExit 'mvn package'
        $jar = Get-ChildItem (Join-Path $RepoRoot 'backend-java/target') -Filter 'verbot-backend-*.jar' |
            Where-Object { $_.Name -notlike '*.original' } |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($null -eq $jar) { throw "未找到 backend-java/target/verbot-backend-*.jar" }

        Write-Host ("python scripts/gate_harness_multiwoker.py --jar " + $jar.FullName)
        Invoke-Python @('-u', 'scripts/gate_harness_multiwoker.py', '--jar', $jar.FullName) | Out-Host
        Assert-LastExit 'gate_harness_multiwoker.py'

        Write-Host "python scripts/gate_p1_stop_ws.py --skip-build"
        Invoke-Python @('-u', 'scripts/gate_p1_stop_ws.py', '--skip-build') | Out-Host
        Assert-LastExit 'gate_p1_stop_ws.py'

        Write-Host "python scripts/gate_outbox_ws_e2e.py --skip-build"
        Invoke-Python @('-u', 'scripts/gate_outbox_ws_e2e.py', '--skip-build') | Out-Host
        Assert-LastExit 'gate_outbox_ws_e2e.py'

        Write-Host "python scripts/gate_harness_reconciler_e2e.py --skip-build"
        Invoke-Python @('-u', 'scripts/gate_harness_reconciler_e2e.py', '--skip-build') | Out-Host
        Assert-LastExit 'gate_harness_reconciler_e2e.py'

        Write-Host "python scripts/gate_h3_recovery_e2e.py --skip-build --effect-resume --chaos"
        Invoke-Python @('-u', 'scripts/gate_h3_recovery_e2e.py', '--skip-build', '--effect-resume', '--chaos') | Out-Host
        Assert-LastExit 'gate_h3_recovery_e2e.py'

        Write-Host "python scripts/gate_w6_alert_e2e.py --skip-build"
        Invoke-Python @('-u', 'scripts/gate_w6_alert_e2e.py', '--skip-build') | Out-Host
        Assert-LastExit 'gate_w6_alert_e2e.py'

        Write-Host "python scripts/gate_w8_migrations_e2e.py"
        Invoke-Python @('-u', 'scripts/gate_w8_migrations_e2e.py') | Out-Host
        Assert-LastExit 'gate_w8_migrations_e2e.py'
    } finally {
        Pop-Location
    }
}

function Step-BrowserGates {
    Push-Location $RepoRoot
    try {
        Write-Host "python scripts/gate_ws_reconnect_e2e.py"
        Invoke-Python @('-u', 'scripts/gate_ws_reconnect_e2e.py') | Out-Host
        Assert-LastExit 'gate_ws_reconnect_e2e.py'
    } finally {
        Pop-Location
    }
}

function Write-Summary {
    Write-Host ""
    Write-Host "=== 汇总 ==="
    foreach ($result in $script:Results) {
        Write-Host ("[{0}] {1,-12} {2,7:N1}s  {3}" -f $result.Status, $result.Step, $result.Seconds, $result.Detail)
    }
    Write-Host ("总耗时: {0:N1}s / 预算: {1} min" -f $Started.Elapsed.TotalSeconds, $TimeoutMinutes)
    if ($script:BudgetExceeded) {
        Write-Host "[FAIL] 超出时间预算"
    }
    if ($script:FailCount -gt 0) {
        Write-Host ("[FAIL] 失败步骤数: " + $script:FailCount)
    }
    if ($script:FailCount -eq 0 -and -not $script:BudgetExceeded) {
        Write-Host "[PASS] 全部门禁通过"
    }
}

# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
Write-Host "=== Verbot CI gate (R-06) ==="
$mode = 'Fast'
if ($Full) { $mode = 'Full' }
Write-Host ("mode = " + $mode + " ; timeout = " + $TimeoutMinutes + " min ; repo = " + $RepoRoot)
if ($Fast) { Write-Host "Fast 开关已显式指定（默认行为相同）" }

Push-Location $RepoRoot
try {
    Run-Step 'Environment' { Step-Environment }
    Run-Step 'Contracts' { Step-Contracts }
    Run-Step 'Secrets' { Step-Secrets }
    Run-Step 'Python' { Step-Python }
    Run-Step 'Java' { Step-Java }
    Run-Step 'Frontend' { Step-Frontend }
    Run-Step 'Migrations' { Step-Migrations }
    if ($DockerGates) {
        Run-Step 'DockerGates' { Step-DockerGates }
    }
    if ($BrowserGates) {
        Run-Step 'BrowserGates' { Step-BrowserGates }
    }
    Write-Summary
} finally {
    Pop-Location
}

if ($script:FailCount -gt 0 -or $script:BudgetExceeded) { exit 1 }
exit 0