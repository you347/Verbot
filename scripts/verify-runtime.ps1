<#
.SYNOPSIS
    P5/V7 runtime fault-injection and end-to-end verification (real services only).

.DESCRIPTION
    Runs seven groups against the real MySQL/Redis containers and real Java/Python
    processes. No mock server, no fake HTTP endpoint, no fabricated PASS.

      1 idempotency : 20 concurrent callbacks with one request_id -> callback_dedup=1
      2 crash/lost  : stale task_runs(running) row -> Java TaskRunWatchdog -> restarted
      3 replay      : Java down -> Python enqueues callback effect -> Java up -> Python restart drain
      4 revoke      : task mandate service tests (HTTP revoke needs a JWT and is SKIPped)
      5 concurrency : TaskDispatchLimiterTest (10 tasks / 3 slots); HTTP e2e needs JWT
      6 notify      : test_notify_convergence.py (retry 3x -> 1 notification); real WS needs a client
      7 consistency : tasks.status / task_runs / Redis agent:status cross-check

    Requires: Docker containers verbot-mysql (:3307) and verbot-redis (:6380).
    Java/Python are started only when needed and stopped again if this script started them.
    Temporary tasks use ids 991001-991004 and are deleted in the finally block.
    Task 1 is never used as a fixture; if Java's startup mandate backfill touches it,
    the original mandate_id/updated_at are restored after the run.

.PARAMETER Token
    Optional user JWT (Sa-Token Authorization: Bearer). When absent, HTTP cases that
    need user authentication are reported as SKIP.

.PARAMETER SkipServiceStart
    Do not start Java/Python. Cases that need a service are SKIPped when it is down.

.NOTES
    Secrets: only VERBOT_INTERNAL_KEY presence is checked. Its value is used in the
    X-Internal-Key header but never printed. MySQL password is expanded inside the
    container from $MYSQL_ROOT_PASSWORD and never printed.
#>
[CmdletBinding()]
param(
    [string]$Token,
    [switch]$SkipServiceStart
)

$ErrorActionPreference = 'Stop'

$Root        = Split-Path -Parent $PSScriptRoot
$RunDir      = Join-Path $Root '.run'
$LogDir      = Join-Path $RunDir 'v7'
$JavaDir     = Join-Path $Root 'backend-java'
$PyDir       = Join-Path $Root 'ai-python'
$PythonExe   = 'E:\Anaconda\envs\verbot\python.exe'
$MvnPath     = 'D:\apache-maven-3.9.16\bin\mvn.cmd'
$MysqlCtr    = 'verbot-mysql'
$RedisCtr    = 'verbot-redis'
$EffectsDb   = Join-Path $RunDir 'v7-effects.sqlite'

$IdemTask    = 991001
$StaleTask   = 991002
$ReplayTask  = 991003
$RevokeTask  = 991004
$TempTaskIds = @($IdemTask, $StaleTask, $ReplayTask, $RevokeTask)

$script:Results = @()
$script:IdemRequestId = ''
$script:EffectKey = ''
$script:JavaStartedByUs = $false
$script:JavaProc = $null
$script:PythonProc = $null
$script:Task1Baseline = $null

New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

function Write-Head([string]$Text) {
    Write-Host ''
    Write-Host "=== $Text ===" -ForegroundColor Cyan
}

function Add-Result {
    param(
        [string]$Group,
        [string]$Case,
        [string]$Status,
        [string]$Evidence,
        [string]$LogPath
    )
    $color = switch ($Status) {
        'PASS' { 'Green' }
        'FAIL' { 'Red' }
        default { 'Yellow' }
    }
    Write-Host ("[{0}] {1} :: {2}" -f $Status, $Group, $Case) -ForegroundColor $color
    if ($Evidence) { Write-Host ("        {0}" -f $Evidence) -ForegroundColor DarkGray }
    if ($Status -eq 'FAIL' -and $LogPath -and (Test-Path -LiteralPath $LogPath)) {
        Write-Host ("        --- log tail: {0} ---" -f $LogPath) -ForegroundColor DarkYellow
        Get-Content -LiteralPath $LogPath -Tail 20 -ErrorAction SilentlyContinue |
            ForEach-Object { Write-Host ("        " + $_) -ForegroundColor DarkYellow }
    }
    $script:Results += [pscustomobject]@{
        Group = $Group
        Case = $Case
        Status = $Status
        Evidence = $Evidence
    }
}

function Test-Port {
    param([int]$Port, [int]$TimeoutMs = 600)
    foreach ($addr in @('127.0.0.1', '::1')) {
        $family = if ($addr.Contains(':')) {
            [System.Net.Sockets.AddressFamily]::InterNetworkV6
        }
        else {
            [System.Net.Sockets.AddressFamily]::InterNetwork
        }
        $client = New-Object System.Net.Sockets.TcpClient -ArgumentList $family
        try {
            $iar = $client.BeginConnect($addr, $Port, $null, $null)
            if ($iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)) {
                $client.EndConnect($iar)
                return $true
            }
        }
        catch { }
        finally { $client.Close() }
    }
    return $false
}

