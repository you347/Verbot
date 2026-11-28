<#
.SYNOPSIS
    直连 Redis 校验 P1 的四个键规范是否落地（类型 / 字段名 / TTL）。

.DESCRIPTION
    权威依据：
      - doc/架构决策记录.md v1.7  §6 数据归属与 Redis 键规范（session:global 类型已按
        v1.6 回填为 List；纠正项 C4）
      - doc/电子规划/p1/P1落地设计.md  §6.2（键类型、字段、TTL）
      - contracts/ws/events.md（事件字段名一一对应）

    校验四个键模式：
      agent:status:{user_id}:{agent_id}  → Hash，字段 status/task_id/message/agent_name/updated_at
      task:progress:{user_id}:{task_id}  → Hash，字段 progress/step_order/total_steps/step_description/tool_used
      agent:heartbeat:{agent_id}         → String，TTL <= 30 秒
      session:global:{user_id}           → List（P1 不启用）

    设计要点：
      - 【直连 Redis】，不依赖 docker，也不要求本机安装 redis-cli（内置最小 RESP 客户端）。
      - Redis 已启用 requirepass：口令只从环境变量 REDIS_PASSWORD 读取，连接后先 AUTH；
        未设置时按无密码实例校验（回退）。任何输出都不打印口令。
      - P1 阶段这些键由 Python 侧（Wave 2 的 T6/T7）写入，Wave 1 结束时本应为空；
        因此键不存在时输出「尚无数据」提示，而【不是】报错。
      - 退出码：全部通过 / 无键 时为 0；存在规范不符项时为 1；端口不可达时为 2。

.PARAMETER RedisHost
    Redis 主机，默认 127.0.0.1。

.PARAMETER RedisPort
    Redis 端口，默认 6380（Docker 映射）。

.PARAMETER RedisDb
    Redis 逻辑库，默认 0。

.EXAMPLE
    .\scripts\verify-redis.ps1

.EXAMPLE
    .\scripts\verify-redis.ps1 -RedisHost 127.0.0.1 -RedisPort 6380
#>
[CmdletBinding()]
param(
    [string]$RedisHost = '127.0.0.1',
    [int]$RedisPort = 6380,
    [int]$RedisDb = 0
)

$ErrorActionPreference = 'Stop'

# ---------------- 规范定义（ADR v1.7 §6 / P1落地设计 §6.2） ----------------
$Specs = @(
    [pscustomobject]@{ Pattern = 'agent:status:*';    Type = 'hash';   Fields = @('status','task_id','message','agent_name','updated_at');                TtlMax = $null },
    [pscustomobject]@{ Pattern = 'task:progress:*';   Type = 'hash';   Fields = @('progress','step_order','total_steps','step_description','tool_used');   TtlMax = $null },
    [pscustomobject]@{ Pattern = 'agent:heartbeat:*'; Type = 'string'; Fields = @();                                                                      TtlMax = 30 },
    [pscustomobject]@{ Pattern = 'session:global:*';  Type = 'list';   Fields = @();                                                                      TtlMax = $null }  # 纠正项 C4：List
)

function Write-Head($text) {
    Write-Host ''
    Write-Host "=== $text ===" -ForegroundColor Cyan
}

$script:Results = @()
function Add-Result {
    param([string]$Name, [string]$Status, [string]$Detail)
    $color = switch ($Status) { '通过' { 'Green' } '失败' { 'Red' } default { 'DarkGray' } }
    Write-Host ("  [{0}] {1}" -f $Status, $Name) -ForegroundColor $color
    if ($Detail) { Write-Host ("        {0}" -f $Detail) -ForegroundColor DarkGray }
    $script:Results += [pscustomobject]@{ 检查项 = $Name; 结果 = $Status; 详情 = $Detail }
}

# ---------------- 最小 RESP 客户端（直连，不装 redis-cli） ----------------
function New-RedisConnection {
    param([string]$HostName, [int]$Port, [int]$TimeoutMs = 1500)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($HostName, $Port, $null, $null)
        if (-not $iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)) {
            throw "连接 $HostName`:$Port 超时"
        }
        $client.EndConnect($iar)
    }
    catch {
        $client.Close()
        throw
    }
    $client.ReceiveTimeout = 4000
    $client.SendTimeout = 4000
    $stream = $client.GetStream()
    $reader = New-Object System.IO.StreamReader($stream, (New-Object System.Text.UTF8Encoding($false)))
    return [pscustomobject]@{ Client = $client; Stream = $stream; Reader = $reader }
}

