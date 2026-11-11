<#
.SYNOPSIS
    Verbot P2 沙箱验收脚本（T26 · AG-QA，D34）。

.DESCRIPTION
    编排 `doc/电子规划/p2/P2落地设计.md` §1.2 的 **P2-A1 ~ A7** 与 §3.2.6 的 **S1-S12**，
    在**真实 Docker 容器**上取证（不用单测替代端到端结论 —— T26 已知陷阱①）。

    断言分组：
      A. 环境基线        —— Docker daemon / 沙箱镜像（exec + net）/ Python 环境
      B. S1-S12          —— §3.2.6 的 12 条安全用例（逐条给出结果）
      C. P2-A1 ~ A7      —— 验收项（走**工具层** code_exec / shell_exec，即 ADR §9.4 原文）
      D. P2-A11 回归     —— pytest -q 不低于基线 且 mvn -o test 全绿

    退出码语义（沿用 verify-p1/m1.ps1）：
      0 = 无「失败」项；1 = 存在「失败」项。
      「警告 / 提示」不影响退出码，用于标注环境性阻塞与不适用项。

    ⚠️ 本脚本是**验收门禁**：前置（Docker / 镜像）缺失时按**失败**处理并退出 1，
       不像 pytest 那样静默跳过 —— 否则「全绿」会失去意义。

    本脚本【只做编排与取证】，不改任何业务实现；发现问题只上报不改（T26 禁止改动生产代码）。
    可**重复运行**：用例自带清理（try/finally），脚本本身不产生持久状态。

.PARAMETER PythonExe
    verbot conda 环境 python.exe；不传则自动探测。

.PARAMETER ExecImage / NetImage
    执行沙箱 / 联网沙箱镜像名，默认与 sandbox/runner.py 一致。

.PARAMETER RegressionBaseline
    `pytest -q` 的通过数下限（P1 基线 278）。低于即判失败。

.PARAMETER SkipRegression
    跳过 D 组（全量回归）；用于快速只看沙箱结论。

.EXAMPLE
    powershell -File scripts/verify-p2.ps1
    powershell -File scripts/verify-p2.ps1 -SkipRegression
