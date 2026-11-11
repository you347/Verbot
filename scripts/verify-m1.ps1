<#
.SYNOPSIS
    Verbot M1 多 Agent 最小闭环端到端验收（M1-H · AG-QA，M1 达标的最终门禁）。

.DESCRIPTION
    编排《M1 最小闭环任务书》M1-H【验收】的端到端断言，并对真实运行中的服务取证：
      1. 闭环八步是否可真实跑通（创建 Agent→分配任务→请求信息→放行/审批→转发→
         结构化结果→更新共享记忆→管理者汇总）；
      2. 「规则请求零 LLM 调用」证据（静态 + 运行期）；
      3. M1 子集逐条留证（测试 1/2/4/5/6/8/9/10）。

    退出码语义（沿用 verify-p1.ps1）：无「失败」项 → 0；存在「失败」项 → 1。
    （「警告 / 提示」不影响退出码，用于标注环境性阻塞与不适用项。）

    断言分组与来源：
      A. 环境基线         —— Java:8082 / Python:8000 / MySQL / Redis 监听
      B. 确定性验收套件   —— ai-python/tests/test_m1_acceptance.py（进程内，逐条留证）
      C. 真实 HTTP 链路   —— 登录→创建 Agent→创建任务→下发执行（对真实服务取证）
      D. 未接线项与阻塞   —— 通信中心是否挂 HTTP 路由 / Java→Python 下发执行可用性

    本脚本【只做编排与取证】，不改任何业务实现；发现问题只上报不改。
    真实链路断言使用 demo 账号；探针会创建 1 个 Agent + 1 个任务用于取证，
    结束时尽力清理（任务经 SQL 删除、Agent 经 DELETE 接口软删）。

.PARAMETER JavaBaseUrl / PythonBaseUrl
    Java / Python 服务基址，默认 http://127.0.0.1:8082 / http://127.0.0.1:8000。

.PARAMETER AppUser / AppPassword
    应用登录账号，默认 demo / VerbotDemo2026!。

.PARAMETER User / Password / Database / MysqlExe
    MySQL 连接参数。未显式传参时：Password 依次取环境变量 MYSQL_PASSWORD、
    ai-python\.env 的 MYSQL_PASSWORD。

.PARAMETER RedisPort
    Redis 端口，默认 6380。

.PARAMETER PythonExe
    verbot conda 环境 python.exe；不传则自动探测。

.EXAMPLE
    .\scripts\verify-m1.ps1 -Password 123456
#>
[CmdletBinding()]
param(
    [string]$JavaBaseUrl = 'http://127.0.0.1:8082',
    [string]$PythonBaseUrl = 'http://127.0.0.1:8000',
    [string]$AppUser = 'demo',
    [string]$AppPassword = 'VerbotDemo2026!',
    [string]$User = 'root',
    [string]$Password,
    [string]$Database = 'verbot',
    [string]$MysqlExe,
    [int]$RedisPort = 6380,
    [string]$PythonExe
)

$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot

function Write-Head($text) {
    Write-Host ''
    Write-Host "=== $text ===" -ForegroundColor Cyan
}

$script:Results = @()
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

function Test-Port {
    param([int]$Port, [string]$TargetHost = '127.0.0.1', [int]$TimeoutMs = 800)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($TargetHost, $Port, $null, $null)
        $ok = $iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)
        if ($ok) { $client.EndConnect($iar) }
        return $ok
    }
    catch { return $false }
    finally { $client.Close() }
}