function Wait-Port {
    param([int]$Port, [int]$TimeoutSec = 120)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        if (Test-Port -Port $Port) { return $true }
        Start-Sleep -Milliseconds 700
    }
    return $false
}

# MySQL: password is expanded by the container shell; it never appears in this script
# or in the host process command line.
function Invoke-Mysql {
    param([string]$Sql)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = $Sql | docker exec -i $MysqlCtr sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot --default-character-set=utf8mb4 --skip-column-names --batch verbot' 2>&1
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
    }
    $lines = @($out | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { [string]$_ }
        })
    if ($code -ne 0) {
        throw ("mysql exit=" + $code + ": " + (($lines | Select-Object -Last 5) -join ' / '))
    }
    return $lines
}

function Get-Scalar {
    param([string]$Sql)
    $out = @(Invoke-Mysql -Sql $Sql | Where-Object { $_ -ne '' })
    if ($out.Count -eq 0) { return '' }
    return ([string]$out[0]).Trim()
}

function Invoke-Redis {
    param([string[]]$RedisArgs)
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & docker exec $RedisCtr redis-cli @RedisArgs 2>&1
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
    }
    $lines = @($out | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { [string]$_ }
        })
    if ($code -ne 0) {
        throw ("redis-cli exit=" + $code + ": " + ($lines -join ' / '))
    }
    return $lines
}