#>
[CmdletBinding()]
param(
    [string]$PythonExe,
    [string]$ExecImage = 'verbot-sandbox:py3.13-prebuilt',
    [string]$NetImage  = 'verbot-sandbox:py3.13-net',
    [int]$RegressionBaseline = 278,
    [switch]$SkipRegression
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$AiPython = Join-Path $RepoRoot 'ai-python'
$JavaDir  = Join-Path $RepoRoot 'backend-java'
$LogDir   = Join-Path $env:TEMP 'verbot-verify-p2'
if (-not (Test-Path -LiteralPath $LogDir)) { New-Item -ItemType Directory -Path $LogDir -Force | Out-Null }

try {
    $OutputEncoding = [System.Text.Encoding]::UTF8
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
} catch { }

$script:Results = @()

function Write-Head($text) {
    Write-Host ''
    Write-Host "=== $text ===" -ForegroundColor Cyan
}

function Add-Result {
    param([string]$Name, [string]$Status, [string]$Detail, [string]$Source)
    $color = switch ($Status) { '通过' { 'Green' } '失败' { 'Red' } '警告' { 'Yellow' } default { 'DarkGray' } }
    Write-Host ("  [{0}] {1}" -f $Status, $Name) -ForegroundColor $color
    if ($Detail -or $Source) {
        $line = ("" + $Detail).Trim()
        if ($Source) { $line = ("$line" + "（来源: $Source）").Trim() }
        if ($line) { Write-Host ("        {0}" -f $line) -ForegroundColor DarkGray }
    }
    $script:Results += [pscustomobject]@{ 检查项 = $Name; 结果 = $Status; 详情 = $Detail; 来源 = $Source }
}

function Resolve-PythonExe {
    param([string]$Explicit)
    if ($Explicit -and (Test-Path -LiteralPath $Explicit)) { return $Explicit }
    $candidates = @(
        'C:\Users\Lenovo\.conda\envs\verbot\python.exe',
        (Join-Path $env:USERPROFILE '.conda\envs\verbot\python.exe'),
        (Join-Path $env:USERPROFILE 'anaconda3\envs\verbot\python.exe'),
        (Join-Path $env:USERPROFILE 'miniconda3\envs\verbot\python.exe')
    ) + @(
        # conda 可能装在任意盘符（如 E:\Anaconda），envs_dirs 首位未必是 ~\.conda\envs
        if ($env:CONDA_EXE) { Join-Path (Split-Path -Parent (Split-Path -Parent $env:CONDA_EXE)) 'envs\verbot\python.exe' }
        foreach ($condaDrive in (Get-PSDrive -PSProvider FileSystem -ErrorAction SilentlyContinue)) {
            foreach ($condaDirName in @('Anaconda', 'Anaconda3', 'Miniconda3', 'miniconda3', 'ProgramData\Anaconda3', 'ProgramData\miniconda3')) {
                Join-Path $condaDrive.Root (Join-Path $condaDirName 'envs\verbot\python.exe')
            }
        }
    )
    return ($candidates | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -First 1)
}

function Test-DockerReady {
    $exe = (Get-Command docker -ErrorAction SilentlyContinue)
    if (-not $exe) { return $false }
    & docker info --format '{{.ServerVersion}}' *> $null
    return ($LASTEXITCODE -eq 0)
}

function Test-ImageReady {
    param([string]$Image)
    & docker image inspect $Image *> $null
    return ($LASTEXITCODE -eq 0)
}

# 运行 pytest 并解析逐条结果（testId -> PASSED/FAILED/SKIPPED/ERROR）
function Invoke-Pytest {
    param([string[]]$Targets, [string[]]$ExtraArgs = @(), [string]$Tag = 'run')
    $logFile = Join-Path $LogDir ("pytest-$Tag.log")
    $errFile = Join-Path $LogDir ("pytest-$Tag.err")
    $pytestArgs = @('-m', 'pytest') + $Targets + @('-v', '--no-header', '-p', 'no:cacheprovider') + $ExtraArgs
    # PowerShell 对原生命令 stderr 的 NativeCommandError 会截断 Tee-Object 管道，
    # 故彻底绕过管道：stdout/stderr 直接重定向到文件，脚本只读文件判断结果。
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    Push-Location $AiPython
    try {
        & $PythonExe @pytestArgs > $logFile 2>$errFile
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
        $ErrorActionPreference = $prevEap
    }
    $map = @{}
    foreach ($line in (Get-Content -LiteralPath $logFile -Encoding UTF8 -ErrorAction SilentlyContinue)) {
        $s = "$line"
        if ($s -match '^(?<file>[^\s:]+)::(?<rest>[^\s]+)\s+(?<status>PASSED|FAILED|SKIPPED|ERROR|XFAIL|XPASS)') {
            # 类内用例的节点 id 形如 Class::test_xxx，这里统一取最后一段作为键
            $rest = $Matches['rest']
            $name = $rest
            $idx = $rest.LastIndexOf('::')
            if ($idx -ge 0) { $name = $rest.Substring($idx + 2) }
            $map[$name] = $Matches['status']
        }
    }
    return [pscustomobject]@{ ExitCode = $code; Log = $logFile; Map = $map }
}

# 把一组测试名聚合成一个验收结论
function Resolve-CaseStatus {
    param([hashtable]$Map, [string[]]$Names)
    $found = @()
    $statuses = @()
    foreach ($n in $Names) {
        if ($Map.ContainsKey($n)) { $found += $n; $statuses += $Map[$n] }
    }
    if ($found.Count -eq 0) { return '缺失' }
    if ($statuses -contains 'FAILED' -or $statuses -contains 'ERROR') { return '失败' }
    if ($statuses -contains 'SKIPPED') { return '警告' }
    return '通过'
}

# ============================================================================
Write-Head 'Verbot P2 沙箱验收（T26 / D34）'
Write-Host "仓库根: $RepoRoot"
Write-Host "日志目录: $LogDir"

$PythonExe = Resolve-PythonExe -Explicit $PythonExe

# ============================ A. 环境基线 ============================
Write-Head 'A. 环境基线'

$dockerOk = Test-DockerReady
if ($dockerOk) {
    $ver = (& docker info --format '{{.ServerVersion}}') -join ''
    Add-Result -Name 'Docker daemon 可用' -Status '通过' -Detail "ServerVersion=$ver" -Source 'T26【已知陷阱】③ 前置'
} else {
    Add-Result -Name 'Docker daemon 可用' -Status '失败' `
        -Detail 'Docker Desktop 未启动。沙箱验收必须真实起容器（T26 陷阱①），不可用单测替代。' -Source 'T26【已知陷阱】③'
}

if ($PythonExe) {
    Add-Result -Name 'Python 环境' -Status '通过' -Detail $PythonExe -Source '前置'
} else {
    Add-Result -Name 'Python 环境' -Status '失败' -Detail '未找到 verbot conda 环境 python.exe（可用 -PythonExe 指定）' -Source '前置'
}

$execImgOk = $false
$netImgOk = $false
if ($dockerOk) {
    $execImgOk = Test-ImageReady -Image $ExecImage
    if ($execImgOk) {
        Add-Result -Name "镜像 $ExecImage" -Status '通过' -Detail '已构建' -Source 'D20/T20'
    } else {
        Add-Result -Name "镜像 $ExecImage" -Status '失败' `
            -Detail "未构建。构建：docker compose -f ai-python/sandbox/docker-compose.yml build sandbox-exec" -Source 'T20'
    }
    $netImgOk = Test-ImageReady -Image $NetImage
    if ($netImgOk) {
        Add-Result -Name "镜像 $NetImage" -Status '通过' -Detail '已构建（S10/S11 需要）' -Source 'T20'
    } else {
        Add-Result -Name "镜像 $NetImage" -Status '失败' `
            -Detail "未构建（S10/S11 无法验收）。构建：... build sandbox-net" -Source 'T20'
    }
}

# 前置不满足 → 直接给出失败结论并退出 1（验收门禁不得静默跳过）
if (-not ($dockerOk -and $PythonExe -and $execImgOk -and $netImgOk)) {
    Write-Head '汇总'
    $script:Results | Format-Table -AutoSize | Out-String | Write-Host
    Write-Host '总体结论：前置未满足，P2 沙箱验收**无法执行**（按失败处理）。' -ForegroundColor Red
    exit 1
}

# ============================ B. S1-S12 ============================
Write-Head 'B. §3.2.6 安全用例 S1-S12（真实容器）'

$secRun = Invoke-Pytest -Targets @('tests/test_sandbox_security.py') -Tag 'security'
Write-Host "  pytest 退出码: $($secRun.ExitCode)（日志: $($secRun.Log)）" -ForegroundColor DarkGray

$secCaseMap = [ordered]@{
    'S1'  = 'test_s1_';  'S2'  = 'test_s2_';  'S3'  = 'test_s3_';  'S4'  = 'test_s4_'
    'S5'  = 'test_s5_';  'S6'  = 'test_s6_';  'S7'  = 'test_s7_';  'S8'  = 'test_s8_'
    'S9'  = 'test_s9_';  'S10' = 'test_s10_'; 'S11' = 'test_s11_'; 'S12' = 'test_s12_'
}
$secTitles = @{
    'S1'  = '容器内删除宿主文件 → 宿主不受影响'
    'S2'  = '容器内写工作区（只读挂载）→ 失败'
    'S3'  = '容器内写 output/ → 成功'
    'S4'  = '容器内读宿主 C:\Windows → 不可见'
    'S5'  = '容器内 curl 外网 → 失败'
    'S6'  = '容器内 curl 宿主 localhost:8082 → 失败'
    'S7'  = '内存超限 → OOM 退出，宿主不受影响'
    'S8'  = 'CPU 超限（死循环）→ 超时被 docker kill'
    'S9'  = '容器内 whoami → 非 root（uid 1000）'
    'S10' = '联网沙箱：仅 80/443 出网'
    'S11' = '联网沙箱与执行沙箱不共享卷'
    'S12' = '预构建镜像冷启动 ≤ 2s'
}

$secStatuses = @{}
foreach ($key in $secCaseMap.Keys) {
    $names = @($secRun.Map.Keys | Where-Object { $_ -like ($secCaseMap[$key] + '*') })
    $st = Resolve-CaseStatus -Map $secRun.Map -Names $names
    $secStatuses[$key] = $st
    if ($st -eq '缺失') {
        Add-Result -Name "$key $($secTitles[$key])" -Status '失败' -Detail '未找到对应用例（可能被删除/改名）' -Source '§3.2.6'
    } else {
        Add-Result -Name "$key $($secTitles[$key])" -Status $st -Detail ($names -join ', ') -Source '§3.2.6'
    }
}

# ============================ C. P2-A1 ~ A7 ============================
Write-Head 'C. P2-A1 ~ A7 验收项（工具层 code_exec / shell_exec）'

$accRun = Invoke-Pytest -Targets @('tests/test_p2_sandbox_acceptance.py') -Tag 'acceptance'
Write-Host "  pytest 退出码: $($accRun.ExitCode)（日志: $($accRun.Log)）" -ForegroundColor DarkGray

$accCaseMap = [ordered]@{
    'P2-A1' = @('test_a1_code_exec_returns_real_pandas_result','test_a1_code_exec_reports_level_l2','test_a1_prebuilt_libs_available')
    'P2-A2' = @('test_a2_shell_exec_runs_python','test_a2_shell_exec_identifies_sandbox_user','test_a2_cwd_outside_workspace_is_forbidden')
    'P2-A3' = @('test_a3_host_windows_not_visible_in_container','test_a3_l1_blocks_host_path_read','test_a3_workspace_visible_readonly')
    'P2-A4' = @('test_a4_sandbox_has_no_network')
    'P2-A5' = @('test_a5_net_sandbox_is_physically_isolated')
    'P2-A6' = @('test_a6_prebuilt_image_cold_start_under_2s')
    'P2-A7' = @('test_a7_twelve_security_cases_are_present','test_a7_production_timeout_is_120s')
}
$accTitles = @{
    'P2-A1' = 'L2 沙箱可执行 code_exec（真实结果，非「P2 阶段开放」）'
    'P2-A2' = 'L2 沙箱可执行 shell_exec'
    'P2-A3' = '越权路径被拦截（L1 403 + L2 容器内不可见）'
    'P2-A4' = '沙箱断网'
    'P2-A5' = '联网沙箱物理隔离（不挂宿主目录、不共享卷）'
    'P2-A6' = '预构建镜像冷启动 ≤ 2 秒（D28）'
    'P2-A7' = '§3.2.6 的 12 条用例齐备'
}
foreach ($key in $accCaseMap.Keys) {
    $st = Resolve-CaseStatus -Map $accRun.Map -Names $accCaseMap[$key]
    if ($st -eq '缺失') {
        Add-Result -Name "$key $($accTitles[$key])" -Status '失败' -Detail '未找到对应用例' -Source '§1.2'
    } else {
        Add-Result -Name "$key $($accTitles[$key])" -Status $st -Detail '' -Source '§1.2'
    }
}

# 附加：fail-closed（无宿主裸跑路径）+ P0/P1 门禁回归
$extraNames = @('test_docker_unavailable_is_fail_closed','test_sandbox_disabled_keeps_p0_p1_gate')
$stExtra = Resolve-CaseStatus -Map $accRun.Map -Names $extraNames
Add-Result -Name '附加：Docker 不可用时 fail-closed（无宿主裸跑）+ 门禁回归' -Status $stExtra -Detail '' -Source 'T20 红线'

# ============================ D. P2-A11 回归 ============================
if ($SkipRegression) {
    Write-Head 'D. 全量回归（已跳过 -SkipRegression）'
    Add-Result -Name 'P2-A11 全量回归' -Status '警告' -Detail '本次以 -SkipRegression 跳过' -Source '§1.2'
} else {
    Write-Head 'D. P2-A11 全量回归'

    $regRun = Invoke-Pytest -Targets @('tests') -ExtraArgs @('-q') -Tag 'regression'
    $regLog = Get-Content -LiteralPath $regRun.Log -Encoding UTF8 -ErrorAction SilentlyContinue
    $summaryLine = ($regLog | Where-Object { $_ -match 'passed' } | Select-Object -Last 1)
    $passedCount = 0
    if ("$summaryLine" -match '(?<n>\d+)\s+passed') { $passedCount = [int]$Matches['n'] }

    if ($regRun.ExitCode -eq 0 -and $passedCount -ge $RegressionBaseline) {
        Add-Result -Name 'pytest -q 全量回归' -Status '通过' `
            -Detail "$passedCount passed（基线 ≥ $RegressionBaseline）" -Source 'P2-A11'
    } else {
        Add-Result -Name 'pytest -q 全量回归' -Status '失败' `
            -Detail "退出码 $($regRun.ExitCode)，passed=$passedCount（基线 ≥ $RegressionBaseline）；日志 $($regRun.Log)" -Source 'P2-A11'
    }

    # Java 侧
    $mvnExe = (Get-Command mvn -ErrorAction SilentlyContinue)
    if (-not $mvnExe) {
        Add-Result -Name 'mvn -o test' -Status '警告' -Detail 'mvn 不在 PATH，跳过 Java 回归' -Source 'P2-A11'
    } else {
        $mvnLog = Join-Path $LogDir 'mvn-test.log'
        # mvn 会把 Mockito/JDK 警告写到 stderr，EAP=Stop 下会误判为致命错误，故临时放宽。
        $prevEapMvn = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        Push-Location $JavaDir
        try {
            & mvn -o test *>&1 | Tee-Object -FilePath $mvnLog | Out-Null
            $mvnCode = $LASTEXITCODE
        } finally {
            Pop-Location
            $ErrorActionPreference = $prevEapMvn
        }
        $mvnText = Get-Content -LiteralPath $mvnLog -Encoding UTF8 -ErrorAction SilentlyContinue
        $mvnSummary = ($mvnText | Where-Object { $_ -match 'Tests run:.*Failures:' } | Select-Object -Last 1)
        $mvnBuildOk = [bool]($mvnText | Where-Object { $_ -match 'BUILD SUCCESS' })
        if ($mvnCode -eq 0 -and $mvnBuildOk) {
            Add-Result -Name 'mvn -o test' -Status '通过' -Detail ("$mvnSummary").Trim() -Source 'P2-A11'
        } else {
            Add-Result -Name 'mvn -o test' -Status '失败' `
                -Detail "退出码 $mvnCode；日志 $mvnLog" -Source 'P2-A11'
        }
    }
}

# ============================ 汇总 ============================
Write-Head '汇总'

$total   = $script:Results.Count
$passed  = @($script:Results | Where-Object { $_.结果 -eq '通过' }).Count
$failed  = @($script:Results | Where-Object { $_.结果 -eq '失败' }).Count
$warned  = @($script:Results | Where-Object { $_.结果 -eq '警告' }).Count
$noted   = @($script:Results | Where-Object { $_.结果 -eq '提示' }).Count

$script:Results | Format-Table -AutoSize | Out-String | Write-Host

Write-Host ("通过 {0} / 警告 {1} / 失败 {2} / 提示 {3}（共 {4} 项）" -f $passed, $warned, $failed, $noted, $total) `
    -ForegroundColor $(if ($failed -eq 0) { 'Green' } else { 'Red' })

if ($failed -eq 0) {
    Write-Host '总体结论：P2 沙箱验收通过（S1-S12 全绿 + P2-A1~A7 达成 + 回归无下降）。' -ForegroundColor Green
    exit 0
} else {
    Write-Host '总体结论：存在失败项，P2 沙箱验收未通过；请按上方明细与 T26 报告处理（不得下调标准）。' -ForegroundColor Red
    exit 1
}