function Get-DotEnvScalar {
    param([string]$Path, [string]$Key)
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    foreach ($line in (Get-Content -LiteralPath $Path)) {
        if ($line -match ("^\s*" + [regex]::Escape($Key) + "\s*=\s*(.*)$")) {
            $v = $Matches[1].Trim()
            if ($v.Length -gt 0) { return $v }
        }
    }
    return $null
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

# ============================================================================
Write-Head 'Verbot M1 多 Agent 最小闭环端到端验收（M1-H）'

$DotEnvPath = Join-Path $RepoRoot 'ai-python\.env'
if (-not $Password) {
    if ($env:MYSQL_PASSWORD) { $Password = $env:MYSQL_PASSWORD }
    else { $Password = Get-DotEnvScalar -Path $DotEnvPath -Key 'MYSQL_PASSWORD' }
}
# 供子进程 Python 的 settings 读取（不回显明文）
if ($Password) { $env:MYSQL_PASSWORD = $Password }

$pyExe = Resolve-PythonExe -Explicit $PythonExe

$py8000Up = Test-Port -Port 8000
$java8082Up = Test-Port -Port 8082
$mysqlUp = Test-Port -Port 3307
$redisUp = Test-Port -Port $RedisPort

# ============================ A. 环境基线 ============================
Write-Head 'A. 环境基线'

if ($pyExe) { Add-Result -Name 'verbot Python 解释器' -Status '通过' -Detail "解释器：$pyExe" -Source '前置' }
else { Add-Result -Name 'verbot Python 解释器' -Status '失败' -Detail '未找到 conda 环境 verbot 的 python.exe' -Source '前置' }

Add-Result -Name 'Python 服务 :8000 监听' -Status $(if ($py8000Up) { '通过' } else { '失败' }) `
    -Detail $(if ($py8000Up) { '' } else { '服务未启动，真实链路与进程内验收无法取证' }) -Source '前置'
Add-Result -Name 'Java 服务 :8082 监听' -Status $(if ($java8082Up) { '通过' } else { '失败' }) `
    -Detail $(if ($java8082Up) { '' } else { '服务未启动，真实 HTTP 链路无法取证' }) -Source '前置'
Add-Result -Name 'MySQL :3307 监听' -Status $(if ($mysqlUp) { '通过' } else { '警告' }) `
    -Detail $(if ($mysqlUp) { '' } else { '未监听，落库断言将跳过' }) -Source '前置'
Add-Result -Name 'Redis :6380 监听' -Status $(if ($redisUp) { '通过' } else { '警告' }) `
    -Detail $(if ($redisUp) { '' } else { '未监听，私有短期记忆断言将降级' }) -Source '前置'

# ============================ B. 确定性验收套件 ============================
Write-Head 'B. 确定性验收套件（进程内，逐条留证）'

if (-not $pyExe) {
    Add-Result -Name 'test_m1_acceptance.py' -Status '失败' -Detail '无 Python 解释器，跳过' -Source 'M1-H【验收】'
}
else {
    $aiDir = Join-Path $RepoRoot 'ai-python'
    $testFile = Join-Path $aiDir 'tests\test_m1_acceptance.py'
    if (-not (Test-Path -LiteralPath $testFile)) {
        Add-Result -Name 'test_m1_acceptance.py' -Status '失败' -Detail "未找到 $testFile" -Source 'M1-H【验收】'
    }
    else {
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        Push-Location $aiDir
        try {
            $pytestOut = & $pyExe -m pytest 'tests/test_m1_acceptance.py' -q --no-header -p no:cacheprovider 2>&1
            $pytestRc = $LASTEXITCODE
        }
        finally {
            Pop-Location
        }
        $ErrorActionPreference = $prevEap
        $pytestOut | Out-Host
        $summary = ($pytestOut | Where-Object { "$_" -match 'passed|failed|error' } | Select-Object -Last 1)
        $status = if ($pytestRc -eq 0) { '通过' } else { '失败' }
        Add-Result -Name 'test_m1_acceptance.py（测试 1/2/4/5/6/8/9/10 + 零 LLM 证据）' -Status $status `
            -Detail ("pytest 退出码={0}；{1}" -f $pytestRc, ("$summary").Trim()) -Source 'M1-H【验收】'
        Add-Result -Name '「规则请求零 LLM 调用」证据（静态 AST + 运行期哨兵）' `
            -Status $(if ($pytestRc -eq 0) { '通过' } else { '警告' }) `
            -Detail '见 test_m1_zero_llm_* 三例：规则引擎/调度器源码不引用 LLM；patch build_chat_model 为抛错哨兵后规则路径仍成功' `
            -Source 'M1-H【动作】零 LLM 证据'
    }
}

# ============================ C/D. 真实链路探针 ============================
Write-Head 'C/D. 真实 HTTP 链路 + 未接线项取证'

if (-not $pyExe -or -not $java8082Up -or -not $py8000Up) {
    Add-Result -Name '真实 HTTP 闭环链路' -Status '失败' `
        -Detail 'Python:8000 与 Java:8082 均需运行，当前无法取证' -Source 'M1-H【动作】'
}
else {
    $env:M1_REPO = $RepoRoot
    $env:M1_JAVA = $JavaBaseUrl
    $env:M1_PY = $PythonBaseUrl
    $env:M1_APP_USER = $AppUser
    $env:M1_APP_PASSWORD = $AppPassword
    $env:M1_DB = $Database
    $env:M1_DB_USER = $User
    $env:PYTHONIOENCODING = 'utf-8'
    $OutputEncoding = [System.Text.Encoding]::UTF8
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8

    $probeLog = Join-Path $env:TEMP 'verbot\m1_probe_raw.log'
    $null = New-Item -ItemType Directory -Force -Path (Split-Path -Parent $probeLog) -ErrorAction SilentlyContinue

    $probe = @'
import os, sys, inspect, json, time
from pathlib import Path

REPO = os.environ["M1_REPO"]
JAVA = os.environ["M1_JAVA"]
PY = os.environ["M1_PY"]
APP_USER = os.environ.get("M1_APP_USER", "demo")
APP_PASSWORD = os.environ.get("M1_APP_PASSWORD", "")
DB = os.environ.get("M1_DB", "verbot")
DB_USER = os.environ.get("M1_DB_USER", "root")

sys.path.insert(0, str(Path(REPO) / "ai-python"))


def emit(status, name, detail, source):
    d = str(detail).replace("\r", " ").replace("\n", " ").replace("|", "/")[:600]
    print("RESULT|%s|%s|%s|%s" % (status, name, d, source), flush=True)


def live_chain():
    import httpx
    src = "M1-H【动作】闭环八步（真实 HTTP）"
    try:
        with httpx.Client(timeout=20.0) as c:
            login = c.post(JAVA + "/api/v1/auth/login",
                           json={"method": "password", "username": APP_USER, "password": APP_PASSWORD})
            if login.status_code != 200:
                emit("FAIL", "闭环① 登录 Java", "HTTP %s body=%s" % (login.status_code, login.text[:200]), src)
                return
            token = login.json()["data"]["token"]
            emit("PASS", "闭环① 登录 Java", "HTTP 200 token 已签发", src)
            h = {"Authorization": "Bearer " + token}

            created = c.post(JAVA + "/api/v1/agents", headers=h, json={
                "name": "M1验收Agent-%d" % int(time.time()), "role_description": "M1 端到端验收用",
                "system_prompt": "你是验收助手", "api_key_id": 1})
            if created.status_code != 200:
                emit("FAIL", "闭环① 创建 Agent", "HTTP %s body=%s" % (created.status_code, created.text[:240]), src)
                return
            agent_id = created.json()["data"]["id"]
            emit("PASS", "闭环① 创建 Agent", "agent_id=%s（能力契约等新字段随详情返回）" % agent_id, src)

            task = c.post(JAVA + "/api/v1/tasks", headers=h, json={
                "agent_id": agent_id, "input_text": "ping", "input_type": "text",
                "command_mode": "goal", "workspace_path": "verbot-m1-verify"})
            if task.status_code != 200:
                emit("FAIL", "闭环② 创建任务", "HTTP %s body=%s" % (task.status_code, task.text[:240]), src)
                return
            task_id = task.json()["data"]["task_id"]
            emit("PASS", "闭环② 创建任务", "task_id=%s" % task_id, src)

            executed = c.post(JAVA + "/api/v1/tasks/%s/execute" % task_id, headers=h)
            body = executed.text[:300]
            if executed.status_code == 200 and executed.json().get("code") == 200:
                emit("PASS", "闭环②→③ 下发执行到 Python", "HTTP 200 body=%s" % body, src)
            else:
                emit("FAIL", "闭环②→③ 下发执行到 Python",
                     "HTTP %s body=%s（阻塞：Java→Python /tasks/execute 不可用，见报告「阻塞与未接线项」）"
                     % (executed.status_code, body), src)

            try:
                c.delete(JAVA + "/api/v1/agents/%s" % agent_id, headers=h)
            except Exception:
                pass
            try:
                import pymysql
                from app.core.config import settings
                con = pymysql.connect(host=settings.mysql_host, port=settings.mysql_port,
                                      user=settings.mysql_user,
                                      password=settings.mysql_password.get_secret_value(),
                                      database=settings.mysql_database, charset="utf8mb4", autocommit=True)
                try:
                    with con.cursor() as cur:
                        cur.execute("DELETE FROM tasks WHERE id=%s", (task_id,))
                        con.commit()
                finally:
                    con.close()
                emit("NOTE", "探针清理", "已删除探针任务 task_id=%s；Agent 已软删" % task_id, src)
            except Exception as exc:
                emit("NOTE", "探针清理", "清理失败（不影响结论）：%s" % exc, src)
    except Exception as exc:
        emit("FAIL", "闭环真实 HTTP 链路", "探针异常 %s: %s" % (type(exc).__name__, exc), src)


def wiring_check():
    src = "M1-H【上报条件】未接线项"
    try:
        import app.routers as R
        refs = []
        for m in (R.internal, R.agent_draft, R.voice, R.ws):
            try:
                text = inspect.getsource(m)
            except Exception:
                continue
            if any(k in text for k in ("CommunicationHub", "get_communication_hub", "run_supervisor_task")):
                refs.append(m.__name__)
        if refs:
            emit("PASS", "通信中心/多 Agent 编排 已挂 HTTP 路由", "涉及模块：%s" % refs, src)
        else:
            emit("NOTE", "通信中心/多 Agent 编排 未挂 HTTP 路由",
                 "CommunicationHub / run_supervisor_task 仅存在于 app/core/**，无 HTTP 入口；"
                 "多 Agent 通信闭环当前仅能进程内触发（见 test_m1_acceptance.py）", src)
    except Exception as exc:
        emit("FAIL", "通信中心/多 Agent 编排 路由检查", "%s: %s" % (type(exc).__name__, exc), src)


def db_evidence():
    src = "M1-H【动作】落库证据"
    try:
        import pymysql
        from app.core.config import settings
        con = pymysql.connect(host=settings.mysql_host, port=settings.mysql_port,
                              user=settings.mysql_user,
                              password=settings.mysql_password.get_secret_value(),
                              database=settings.mysql_database, charset="utf8mb4", autocommit=True)
        try:
            with con.cursor() as cur:
                counts = {}
                for t in ("agent_messages", "work_reports", "llm_usage"):
                    try:
                        cur.execute("SELECT COUNT(*) FROM %s" % t)
                        counts[t] = cur.fetchone()[0]
                    except Exception as exc:
                        counts[t] = "ERR:%s" % type(exc).__name__
                cur.execute("SELECT COUNT(*) FROM tasks WHERE parent_task_id IS NOT NULL")
                child = cur.fetchone()[0]
            emit("NOTE", "落库概览（agent_messages/work_reports/llm_usage/子任务行）",
                 "agent_messages=%s work_reports=%s llm_usage=%s tasks.parent_task_id!=NULL=%s"
                 % (counts.get("agent_messages"), counts.get("work_reports"),
                    counts.get("llm_usage"), child), src)
        finally:
            con.close()
    except Exception as exc:
        emit("NOTE", "落库概览", "跳过（%s: %s）" % (type(exc).__name__, exc), src)


live_chain()
wiring_check()
db_evidence()
'@

    $probeFile = Join-Path $env:TEMP 'verbot\m1_probe.py'
    [System.IO.File]::WriteAllText($probeFile, $probe, (New-Object System.Text.UTF8Encoding($false)))

    $prevEapProbe = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $rawLines = & $pyExe $probeFile 2>&1
    $rawLines | Out-File -FilePath $probeLog -Encoding utf8 -ErrorAction SilentlyContinue
    $ErrorActionPreference = $prevEapProbe

    $statusMap = @{ 'PASS' = '通过'; 'FAIL' = '失败'; 'WARN' = '警告'; 'NOTE' = '提示' }
    foreach ($ln in $rawLines) {
        $s = "$ln"
        if ($s -match '^RESULT\|') {
            $parts = $s.Split('|')
            $code = $parts[1]
            $name = $parts[2]
            $detail = if ($parts.Count -gt 3) { $parts[3] } else { '' }
            $source = if ($parts.Count -gt 4) { $parts[4] } else { '' }
            $status = if ($statusMap.ContainsKey($code)) { $statusMap[$code] } else { '警告' }
            Add-Result -Name $name -Status $status -Detail $detail -Source $source
        }
    }

    if (-not ($script:Results | Where-Object { $_.来源 -match 'M1-H' -and $_.检查项 -match '闭环' })) {
        Add-Result -Name '真实链路探针执行' -Status '失败' `
                   -Detail "探针未产出闭环断言结果，原始输出见 $probeLog" -Source 'M1-H【动作】'
    }
}

# ============================ 汇总 ============================
Write-Head '汇总'

$total = $script:Results.Count
$passed = @($script:Results | Where-Object { $_.结果 -eq '通过' }).Count
$failed = @($script:Results | Where-Object { $_.结果 -eq '失败' }).Count
$warned = @($script:Results | Where-Object { $_.结果 -eq '警告' }).Count
$noted = @($script:Results | Where-Object { $_.结果 -eq '提示' }).Count

$script:Results | Format-Table -AutoSize | Out-String | Write-Host

Write-Host ("通过 {0} / 警告 {1} / 失败 {2} / 提示 {3}（共 {4} 项）" -f $passed, $warned, $failed, $noted, $total) `
    -ForegroundColor $(if ($failed -eq 0) { 'Green' } else { 'Red' })

if ($failed -eq 0) {
    Write-Host '总体结论：M1 端到端验收通过（闭环八步 + 零 LLM 证据 + 子集用例全绿）。' -ForegroundColor Green
    exit 0
}
else {
    Write-Host '总体结论：存在失败项，M1 未完全达标；请按上方明细与 M1-H 报告【阻塞与未接线项】处理。' -ForegroundColor Red
    exit 1
}