function Start-JavaService {
    if (Test-Port -Port 8082) { return $null }
    if (-not (Test-Path -LiteralPath $MvnPath)) { throw "maven not found: $MvnPath" }
    $outLog = Join-Path $LogDir 'java.out.log'
    $errLog = Join-Path $LogDir 'java.err.log'
    $prevInitial = $env:VERBOT_TASK_RUN_WATCHDOG_INITIAL_DELAY_MS
    $prevInterval = $env:VERBOT_TASK_RUN_WATCHDOG_SCAN_INTERVAL_MS
    $prevMysqlPwd = $env:MYSQL_PASSWORD
    $prevMysqlHost = $env:MYSQL_HOST
    $prevMysqlPort = $env:MYSQL_PORT
    $env:MYSQL_PASSWORD = if ($prevMysqlPwd) { $prevMysqlPwd } else { 'verbot123' }
    $env:MYSQL_HOST = 'localhost'
    $env:MYSQL_PORT = '3307'
    $env:VERBOT_TASK_RUN_WATCHDOG_INITIAL_DELAY_MS = '1000'
    $env:VERBOT_TASK_RUN_WATCHDOG_SCAN_INTERVAL_MS = '2000'
    try {
        $proc = Start-Process -FilePath $MvnPath `
            -ArgumentList @('spring-boot:run', '-q', '-Dspring-boot.run.arguments=--server.port=8082') `
            -WorkingDirectory $JavaDir -RedirectStandardOutput $outLog -RedirectStandardError $errLog `
            -WindowStyle Hidden -PassThru
    }
    finally {
        if ($null -eq $prevInitial) { Remove-Item Env:\VERBOT_TASK_RUN_WATCHDOG_INITIAL_DELAY_MS -ErrorAction SilentlyContinue }
        else { $env:VERBOT_TASK_RUN_WATCHDOG_INITIAL_DELAY_MS = $prevInitial }
        if ($null -eq $prevInterval) { Remove-Item Env:\VERBOT_TASK_RUN_WATCHDOG_SCAN_INTERVAL_MS -ErrorAction SilentlyContinue }
        else { $env:VERBOT_TASK_RUN_WATCHDOG_SCAN_INTERVAL_MS = $prevInterval }
        if ($null -eq $prevMysqlPwd) { Remove-Item Env:\MYSQL_PASSWORD -ErrorAction SilentlyContinue }
        else { $env:MYSQL_PASSWORD = $prevMysqlPwd }
        if ($null -eq $prevMysqlHost) { Remove-Item Env:\MYSQL_HOST -ErrorAction SilentlyContinue }
        else { $env:MYSQL_HOST = $prevMysqlHost }
        if ($null -eq $prevMysqlPort) { Remove-Item Env:\MYSQL_PORT -ErrorAction SilentlyContinue }
        else { $env:MYSQL_PORT = $prevMysqlPort }
    }
    if (-not (Wait-Port -Port 8082 -TimeoutSec 180)) {
        throw "Java did not listen on :8082 within 180s; see $errLog"
    }
    return $proc
}

function Stop-JavaService {
    param($Proc)
    if ($null -eq $Proc) { return }
    try {
        taskkill /PID $Proc.Id /T /F *> $null
    }
    catch { }
    $deadline = (Get-Date).AddSeconds(15)
    while ((Get-Date) -lt $deadline -and (Test-Port -Port 8082)) {
        Start-Sleep -Milliseconds 500
    }
}

function Start-PythonService {
    if (Test-Port -Port 8000) {
        throw 'port 8000 is already in use; refusing to reuse a pre-existing Python process'
    }
    if (-not (Test-Path -LiteralPath $PythonExe)) {
        throw "python not found: $PythonExe"
    }
    $outLog = Join-Path $LogDir 'python.out.log'
    $errLog = Join-Path $LogDir 'python.err.log'
    $prevEffects = $env:VERBOT_EFFECTS_DB
    $hadInternal = Test-Path Env:\INTERNAL_KEY
    $prevInternal = $env:INTERNAL_KEY
    $env:VERBOT_EFFECTS_DB = $EffectsDb
    # Python settings call this key INTERNAL_KEY; Java uses VERBOT_INTERNAL_KEY.
    # The value is passed through without being printed.
    if (-not $hadInternal -and $env:VERBOT_INTERNAL_KEY) {
        $env:INTERNAL_KEY = $env:VERBOT_INTERNAL_KEY
    }
    try {
        $proc = Start-Process -FilePath $PythonExe `
            -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8000') `
            -WorkingDirectory $PyDir -RedirectStandardOutput $outLog -RedirectStandardError $errLog `
            -WindowStyle Hidden -PassThru
    }
    finally {
        if ($null -eq $prevEffects) { Remove-Item Env:\VERBOT_EFFECTS_DB -ErrorAction SilentlyContinue }
        else { $env:VERBOT_EFFECTS_DB = $prevEffects }
        if ($hadInternal) { $env:INTERNAL_KEY = $prevInternal }
        else { Remove-Item Env:\INTERNAL_KEY -ErrorAction SilentlyContinue }
    }
    if (-not (Wait-Port -Port 8000 -TimeoutSec 90)) {
        throw "Python did not listen on :8000; see $errLog"
    }
    return $proc
}

function Stop-PythonService {
    param($Proc)
    if ($null -eq $Proc) { return }
    try {
        taskkill /PID $Proc.Id /T /F *> $null
    }
    catch { }
    $deadline = (Get-Date).AddSeconds(15)
    while ((Get-Date) -lt $deadline -and (Test-Port -Port 8000)) {
        Start-Sleep -Milliseconds 500
    }
}

function Invoke-MavenTests {
    param([string]$TestName, [string]$LogName)
    $log = Join-Path $LogDir "$LogName.log"
    Push-Location $JavaDir
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $MvnPath '-q' 'test' ("-Dtest=" + $TestName) 2>&1
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
        Pop-Location
    }
    $lines = @($out | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { [string]$_ }
        })
    $lines | Set-Content -LiteralPath $log -Encoding UTF8
    $summary = ($lines | Where-Object { $_ -match 'Tests run:' } | Select-Object -Last 1)
    if (-not $summary) {
        $reportDir = Join-Path $JavaDir 'target\surefire-reports'
        $parts = @()
        foreach ($name in ($TestName -split ',')) {
            $file = Get-ChildItem -Path $reportDir -Filter ("*." + $name + ".txt") -ErrorAction SilentlyContinue |
                Select-Object -First 1
            if ($file) {
                $line = Get-Content -LiteralPath $file.FullName -ErrorAction SilentlyContinue |
                    Where-Object { $_ -match '^Tests run:' } | Select-Object -Last 1
                if ($line) { $parts += $line.Trim() }
            }
        }
        if ($parts.Count -gt 0) { $summary = ($parts -join '; ') }
    }
    return [pscustomobject]@{ Exit = $code; Summary = $summary; Log = $log }
}

function Invoke-Pytest {
    param([string]$Target, [string]$LogName)
    $log = Join-Path $LogDir "$LogName.log"
    Push-Location $PyDir
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $PythonExe '-m' 'pytest' '-q' $Target 2>&1
        $code = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
        Pop-Location
    }
    $lines = @($out | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { [string]$_ }
        })
    $lines | Set-Content -LiteralPath $log -Encoding UTF8
    $summary = ($lines | Where-Object { $_ -match ' passed| failed| error' } | Select-Object -Last 1)
    return [pscustomobject]@{ Exit = $code; Summary = $summary; Log = $log }
}

function Invoke-PythonProbe {
    param([string[]]$ProbeArgs)
    $probe = Join-Path $PyDir 'tests\v7_effect_probe.py'
    $prevEffects = $env:VERBOT_EFFECTS_DB
    $hadInternal = Test-Path Env:\INTERNAL_KEY
    $prevInternal = $env:INTERNAL_KEY
    $env:VERBOT_EFFECTS_DB = $EffectsDb
    if (-not $hadInternal -and $env:VERBOT_INTERNAL_KEY) {
        $env:INTERNAL_KEY = $env:VERBOT_INTERNAL_KEY
    }
    Push-Location $PyDir
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $PythonExe $probe @ProbeArgs 2>&1
        $exit = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $prev
        Pop-Location
        if ($null -eq $prevEffects) { Remove-Item Env:\VERBOT_EFFECTS_DB -ErrorAction SilentlyContinue }
        else { $env:VERBOT_EFFECTS_DB = $prevEffects }
        if ($hadInternal) { $env:INTERNAL_KEY = $prevInternal }
        else { Remove-Item Env:\INTERNAL_KEY -ErrorAction SilentlyContinue }
    }
    $lines = @($out | ForEach-Object {
            if ($_ -is [System.Management.Automation.ErrorRecord]) { $_.Exception.Message } else { [string]$_ }
        })
    return [pscustomobject]@{ Exit = $exit; Lines = $lines }
}

function Insert-TempTask {
    param([long]$Id, [string]$Status, [string]$Tag)
    $sql = "INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text, input_type, command_mode, workspace_path, status, origin) " +
        "VALUES ($Id, 'v7-e2e-$Tag', 1, 1, 'v7 e2e $Tag', 'v7', 'text', 'goal', '/tmp', '$Status', 'user');"
    Invoke-Mysql -Sql $sql | Out-Null
}

# ---------------------------------------------------------------------------
# 0. Preflight
# ---------------------------------------------------------------------------
try {
    Write-Head 'V7 preflight'
    $task1 = Get-Scalar "SELECT CONCAT(COALESCE(mandate_id,'NULL'),'|',DATE_FORMAT(updated_at,'%Y-%m-%d %H:%i:%s')) FROM tasks WHERE id=1;"
    if ($task1) { $script:Task1Baseline = $task1 }

    if ((-not (Test-Port -Port 3307)) -or (-not (Test-Port -Port 6380))) {
        if ($SkipServiceStart) { throw 'MySQL/Redis not listening and -SkipServiceStart is set' }
        & (Join-Path $PSScriptRoot 'dev.ps1') start | Out-Host
    }
    if (-not (Test-Port -Port 3307)) { throw 'MySQL :3307 is not listening' }
    if (-not (Test-Port -Port 6380)) { throw 'Redis :6380 is not listening' }

    $dbOk = Get-Scalar "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='verbot' AND table_name IN ('task_runs','task_events','callback_dedup','task_mandates');"
    if ($dbOk -ne '4') { throw "P5 tables missing (found $dbOk/4)" }
    Add-Result 'PRE' 'DB and Redis available' 'PASS' "MySQL 3307 / Redis 6380; P5 tables=$dbOk/4"
}
catch {
    Add-Result 'PRE' 'DB and Redis available' 'FAIL' $_.Exception.Message
    $script:Results | Format-Table -AutoSize | Out-String | Write-Host
    exit 1
}

$javaWasUp = Test-Port -Port 8082
$pyWasUp = Test-Port -Port 8000
$internalKeyPresent = [bool]$env:VERBOT_INTERNAL_KEY

# ---------------------------------------------------------------------------
# 4/5/6 (+ stage helper) run before Java starts, so Maven does not race the service.
# ---------------------------------------------------------------------------
Write-Head 'Group 4: mandate revoke (service layer)'
$revoke = Invoke-MavenTests -TestName 'TaskMandateServiceTest,TaskServiceImplTest' -LogName 'group4-mandate'
if ($revoke.Exit -eq 0) {
    Add-Result '4' 'TaskMandateServiceTest + TaskServiceImplTest' 'PASS' ("exit=0; " + $revoke.Summary)
}
else {
    Add-Result '4' 'TaskMandateServiceTest + TaskServiceImplTest' 'FAIL' ("exit=" + $revoke.Exit + "; " + $revoke.Summary) $revoke.Log
}
if ($Token) {
    Add-Result '4' 'HTTP revoke e2e' 'SKIP' 'JWT provided, but this run does not create a full user/agent/API-key fixture; service-layer revoke is authoritative'
}
else {
    Add-Result '4' 'HTTP revoke e2e' 'SKIP' 'no JWT provided (未提供 JWT，未实测 HTTP revoke)'
}

Write-Head 'Group 5: dispatch slots'
$limiter = Invoke-MavenTests -TestName 'TaskDispatchLimiterTest' -LogName 'group5-limiter'
if ($limiter.Exit -eq 0) {
    Add-Result '5' 'TaskDispatchLimiterTest (10 tasks / 3 slots)' 'PASS' ("exit=0; " + $limiter.Summary)
}
else {
    Add-Result '5' 'TaskDispatchLimiterTest (10 tasks / 3 slots)' 'FAIL' ("exit=" + $limiter.Exit + "; " + $limiter.Summary) $limiter.Log
}
Add-Result '5' 'HTTP 10-task e2e' 'SKIP' 'no JWT provided; full e2e also needs a real agent API key (未提供 JWT，未实测)'

Write-Head 'Group 6: notification convergence'
$notify = Invoke-Pytest -Target 'tests/test_notify_convergence.py' -LogName 'group6-notify'
if ($notify.Exit -eq 0) {
    Add-Result '6' 'test_notify_convergence.py (retry 3x -> 1)' 'PASS' ("exit=0; " + $notify.Summary)
}
else {
    Add-Result '6' 'test_notify_convergence.py (retry 3x -> 1)' 'FAIL' ("exit=" + $notify.Exit + "; " + $notify.Summary) $notify.Log
}
Add-Result '6' 'Real WebSocket e2e' 'SKIP' 'no running WS client/token in this run (未实测真实 WS)'

Write-Head 'Group 2 helper: stage derivation'
$stage = Invoke-MavenTests -TestName 'TaskStageServiceTest' -LogName 'group2-stage'
if ($stage.Exit -eq 0) {
    Add-Result '2' 'TaskStageServiceTest (person/recovery rule)' 'PASS' ("exit=0; " + $stage.Summary)
}
else {
    Add-Result '2' 'TaskStageServiceTest (person/recovery rule)' 'FAIL' ("exit=" + $stage.Exit + "; " + $stage.Summary) $stage.Log
}

# ---------------------------------------------------------------------------
# 3. Replay: Java down -> real Python enqueues effect -> Java up -> Python drain
# ---------------------------------------------------------------------------
$replayRunId = [guid]::NewGuid().ToString()
if ($javaWasUp) {
    Add-Result '3' 'Effect replay after outage' 'SKIP' 'Java was already running; refusing to stop a pre-existing service'
}
elseif ($pyWasUp) {
    Add-Result '3' 'Effect replay after outage' 'SKIP' 'Python :8000 was already running; refusing to restart a pre-existing service'
}
elseif ($SkipServiceStart) {
    Add-Result '3' 'Effect replay after outage' 'SKIP' '-SkipServiceStart set and Java was down'
}
elseif (-not $internalKeyPresent) {
    Add-Result '3' 'Effect replay after outage' 'SKIP' 'VERBOT_INTERNAL_KEY not set; Python callback cannot authenticate'
}
else {
    try {
        Write-Head 'Group 3: build a real pending effect while Java is down'
        Remove-Item -LiteralPath $EffectsDb -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath ($EffectsDb + '-wal') -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath ($EffectsDb + '-shm') -Force -ErrorAction SilentlyContinue

        Insert-TempTask -Id $ReplayTask -Status 'executing' -Tag 'replay'
        Invoke-Mysql -Sql ("INSERT INTO task_runs (run_id, task_id, attempt_no, state, started_at, heartbeat_at, created_at, updated_at) " +
            "VALUES ('$replayRunId', $ReplayTask, 1, 'running', NOW(), NOW(), NOW(), NOW());") | Out-Null

        $oneShot = Invoke-PythonProbe -ProbeArgs @('enqueue', [string]$ReplayTask, $replayRunId)
        $oneShotText = ($oneShot.Lines -join "`n")
        $pendingMatch = [regex]::Match($oneShotText, 'EFFECT_PENDING=(\d+)')
        $keyMatch = [regex]::Match($oneShotText, 'EFFECT_KEY=([0-9a-fA-F-]{36})')
        $stateMatch = [regex]::Match($oneShotText, 'EFFECT_STATE=([a-z]+)')
        if ($keyMatch.Success) { $script:EffectKey = $keyMatch.Groups[1].Value }
        if ((-not $pendingMatch.Success) -or ([int]$pendingMatch.Groups[1].Value -lt 1) -or
            (-not $keyMatch.Success) -or ($stateMatch.Groups[1].Value -ne 'pending')) {
            throw ("effect was not pending after one-shot; output=" + $oneShotText)
        }

        $script:JavaStartedByUs = $true
        $script:JavaProc = Start-JavaService

        $script:PythonProc = Start-PythonService
        $deadline = (Get-Date).AddSeconds(60)
        $dedup = '0'
        while ((Get-Date) -lt $deadline) {
            $dedup = Get-Scalar ("SELECT COUNT(*) FROM callback_dedup WHERE op='task_status' AND request_id='" + $script:EffectKey + "';")
            if ($dedup -eq '1') { break }
            Start-Sleep -Seconds 2
        }
        $taskRow = Get-Scalar "SELECT CONCAT(status,'|',COALESCE(result_summary,'')) FROM tasks WHERE id=$ReplayTask;"
        $runRow = Get-Scalar ("SELECT CONCAT(state,'|',COALESCE(ended_reason,'')) FROM task_runs WHERE run_id='" + $replayRunId + "';")
        $eventCount = Get-Scalar "SELECT COUNT(*) FROM task_events WHERE task_id=$ReplayTask AND event_type='run_ended';"
        $effectProbe = Invoke-PythonProbe -ProbeArgs @('state', $EffectsDb)
        $pyEffect = (($effectProbe.Lines | ForEach-Object { [string]$_ }) -join "`n").Trim()

        $evidence = "effect_key=$($script:EffectKey); dedup=$dedup; tasks=$taskRow; run=$runRow; run_ended_events=$eventCount; effect_state=$pyEffect"
        if ($dedup -eq '1' -and $taskRow -eq 'done|v7 replay' -and $runRow -eq 'ended|completed' -and $pyEffect -eq 'done') {
            Add-Result '3' 'Effect replay after outage' 'PASS' $evidence
        }
        else {
            Add-Result '3' 'Effect replay after outage' 'FAIL' $evidence (Join-Path $LogDir 'python.err.log')
        }
    }
    catch {
        Add-Result '3' 'Effect replay after outage' 'FAIL' $_.Exception.Message (Join-Path $LogDir 'python.err.log')
    }
    finally {
        Stop-PythonService -Proc $script:PythonProc
        $script:PythonProc = $null
    }
}