function Read-RedisReply {
    param($Conn)
    $line = $Conn.Reader.ReadLine()
    if ($null -eq $line) { throw '连接已被 Redis 关闭' }
    $prefix = $line.Substring(0, 1)
    $rest = $line.Substring(1)
    switch ($prefix) {
        '+' { return [pscustomobject]@{ Kind = 'status'; Value = $rest } }
        '-' { return [pscustomobject]@{ Kind = 'error';  Value = $rest } }
        ':' { return [pscustomobject]@{ Kind = 'int';    Value = [int64]$rest } }
        '$' {
            $len = [int]$rest
            if ($len -lt 0) { return [pscustomobject]@{ Kind = 'bulk'; Value = $null } }
            $buf = New-Object char[] $len
            $read = 0
            while ($read -lt $len) {
                $n = $Conn.Reader.Read($buf, $read, $len - $read)
                if ($n -le 0) { break }
                $read += $n
            }
            $Conn.Reader.ReadLine() | Out-Null   # 丢弃尾部 CRLF
            return [pscustomobject]@{ Kind = 'bulk'; Value = (-join $buf) }
        }
        '*' {
            $count = [int]$rest
            if ($count -lt 0) { return [pscustomobject]@{ Kind = 'array'; Value = @() } }
            $items = New-Object System.Collections.ArrayList
            for ($i = 0; $i -lt $count; $i++) { [void]$items.Add((Read-RedisReply -Conn $Conn)) }
            return [pscustomobject]@{ Kind = 'array'; Value = $items.ToArray() }
        }
        default { throw "未知的 RESP 前缀：'$prefix'（原始行：$line）" }
    }
}

function Send-RedisCommand {
    param($Conn, [string[]]$CommandArgs)
    $sb = New-Object System.Text.StringBuilder
    [void]$sb.Append("*$($CommandArgs.Count)`r`n")
    foreach ($a in $CommandArgs) {
        $bytes = [System.Text.Encoding]::UTF8.GetBytes([string]$a)
        [void]$sb.Append("`$$($bytes.Length)`r`n$a`r`n")
    }
    $payload = [System.Text.Encoding]::UTF8.GetBytes($sb.ToString())
    $Conn.Stream.Write($payload, 0, $payload.Length)
    $Conn.Stream.Flush()
    $reply = Read-RedisReply -Conn $Conn
    if ($reply.Kind -eq 'error') { throw ("Redis 返回错误：{0}" -f $reply.Value) }
    return $reply
}

function Invoke-RedisScan {
    param($Conn, [string]$Pattern)
    $keys = New-Object System.Collections.ArrayList
    $cursor = '0'
    do {
        $reply = Send-RedisCommand -Conn $Conn -CommandArgs @('SCAN', $cursor, 'MATCH', $Pattern, 'COUNT', '1000')
        $cursor = [string]$reply.Value[0].Value
        foreach ($item in $reply.Value[1].Value) {
            if ($item.Value) { [void]$keys.Add([string]$item.Value) }
        }
    } while ($cursor -ne '0')
    return $keys.ToArray()
}

# ---------------- 第 1 步：端口可达性 ----------------
Write-Head '第 1 步 / 连通性检查'
Write-Host "目标：$RedisHost`:$RedisPort (db=$RedisDb)" -ForegroundColor DarkGray

$portOk = $false
$probe = New-Object System.Net.Sockets.TcpClient
try {
    $iar = $probe.BeginConnect($RedisHost, $RedisPort, $null, $null)
    $portOk = $iar.AsyncWaitHandle.WaitOne(1500, $false)
    if ($portOk) { $probe.EndConnect($iar) }
}
catch { $portOk = $false }
finally { $probe.Close() }

if (-not $portOk) {
    Write-Host "[失败] $RedisHost`:$RedisPort 未监听或不可达。" -ForegroundColor Red
    Write-Host '        请先启动 Redis（本机原生服务或 docker compose -f scripts/docker-compose.yml up -d）。' -ForegroundColor DarkGray
    Write-Host '        若 compose 报「set REDIS_PASSWORD」：先设置 $env:REDIS_PASSWORD 再启动。' -ForegroundColor DarkGray
    Write-Host ''
    Write-Host '总体结论：端口不可达，未执行键规范校验。' -ForegroundColor Red
    exit 2
}
Write-Host "[通过] $RedisHost`:$RedisPort 可达。" -ForegroundColor Green