# ---------------------------------------------------------------------------
# 1. Idempotency: 20 concurrent callbacks, one request_id
# ---------------------------------------------------------------------------
if (-not (Test-Port -Port 8082)) {
    Add-Result '1' '20 concurrent callbacks -> 1 row' 'SKIP' 'Java is not running (start was skipped or failed)'
}
elseif (-not $internalKeyPresent) {
    Add-Result '1' '20 concurrent callbacks -> 1 row' 'SKIP' 'VERBOT_INTERNAL_KEY not set'
}
else {
    try {
        Write-Head 'Group 1: 20 concurrent callbacks with one request_id'
        Insert-TempTask -Id $IdemTask -Status 'executing' -Tag 'idem'
        $script:IdemRequestId = [guid]::NewGuid().ToString()
        $json = '{"status":"done","result_summary":"v7 idempotency","request_id":"' + $script:IdemRequestId + '"}'
        $url = "http://127.0.0.1:8082/api/v1/callback/tasks/$IdemTask/status"

        Add-Type -AssemblyName System.Net.Http
        $handler = New-Object System.Net.Http.HttpClientHandler
        $client = New-Object System.Net.Http.HttpClient($handler)
        $client.Timeout = [TimeSpan]::FromSeconds(60)
        $client.DefaultRequestHeaders.Add('X-Internal-Key', $env:VERBOT_INTERNAL_KEY)
        $tasks = [System.Collections.Generic.List[System.Threading.Tasks.Task]]::new()
        try {
            for ($i = 0; $i -lt 20; $i++) {
                $content = New-Object System.Net.Http.StringContent($json, [System.Text.Encoding]::UTF8, 'application/json')
                $tasks.Add($client.PutAsync($url, $content))
            }
            [System.Threading.Tasks.Task]::WaitAll($tasks.ToArray())
            $codes = @($tasks | ForEach-Object { [int]$_.Result.StatusCode })
        }
        finally {
            $client.Dispose()
        }

        $ok200 = @($codes | Where-Object { $_ -eq 200 }).Count
        $dedup = Get-Scalar ("SELECT COUNT(*) FROM callback_dedup WHERE op='task_status' AND request_id='" + $script:IdemRequestId + "';")
        $taskRow = Get-Scalar "SELECT CONCAT(status,'|',COALESCE(result_summary,'')) FROM tasks WHERE id=$IdemTask;"
        $warn = Get-Scalar ("SELECT COUNT(*) FROM system_logs WHERE level='WARN' AND message LIKE '%" + $script:IdemRequestId + "%';")
        $evidence = "http_200=$ok200/20; dedup=$dedup; tasks=$taskRow; duplicate_warn=$warn"
        if ($ok200 -eq 20 -and $dedup -eq '1' -and $taskRow -eq 'done|v7 idempotency') {
            Add-Result '1' '20 concurrent callbacks -> 1 row' 'PASS' $evidence
        }
        else {
            Add-Result '1' '20 concurrent callbacks -> 1 row' 'FAIL' $evidence (Join-Path $LogDir 'java.err.log')
        }
    }
    catch {
        Add-Result '1' '20 concurrent callbacks -> 1 row' 'FAIL' $_.Exception.Message (Join-Path $LogDir 'java.err.log')
    }
}

# ---------------------------------------------------------------------------
# 2. Crash/loss: stale running run -> TaskRunWatchdog -> ended/restarted
# ---------------------------------------------------------------------------
if (-not (Test-Port -Port 8082)) {
    Add-Result '2' 'Stale run swept to restarted' 'SKIP' 'Java is not running (start was skipped or failed)'
}
else {
    try {
        Write-Head 'Group 2: stale run simulation (not a real kill -9)'
        $staleRunId = [guid]::NewGuid().ToString()
        Insert-TempTask -Id $StaleTask -Status 'executing' -Tag 'stale'
        Invoke-Mysql -Sql ("INSERT INTO task_runs (run_id, task_id, attempt_no, state, started_at, heartbeat_at, created_at, updated_at) " +
            "VALUES ('$staleRunId', $StaleTask, 1, 'running', DATE_SUB(NOW(), INTERVAL 5 MINUTE), " +
            "DATE_SUB(NOW(), INTERVAL 2 MINUTE), DATE_SUB(NOW(), INTERVAL 5 MINUTE), DATE_SUB(NOW(), INTERVAL 2 MINUTE));") | Out-Null

        $deadline = (Get-Date).AddSeconds(120)
        $runRow = ''
        while ((Get-Date) -lt $deadline) {
            $runRow = Get-Scalar ("SELECT CONCAT(state,'|',COALESCE(ended_reason,'')) FROM task_runs WHERE run_id='" + $staleRunId + "';")
            if ($runRow -eq 'ended|restarted') { break }
            Start-Sleep -Seconds 2
        }
        $eventCount = Get-Scalar "SELECT COUNT(*) FROM task_events WHERE task_id=$StaleTask AND event_type='run_ended' AND CAST(payload AS CHAR) LIKE '%restarted%';"
        $taskStatus = Get-Scalar "SELECT status FROM tasks WHERE id=$StaleTask;"
        $active = Get-Scalar "SELECT COUNT(*) FROM task_runs WHERE task_id=$StaleTask AND state IN ('pending','running');"
        $logHit = ''
        $javaOut = Join-Path $LogDir 'java.out.log'
        if (Test-Path -LiteralPath $javaOut) {
            $hit = Select-String -LiteralPath $javaOut -Pattern ([string]$StaleTask) -ErrorAction SilentlyContinue | Select-Object -Last 1
            if ($hit) { $logHit = '; java_log_hit=yes' }
        }
        $evidence = "run=$runRow; run_ended_events=$eventCount; tasks.status=$taskStatus; active_runs=$active; stage_rule=person/recovery (executing + no running run); stale run simulated, not a real kill -9$logHit"
        if ($runRow -eq 'ended|restarted' -and [int]$eventCount -ge 1 -and $taskStatus -eq 'executing' -and $active -eq '0') {
            Add-Result '2' 'Stale run swept to restarted' 'PASS' $evidence
        }
        else {
            Add-Result '2' 'Stale run swept to restarted' 'FAIL' $evidence (Join-Path $LogDir 'java.out.log')
        }
    }
    catch {
        Add-Result '2' 'Stale run swept to restarted' 'FAIL' $_.Exception.Message (Join-Path $LogDir 'java.out.log')
    }
}