$conn = New-RedisConnection -HostName $RedisHost -Port $RedisPort
try {
    # 认证：口令只从环境变量读取（不新增明文参数，避免进入命令历史/日志）；
    # 认证失败时 Send-RedisCommand 抛出的是 Redis 错误文本，不包含口令本身。
    if ($env:REDIS_PASSWORD) {
        Send-RedisCommand -Conn $conn -CommandArgs @('AUTH', $env:REDIS_PASSWORD) | Out-Null
        Write-Host '[通过] AUTH 成功（已使用 REDIS_PASSWORD，口令不显示）。' -ForegroundColor Green
    }
    else {
        Write-Host '[提示] 未设置 REDIS_PASSWORD：按无密码实例校验（服务端启用 requirepass 时会返回 NOAUTH）。' -ForegroundColor DarkGray
    }

    $pong = Send-RedisCommand -Conn $conn -CommandArgs @('PING')
    Write-Host ("[通过] PING -> {0}" -f $pong.Value) -ForegroundColor Green

    if ($RedisDb -ne 0) {
        Send-RedisCommand -Conn $conn -CommandArgs @('SELECT', [string]$RedisDb) | Out-Null
        Write-Host "[通过] 已切换到 db=$RedisDb" -ForegroundColor Green
    }

    # ---------------- 第 2 步：逐模式校验 ----------------
    Write-Head '第 2 步 / 键规范校验（类型 / 字段名 / TTL）'

    foreach ($spec in $Specs) {
        $keys = Invoke-RedisScan -Conn $conn -Pattern $spec.Pattern
        if ($keys.Count -eq 0) {
            Add-Result -Name ("{0}（期望类型 {1}）" -f $spec.Pattern, $spec.Type) -Status '提示' `
                       -Detail '（尚无数据，Wave 2 的 T6/T7 会写入）'
            continue
        }

        foreach ($key in $keys) {
            $typeReply = Send-RedisCommand -Conn $conn -CommandArgs @('TYPE', $key)
            $actualType = [string]$typeReply.Value
            if ($actualType -ne $spec.Type) {
                Add-Result -Name ("键 {0}" -f $key) -Status '失败' `
                           -Detail ("类型不符：实际={0}，期望={1}" -f $actualType, $spec.Type)
                continue
            }

            $problems = @()

            if ($spec.Fields.Count -gt 0) {
                $hkeysReply = Send-RedisCommand -Conn $conn -CommandArgs @('HKEYS', $key)
                $actualFields = @()
                foreach ($f in $hkeysReply.Value) { if ($f.Value) { $actualFields += [string]$f.Value } }
                $unexpected = @($actualFields | Where-Object { $spec.Fields -notcontains $_ })
                $missing    = @($spec.Fields | Where-Object { $actualFields -notcontains $_ })
                if ($unexpected.Count -gt 0) { $problems += ("存在规范外字段：[{0}]" -f ($unexpected -join ',')) }
                if ($missing.Count -gt 0)    { $problems += ("缺少规范字段：[{0}]" -f ($missing -join ',')) }
            }

            if ($null -ne $spec.TtlMax) {
                $ttlReply = Send-RedisCommand -Conn $conn -CommandArgs @('TTL', $key)
                $ttl = [int64]$ttlReply.Value
                if ($ttl -lt 0) { $problems += ("TTL 异常（{0}）：应为 <= {1} 秒的自动过期" -f $ttl, $spec.TtlMax) }
                elseif ($ttl -gt $spec.TtlMax) { $problems += ("TTL 过大：{0} 秒 > 上限 {1} 秒" -f $ttl, $spec.TtlMax) }
                else { $problems += ("TTL 合规：{0} 秒（<= {1} 秒）" -f $ttl, $spec.TtlMax) }
            }

            $hardProblems = @($problems | Where-Object { $_ -notmatch '^TTL 合规' })
            if ($hardProblems.Count -gt 0) {
                Add-Result -Name ("键 {0}（{1}）" -f $key, $spec.Type) -Status '失败' -Detail ($problems -join '；')
            }
            else {
                Add-Result -Name ("键 {0}（{1}）" -f $key, $spec.Type) -Status '通过' -Detail ($problems -join '；')
            }
        }
    }
}
finally {
    try { $conn.Client.Close() } catch { }
}

# ---------------- 第 3 步：汇总 ----------------
Write-Head '第 3 步 / 校验汇总'

$total   = $script:Results.Count
$passed  = @($script:Results | Where-Object { $_.结果 -eq '通过' }).Count
$failed  = @($script:Results | Where-Object { $_.结果 -eq '失败' }).Count
$skipped = @($script:Results | Where-Object { $_.结果 -eq '提示' }).Count

$script:Results | Format-Table -AutoSize | Out-String | Write-Host

Write-Host ("通过 {0} / 失败 {1} / 提示 {2}（共 {3} 项）" -f $passed, $failed, $skipped, $total) `
    -ForegroundColor $(if ($failed -eq 0) { 'Green' } else { 'Red' })

if ($failed -eq 0) {
    if ($skipped -gt 0 -and $passed -eq 0) {
        Write-Host '总体结论：规范校验通过（当前 Redis 中暂无 P1 键，Wave 2 的 T6/T7 写入后再复核）。' -ForegroundColor Green
    }
    else {
        Write-Host '总体结论：全部键符合 ADR §6 / P1落地设计 §6.2 规范。' -ForegroundColor Green
    }
    exit 0
}
else {
    Write-Host '总体结论：存在不符合规范的键，请核对上表明细。' -ForegroundColor Red
    exit 1
}