# ---------------------------------------------------------------------------
# 7. Consistency: tasks.status / task_runs / Redis agent:status
# ---------------------------------------------------------------------------
$dataCasePass = @($script:Results | Where-Object {
        $_.Status -eq 'PASS' -and (
            ($_.Group -eq '1' -and $_.Case -like '20 concurrent*') -or
            ($_.Group -eq '2' -and $_.Case -like 'Stale run*') -or
            ($_.Group -eq '3' -and $_.Case -like 'Effect replay*')
        )
    }).Count -gt 0
if (-not $dataCasePass) {
    Add-Result '7' 'tasks.status / task_runs / Redis consistent' 'SKIP' 'no service-backed case produced temp task data in this run'
}
else {
try {
    Write-Head 'Group 7: state consistency'
    $idList = ($TempTaskIds -join ',')
    $terminalWithActive = Get-Scalar ("SELECT COUNT(*) FROM tasks t JOIN task_runs r ON r.task_id=t.id " +
        "WHERE t.id IN ($idList) AND t.status IN ('done','cancelled','error') AND r.state IN ('pending','running');")
    $rowState = @(Invoke-Mysql -Sql ("SELECT CONCAT(id,'|',status,'|'," +
        "(SELECT COUNT(*) FROM task_runs r WHERE r.task_id=t.id AND r.state IN ('pending','running'))) FROM tasks t WHERE id IN ($idList) ORDER BY id;"))
    $redisKeys = @(Invoke-Redis -RedisArgs @('--scan', '--pattern', 'agent:status:*'))
    $redisBad = 0
    $redisEvidence = @()
    foreach ($key in $redisKeys) {
        if (-not $key) { continue }
        $vals = @(Invoke-Redis -RedisArgs @('HGETALL', $key))
        $map = @{}
        for ($i = 0; $i + 1 -lt $vals.Count; $i += 2) { $map[$vals[$i]] = $vals[$i + 1] }
        $status = [string]$map['status']
        $tid = [string]$map['task_id']
        $isTemp = $false
        if ($tid -match '^\d+$') { $isTemp = ($TempTaskIds -contains [long]$tid) }
        if ($isTemp -and ($status -eq 'running' -or $status -eq 'waiting_input')) {
            $active = Get-Scalar ("SELECT COUNT(*) FROM task_runs WHERE task_id=" + [long]$tid + " AND state IN ('pending','running');")
            if ($active -eq '0') { $redisBad++ }
        }
        $redisEvidence += ("$key=" + $status + "/" + $tid)
    }
    if ($redisEvidence.Count -eq 0) { $redisEvidence += 'no agent:status:* key (idle)' }
    $evidence = "terminal_with_active_run=$terminalWithActive; task_rows=" + ($rowState -join ';') + "; redis=" + ($redisEvidence -join ',')
    if ($terminalWithActive -eq '0' -and $redisBad -eq 0) {
        Add-Result '7' 'tasks.status / task_runs / Redis consistent' 'PASS' $evidence
    }
    else {
        Add-Result '7' 'tasks.status / task_runs / Redis consistent' 'FAIL' $evidence
    }
}
catch {
    Add-Result '7' 'tasks.status / task_runs / Redis consistent' 'FAIL' $_.Exception.Message
}
}

# ---------------------------------------------------------------------------
# Cleanup and summary
# ---------------------------------------------------------------------------
Write-Head 'Cleanup'
try {
    if ($script:PythonProc) { Stop-PythonService -Proc $script:PythonProc }
    if ($script:JavaStartedByUs) { Stop-JavaService -Proc $script:JavaProc }

    $cleanupIds = ($TempTaskIds -join ',')
    Invoke-Mysql -Sql "DELETE FROM notifications WHERE task_id IN ($cleanupIds);" | Out-Null
    Invoke-Mysql -Sql "DELETE FROM task_steps WHERE task_id IN ($cleanupIds);" | Out-Null
    Invoke-Mysql -Sql "DELETE FROM task_events WHERE task_id IN ($cleanupIds);" | Out-Null
    Invoke-Mysql -Sql "DELETE FROM task_runs WHERE task_id IN ($cleanupIds);" | Out-Null
    Invoke-Mysql -Sql "DELETE FROM task_mandates WHERE task_id IN ($cleanupIds);" | Out-Null
    Invoke-Mysql -Sql "DELETE FROM tasks WHERE id IN ($cleanupIds);" | Out-Null
    if ($script:IdemRequestId) {
        Invoke-Mysql -Sql ("DELETE FROM callback_dedup WHERE request_id='" + $script:IdemRequestId + "';") | Out-Null
        Invoke-Mysql -Sql ("DELETE FROM system_logs WHERE message LIKE '%" + $script:IdemRequestId + "%';") | Out-Null
    }
    if ($script:EffectKey) {
        Invoke-Mysql -Sql ("DELETE FROM callback_dedup WHERE request_id='" + $script:EffectKey + "';") | Out-Null
        Invoke-Mysql -Sql ("DELETE FROM system_logs WHERE message LIKE '%" + $script:EffectKey + "%';") | Out-Null
    }

    if ($script:JavaStartedByUs -and $script:Task1Baseline) {
        $parts = $script:Task1Baseline -split '\|', 2
        $mandate = $parts[0]
        $updatedAt = if ($parts.Count -gt 1) { $parts[1] } else { '' }
        if ($mandate -eq 'NULL') {
            Invoke-Mysql -Sql "DELETE FROM task_mandates WHERE task_id=1;" | Out-Null
            if ($updatedAt) {
                Invoke-Mysql -Sql ("UPDATE tasks SET mandate_id=NULL, updated_at='" + $updatedAt + "' WHERE id=1;") | Out-Null
            }
            else {
                Invoke-Mysql -Sql "UPDATE tasks SET mandate_id=NULL WHERE id=1;" | Out-Null
            }
        }
    }

    Remove-Item -LiteralPath $EffectsDb -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath ($EffectsDb + '-wal') -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath ($EffectsDb + '-shm') -Force -ErrorAction SilentlyContinue

    $left = Get-Scalar "SELECT COUNT(*) FROM tasks WHERE id IN ($cleanupIds);"
    $leftRuns = Get-Scalar "SELECT COUNT(*) FROM task_runs WHERE task_id IN ($cleanupIds);"
    Add-Result 'CLEANUP' 'Temporary rows removed' ($(if ($left -eq '0' -and $leftRuns -eq '0') { 'PASS' } else { 'FAIL' })) "tasks=$left; task_runs=$leftRuns"
}
catch {
    Add-Result 'CLEANUP' 'Temporary rows removed' 'FAIL' $_.Exception.Message
}

Write-Head 'V7 summary'
$script:Results | Format-Table -AutoSize -Wrap | Out-String | Write-Host

$pass = @($script:Results | Where-Object { $_.Status -eq 'PASS' }).Count
$fail = @($script:Results | Where-Object { $_.Status -eq 'FAIL' }).Count
$skip = @($script:Results | Where-Object { $_.Status -eq 'SKIP' }).Count
Write-Host ("PASS={0} FAIL={1} SKIP={2} TOTAL={3}" -f $pass, $fail, $skip, $script:Results.Count) -ForegroundColor $(if ($fail -eq 0) { 'Green' } else { 'Red' })

if ($fail -gt 0) { exit 1 }
exit 0
