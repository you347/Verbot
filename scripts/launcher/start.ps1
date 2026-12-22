# Verbot 便携全栈启动器（安装包内使用）
# 责任：首次初始化数据目录，随后启动 MySQL / Redis / Java / Python / 桌面壳。
# 退出：桌面壳进程结束时，按 Python -> Java -> Redis -> MySQL 顺序停止。
$ErrorActionPreference = 'Stop'

$Root = Split-Path -Parent $PSScriptRoot
$AppDataRoot = Join-Path $env:LOCALAPPDATA 'Verbot'
$Data = Join-Path $AppDataRoot 'data'
$Logs = Join-Path $Data 'logs'
$MysqlData = Join-Path $Data 'mysql'
$RedisData = Join-Path $Data 'redis'
$ConfigFile = Join-Path $Data 'config.env'
$DbMarker = Join-Path $Data 'db.ready'

$MysqlHome = Join-Path $Root 'runtime\mysql'
$RedisHome = Join-Path $Root 'runtime\redis'
$PythonExe = Join-Path $Root 'runtime\python\python.exe'
$JavaExe = Join-Path $Root 'runtime\jre\bin\java.exe'
$BackendJar = Join-Path $Root 'backend\verbot-backend.jar'
$DesktopExe = Join-Path $Root 'app\verbot-desktop.exe'
$AiHome = Join-Path $Root 'ai-python'
$DbMigrate = Join-Path $Root 'database\db_migrate.py'

function Show-Fatal([string]$Message) {
    Write-Host "[FATAL] $Message" -ForegroundColor Red
    try {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show($Message, 'Verbot 启动失败', 'OK', 'Error') | Out-Null
    } catch { }
    exit 1
}

function New-HexSecret([int]$Bytes = 32) {
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $buf = New-Object 'byte[]' $Bytes
    try { $rng.GetBytes($buf) } finally { $rng.Dispose() }
    return ($buf | ForEach-Object { $_.ToString('x2') }) -join ''
}

function Read-EnvFile([string]$Path) {
    $map = @{}
    foreach ($line in Get-Content -Path $Path -ErrorAction Stop) {
        $trim = $line.Trim()
        if (-not $trim -or $trim.StartsWith('#')) { continue }
        $idx = $trim.IndexOf('=')
        if ($idx -lt 1) { continue }
        $map[$trim.Substring(0, $idx).Trim()] = $trim.Substring($idx + 1).Trim()
    }
    return $map
}

function Test-Port([int]$Port) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        if ($iar.AsyncWaitHandle.WaitOne(500, $false)) {
            $client.EndConnect($iar)
            return $true
        }
        return $false
    } catch { return $false } finally { $client.Dispose() }
}

# 端口是否已被“绑定”（只看 LISTEN，不做连接）。
# 用于端口规划：某些程序只 bind/listen 不 accept，TCP 连接会一直挂起，
# 用连接探测会误判为空闲，随后启动服务时才在 bind 处失败。
function Test-PortBound([int]$Port) {
    return [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object -First 1)
}

function Wait-Port([int]$Port, [int]$TimeoutSec, [string]$Name) {
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        if (Test-Port $Port) { return }
        Start-Sleep -Milliseconds 400
    }
    throw "$Name 未在 $TimeoutSec 秒内启动（端口 $Port）"
}

function Get-PortOwner([int]$Port) {
    $conn = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $conn) { return $null }
    $proc = Get-Process -Id $conn.OwningProcess -ErrorAction SilentlyContinue
    $procPath = ''
    $procName = '?'
    if ($proc) {
        $procName = $proc.ProcessName
        try { $procPath = $proc.Path } catch { $procPath = '' }
    }
    return [pscustomobject]@{ Port = $Port; Id = $conn.OwningProcess; Name = $procName; Path = $procPath }
}

# 冲突时自动换端口：从「默认端口 + 10000」开始找空闲端口，跳过实例端口与已占用端口。
function Find-FreePort([int]$Start, [hashtable]$Taken) {
    foreach ($candidate in (($Start + 10000)..($Start + 10100))) {
        if ($candidate -eq 47831) { continue }
        if ($Taken.Values -contains $candidate) { continue }
        if (-not (Test-PortBound $candidate)) { return $candidate }
    }
    return 0
}

# 把实际使用的端口写回 config.env（仅内容变化时重写，保持文件结构稳定）。
function Set-ConfigValue([string]$Path, [hashtable]$Map, [string]$Key, [string]$Value) {
    if ($Map.ContainsKey($Key) -and [string]$Map[$Key] -eq $Value) { return }
    $lines = @(Get-Content -Path $Path)
    $found = $false
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i].Trim().StartsWith("$Key=")) {
            $lines[$i] = "$Key=$Value"
            $found = $true
        }
    }
    if (-not $found) { $lines += "$Key=$Value" }
    Set-Content -Path $Path -Value $lines -Encoding ascii
    $Map[$Key] = $Value
}

function Wait-Health([string]$Url, [int]$TimeoutSec, [string]$Name) {
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
            if ($r.StatusCode -eq 200) { return }
        } catch { }
        Start-Sleep -Milliseconds 800
    }
    throw "$Name 健康检查未通过（$Url）"
}

function Focus-RunningApp {
    # 47831 可能被任意本机程序占用：只有对端先发 verbot-instance 才认定是 Verbot 实例，
    # 否则会让「双击图标没反应」（启动器误以为已有实例并直接退出）。
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $client.Connect('127.0.0.1', 47831)
        $stream = $client.GetStream()
        $stream.ReadTimeout = 500
        $reader = New-Object System.IO.StreamReader($stream, [System.Text.Encoding]::UTF8)
        $greeting = $reader.ReadLine()
        if ($greeting -ne 'verbot-instance') { $client.Dispose(); return $false }
        $bytes = [System.Text.Encoding]::UTF8.GetBytes("show_main`n")
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush()
        $client.Dispose()
        return $true
    } catch { return $false }
}

function Invoke-Mysql([string]$Sql) {
    $mysql = Join-Path $MysqlHome 'bin\mysql.exe'
    $mysqlPort = if ($script:Ports) { $script:Ports.Mysql } else { 3307 }
    $args = @(
        '--host=127.0.0.1', "--port=$mysqlPort",
        '--default-character-set=utf8mb4', '--batch', '--skip-column-names',
        '--user=verbot', "--password=$($script:DbPassword)",
        "--execute=$Sql"
    )
    & $mysql @args
}

function Quote([string]$Value) {
    return '"' + $Value + '"'
}

function Test-OwnProcess($Proc) {
    # 判断进程是否属于本安装目录（用于区分“本程序残留”与“外部程序占用端口”）。
    if (-not $Proc) { return $false }
    try { return ($Proc.Path -and $Proc.Path.StartsWith($Root, [System.StringComparison]::OrdinalIgnoreCase)) } catch { return $false }
}

try {
    New-Item -ItemType Directory -Force -Path $Data, $Logs, $MysqlData, $RedisData | Out-Null

    # 已有一个实例在跑：只唤起主窗口，不重复起服务。
    if (Test-Port 47831) {
        if (Focus-RunningApp) { exit 0 }
    }

    # 连点两次图标时，第二个进程会等第一个起完（起完后再走上面的唤起分支），
    # 避免第二个进程撞到“端口刚被第一个占用”而弹出误导性的失败框。
    $startupMutex = New-Object System.Threading.Mutex($false, 'Local\VerbotLauncherStartup')
    $mutexTaken = $false
    try { $mutexTaken = $startupMutex.WaitOne([TimeSpan]::FromSeconds(180)) }
    catch [System.Threading.AbandonedMutexException] { $mutexTaken = $true }
    if (-not $mutexTaken) {
        # 启动锁超时：可能第一个实例刚好起来，再试一次唤起，避免误报"另一个正在启动"。
        if (Test-Port 47831) {
            if (Focus-RunningApp) { exit 0 }
        }
        throw '另一个 Verbot 正在启动，请稍候再试。'
    }
    $script:MutexHeld = $true

    if (Test-Port 47831) {
        if (Focus-RunningApp) { exit 0 }
    }

    if (-not (Test-Path $ConfigFile)) {
        @"
MYSQL_PASSWORD=$(New-HexSecret 24)
REDIS_PASSWORD=$(New-HexSecret 24)
VERBOT_INTERNAL_KEY=$(New-HexSecret 32)
VERBOT_INTERNAL_KEY_TASK=$(New-HexSecret 32)
VERBOT_INTERNAL_KEY_CALLBACK=$(New-HexSecret 32)
JWT_SECRET=$(New-HexSecret 32)
API_KEY_SECRET=$(New-HexSecret 32)
"@ | Set-Content -Path $ConfigFile -Encoding ascii
    }
    $cfg = Read-EnvFile $ConfigFile
    # M-04 密钥分域：旧安装的配置文件没有这两项，就地补齐并持久化。
    # 不能在每次启动时重新生成，否则 Java/Python 一边先起、一边后起会互不匹配（全 403）。
    foreach ($keyName in @('VERBOT_INTERNAL_KEY_TASK', 'VERBOT_INTERNAL_KEY_CALLBACK')) {
        if (-not $cfg.ContainsKey($keyName) -or [string]::IsNullOrWhiteSpace($cfg[$keyName])) {
            $cfg[$keyName] = New-HexSecret 32
            Add-Content -Path $ConfigFile -Value "$keyName=$($cfg[$keyName])" -Encoding ascii
        }
    }
    # API Key 加解密主密钥（旧安装/首装补齐）：已有用户环境变量时沿用，避免历史密钥解不开。
    if (-not $cfg.ContainsKey('API_KEY_SECRET') -or [string]::IsNullOrWhiteSpace($cfg['API_KEY_SECRET'])) {
        $apiKeySecret = [string]$env:API_KEY_SECRET
        if ([string]::IsNullOrWhiteSpace($apiKeySecret)) { $apiKeySecret = New-HexSecret 32 }
        $cfg['API_KEY_SECRET'] = $apiKeySecret
        Add-Content -Path $ConfigFile -Value "API_KEY_SECRET=$apiKeySecret" -Encoding ascii
    }
    $script:DbPassword = $cfg['MYSQL_PASSWORD']

    # ---------- 端口规划（默认端口被占用时自动换端口） ----------
    # PORT_* 持久化上次实际使用的端口：既用于识别“本程序整套服务已在运行”，
    # 也避免每次启动都换一批端口导致前端/回调地址漂移。
    $defaultPorts = [ordered]@{ Mysql = 3307; Redis = 6380; Java = 8082; Python = 8000; Web = 5175 }
    $ports = @{}
    foreach ($name in $defaultPorts.Keys) {
        $key = "PORT_" + $name.ToUpperInvariant()
        $saved = 0
        if ($cfg.ContainsKey($key) -and [int]::TryParse([string]$cfg[$key], [ref]$saved) -and $saved -gt 0) {
            $ports[$name] = $saved
        } else {
            $ports[$name] = $defaultPorts[$name]
        }
    }

    # 先勘察端口归属：本安装目录下的进程记为候选（可能是残留，也可能是已在运行的本程序）。
    # 发布版桌面壳固定使用 5175（capabilities 只信任该端口，见 desktop/src-tauri/src/lib.rs），
    # 因此 Web 端口不参与「被占用改 10000 段」的重规划；历史 config.env 里遗留的 PORT_WEB 也强制纠正。
    $ports['Web'] = $defaultPorts['Web']
    $script:OursOnPort = @()
    foreach ($p in $ports.Values) {
        $conn = Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $conn) { continue }
        $owner = Get-Process -Id $conn.OwningProcess -ErrorAction SilentlyContinue
        if (Test-OwnProcess $owner) { $script:OursOnPort += $p }
    }

    # 本程序的整套服务已在运行（此时 47831 多半被别的程序占着，才没能唤起窗口）：
    # 直接尝试激活已有窗口并退出，绝不再起第二套、更不能把它的进程当成“残留”杀掉。
    if ($script:OursOnPort.Count -ge 3) {
        $desk = Get-Process -Name 'verbot-desktop' -ErrorAction SilentlyContinue |
            Where-Object { Test-OwnProcess $_ } | Select-Object -First 1
        if ($desk) {
            try { (New-Object -ComObject WScript.Shell).AppActivate($desk.Id) | Out-Null } catch { }
        }
        exit 0
    }

    # 上次异常退出（例如直接结束桌面进程）留下的单个运行时进程：停掉后继续。
    foreach ($p in $script:OursOnPort) {
        $conn = Get-NetTCPConnection -State Listen -LocalPort $p -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $conn) { continue }
        $owner = Get-Process -Id $conn.OwningProcess -ErrorAction SilentlyContinue
        if (Test-OwnProcess $owner) {
            Write-Host "[WARN] 端口 $p 被上次未退出的 $($owner.ProcessName)（PID $($owner.Id)）占用，自动结束后继续。"
            Stop-Process -Id $owner.Id -Force -ErrorAction SilentlyContinue
        }
    }
    $deadline = (Get-Date).AddSeconds(15)
    while ((Get-Date) -lt $deadline -and (@($ports.Values | Where-Object { Test-PortBound $_ })).Count -gt 0) {
        Start-Sleep -Milliseconds 300
    }

    # 仍被外部程序占用：自动改用「默认端口 + 10000」段的空闲端口，并把结果落盘。
    foreach ($name in $defaultPorts.Keys) {
        if (-not (Test-PortBound $ports[$name])) { continue }
        if ($name -eq 'Web') {
            $owner = Get-PortOwner $ports['Web']
            $detail = if ($owner) { "$($owner.Name)(pid=$($owner.Id)) $($owner.Path)" } else { '未知进程' }
            throw "前端端口 5175 被 $detail 占用。安装版桌面壳固定使用该端口，请先关闭占用程序（如开发模式 Vite 5175）后再启动 Verbot。"
        }
        $alt = Find-FreePort $defaultPorts[$name] $ports
        if (-not $alt) {
            $owner = Get-PortOwner $ports[$name]
            $detail = if ($owner) { "$($owner.Name)(pid=$($owner.Id)) $($owner.Path)" } else { '未知进程' }
            throw "端口 $($ports[$name]) 已被 $detail 占用，且备用端口段也不可用。请关闭该程序后重试。"
        }
        Write-Host ("[端口] {0} 端口 {1} 被占用，自动改用 {2}" -f $name, $ports[$name], $alt)
        $ports[$name] = $alt
    }
    $script:Ports = $ports
    foreach ($name in $defaultPorts.Keys) {
        Set-ConfigValue $ConfigFile $cfg ("PORT_" + $name.ToUpperInvariant()) ([string]$ports[$name])
    }

    $env:MYSQL_HOST = '127.0.0.1'
    $env:MYSQL_PORT = [string]$ports.Mysql
    $env:MYSQL_USER = 'verbot'
    $env:MYSQL_USERNAME = 'verbot'
    $env:MYSQL_PASSWORD = $cfg['MYSQL_PASSWORD']
    $env:MYSQL_DATABASE = 'verbot'
    $env:REDIS_HOST = '127.0.0.1'
    $env:REDIS_PORT = [string]$ports.Redis
    $env:REDIS_PASSWORD = $cfg['REDIS_PASSWORD']
    $env:VERBOT_INTERNAL_KEY = $cfg['VERBOT_INTERNAL_KEY']
    # 密钥分域（M-04）：Java 出站按通道选钥，Python 入站按域校验，两边同名注入。
    $env:VERBOT_INTERNAL_KEY_TASK = $cfg['VERBOT_INTERNAL_KEY_TASK']
    $env:VERBOT_INTERNAL_KEY_CALLBACK = $cfg['VERBOT_INTERNAL_KEY_CALLBACK']
    # 默认登录账号（便携包内置）：凭据文件与用户名注入 Java；
    # 首次成功登录（或修改密码）后由 Java 自动删除该文件，避免明文口令长期留在安装目录。
    $defaultAccountFile = Join-Path $PSScriptRoot 'default-account.txt'
    if (Test-Path $defaultAccountFile) {
        $env:VERBOT_DEFAULT_ACCOUNT_FILE = $defaultAccountFile
        try {
            foreach ($line in (Get-Content -Path $defaultAccountFile -Encoding UTF8 -ErrorAction Stop)) {
                if ($line -match '^用户名:\s*(.+)$') {
                    $env:VERBOT_DEFAULT_ACCOUNT_USER = $Matches[1].Trim()
                    break
                }
            }
        } catch { }
    }
    $env:JWT_SECRET = $cfg['JWT_SECRET']
    # API Key 加解密主密钥：首次安装由本脚本生成并持久化；缺失时用户无法保存模型密钥。
    $env:API_KEY_SECRET = $cfg['API_KEY_SECRET']
    $env:JAVA_API_BASE_URL = "http://127.0.0.1:$($ports.Java)"
    $env:PYTHON_BASE_URL = "http://127.0.0.1:$($ports.Python)"
    $env:SERVER_PORT = [string]$ports.Java
    # 发布环境只监听本机：与 application-prod.yml 的默认值一致，显式设置防止被系统环境变量覆盖。
    $env:SERVER_ADDRESS = '127.0.0.1'
    # 单机部署没有短信网关/SMTP：开启本机验证码回显，用户首次启动可直接注册。
    # 安全前提：SERVER_ADDRESS=127.0.0.1，只有本机回环请求能拿到回显码。
    $env:VERBOT_AUTH_LOCAL_CODE_ENABLED = 'true'
    $env:CHROMA_PERSIST_DIR = (Join-Path $Data 'chroma')
    $env:VERBOT_EFFECTS_DB = (Join-Path $Data 'effects.sqlite')
    $env:VERBOT_CHECKPOINT_DB = (Join-Path $Data 'checkpoints.sqlite')
    # 桌面壳页面来源跟随实际 Web 端口；同时放行 127.0.0.1，避免手开时被跨域拦截。
    $webOrigin1 = "http://localhost:$($ports.Web)"
    $webOrigin2 = "http://127.0.0.1:$($ports.Web)"
    $env:CORS_ALLOW_ORIGINS = "$webOrigin1,$webOrigin2,tauri://localhost,http://tauri.localhost"
    # Python WS 的 Origin 白名单（防 CSWSH）必须与桌面壳页面来源一致。
    $env:WS_ALLOWED_ORIGINS = "$webOrigin1,$webOrigin2"
    # 桌面壳读取：Web 静态端口 + Java/Python 端口（供 /runtime-config.js 注入前端）。
    $env:VERBOT_WEB_PORT = [string]$ports.Web
    $env:VERBOT_API_PORT = [string]$ports.Java
    $env:VERBOT_PY_PORT = [string]$ports.Python
    $env:PYTHONUTF8 = '1'

    $mysqlProc = $null
    $redisProc = $null
    $javaProc = $null
    $pythonProc = $null

    # ---------- MySQL ----------
    $mysqlIni = Join-Path $Data 'my.ini'
    @"
[mysqld]
port=$($ports.Mysql)
bind-address=127.0.0.1
basedir=$($MysqlHome.Replace('\','/'))
datadir=$($MysqlData.Replace('\','/'))
character-set-server=utf8mb4
collation-server=utf8mb4_general_ci
skip-name-resolve
log-error=$((Join-Path $Logs 'mysql.err.log').Replace('\','/'))
"@ | Set-Content -Path $mysqlIni -Encoding ascii

    $mysqld = Join-Path $MysqlHome 'bin\mysqld.exe'
    if (-not (Test-Path (Join-Path $MysqlData 'mysql'))) {
        & $mysqld --initialize-insecure "--basedir=$MysqlHome" "--datadir=$MysqlData" | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "MySQL 数据目录初始化失败（退出码 $LASTEXITCODE）" }
    }

    # root@localhost 不能走 TCP（skip-name-resolve 下 127.0.0.1 不匹配 localhost），
    # 因此用 --init-file 让 mysqld 以 root 身份在启动阶段建应用账号；语句幂等，每次启动都执行。
    $bootstrapSql = Join-Path $Data 'bootstrap.sql'
    $dbPwd = $cfg['MYSQL_PASSWORD']
    @"
CREATE DATABASE IF NOT EXISTS verbot CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci;
CREATE USER IF NOT EXISTS 'verbot'@'127.0.0.1' IDENTIFIED BY '$dbPwd';
ALTER USER 'verbot'@'127.0.0.1' IDENTIFIED BY '$dbPwd';
GRANT ALL PRIVILEGES ON *.* TO 'verbot'@'127.0.0.1' WITH GRANT OPTION;
FLUSH PRIVILEGES;
"@ | Set-Content -Path $bootstrapSql -Encoding ascii

    $mysqlArgs = @("--defaults-file=$(Quote $mysqlIni)", "--init-file=$(Quote $bootstrapSql)")
    $mysqlProc = Start-Process -FilePath $mysqld -ArgumentList $mysqlArgs -PassThru -WindowStyle Hidden
    Wait-Port $ports.Mysql 90 'MySQL'
    Start-Sleep -Seconds 2

    $mysqlClient = Join-Path $MysqlHome 'bin\mysql.exe'

    # 首次安装：schema + seed；之后每次启动都跑增量迁移（幂等，保证升级的建表/种子能落库）。
    if (-not (Test-Path $DbMarker)) {
        $hasUsers = Invoke-Mysql "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='verbot' AND table_name='users';"
        if ($hasUsers -notmatch '1') {
            $schema = Join-Path $Root 'database\schema.sql'
            $seed = Join-Path $Root 'database\seed.sql'
            $seed2 = Join-Path $Root 'database\seed-daymind-skills.sql'
            foreach ($sqlFile in @($schema, $seed, $seed2)) {
                $path = $sqlFile.Replace('\', '/')
                & $mysqlClient '--user=verbot' "--password=$($cfg['MYSQL_PASSWORD'])" '--host=127.0.0.1' "--port=$($ports.Mysql)" '--default-character-set=utf8mb4' '--database=verbot' "--execute=source $(Quote $path)" | Out-Null
                if ($LASTEXITCODE -ne 0) { throw "数据库初始化失败：$sqlFile" }
            }
        }
    }
    Push-Location $Root
    try {
        & $PythonExe $DbMigrate up | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "数据库迁移失败（退出码 $LASTEXITCODE）" }
    } finally { Pop-Location }
    New-Item -ItemType File -Path $DbMarker -Force | Out-Null

    # ---------- Redis ----------
    # MSYS2 构建会把绝对 Windows 路径拼成 /cwd/C:\... 导致读不到配置：
    # 因此在数据目录内用相对文件名启动（工作目录即数据目录）。
    $redisConf = Join-Path $RedisData 'redis.conf'
    @"
port $($ports.Redis)
bind 127.0.0.1
requirepass $($cfg['REDIS_PASSWORD'])
dir ./
appendonly yes
save ""
"@ | Set-Content -Path $redisConf -Encoding ascii
    $redisProc = Start-Process -FilePath (Join-Path $RedisHome 'redis-server.exe') -ArgumentList 'redis.conf' -WorkingDirectory $RedisData -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $Logs 'redis.out.log') -RedirectStandardError (Join-Path $Logs 'redis.err.log')
    Wait-Port $ports.Redis 30 'Redis'

    # ---------- Java ----------
    # 发布包使用 prod profile：关闭 SQL 参数日志与接口文档，server.address 默认 127.0.0.1。
    $javaProc = Start-Process -FilePath $JavaExe -ArgumentList @('-jar', $BackendJar, '--spring.profiles.active=prod', "--server.port=$($ports.Java)", "--verbot.cors.allowed-origins=$($env:CORS_ALLOW_ORIGINS)") -WorkingDirectory (Join-Path $Root 'backend') -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $Logs 'java.out.log') -RedirectStandardError (Join-Path $Logs 'java.err.log')
    Wait-Health "http://127.0.0.1:$($ports.Java)/actuator/health" 120 'Java 后端'

    # ---------- Python ----------
    $pythonProc = Start-Process -FilePath $PythonExe -ArgumentList @('-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', "$($ports.Python)") -WorkingDirectory $AiHome -PassThru -WindowStyle Hidden -RedirectStandardOutput (Join-Path $Logs 'python.out.log') -RedirectStandardError (Join-Path $Logs 'python.err.log')
    Wait-Health "http://127.0.0.1:$($ports.Python)/health" 180 'Python AI 服务'

    # ---------- Desktop ----------
    $desktopProc = Start-Process -FilePath $DesktopExe -PassThru
    # 桌面壳已起来，后续双击应直接唤起窗口，启动锁到此释放。
    if ($script:MutexHeld) { try { $startupMutex.ReleaseMutex() } catch { }; $script:MutexHeld = $false }
    $desktopProc.WaitForExit()
} catch {
    # 先释放启动锁再弹错误框：弹窗是模态的，用户没点“确定”前脚本不会继续，
    # 若此时仍持锁，再次双击就会误报“另一个 Verbot 正在启动”。
    if ($script:MutexHeld) { try { $startupMutex.ReleaseMutex() } catch { }; $script:MutexHeld = $false }
    Show-Fatal $_.Exception.Message
} finally {
    if ($script:MutexHeld) { try { $startupMutex.ReleaseMutex() } catch { }; $script:MutexHeld = $false }
    # 只有本次真的拉起过服务才停服；唤起已有实例/被占用直接退出的分支绝不能碰别人的进程。
    if ($mysqlProc -or $redisProc -or $javaProc -or $pythonProc) {
    foreach ($proc in @($pythonProc, $javaProc)) {
        if ($proc -and -not $proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
    }
    try {
        $redisCli = Join-Path $RedisHome 'redis-cli.exe'
        $redisPort = if ($script:Ports) { $script:Ports.Redis } else { 6380 }
        & $redisCli -h 127.0.0.1 -p $redisPort -a $cfg['REDIS_PASSWORD'] shutdown nosave 2>$null | Out-Null
    } catch { }
    if ($redisProc -and -not $redisProc.HasExited) { Stop-Process -Id $redisProc.Id -Force -ErrorAction SilentlyContinue }
    try {
        $mysqlAdmin = Join-Path $MysqlHome 'bin\mysqladmin.exe'
        $mysqlPort = if ($script:Ports) { $script:Ports.Mysql } else { 3307 }
        & $mysqlAdmin '--user=verbot' "--password=$($cfg['MYSQL_PASSWORD'])" '--host=127.0.0.1' "--port=$mysqlPort" shutdown 2>$null | Out-Null
    } catch { }
    Start-Sleep -Milliseconds 800
    if ($mysqlProc -and -not $mysqlProc.HasExited) { Stop-Process -Id $mysqlProc.Id -Force -ErrorAction SilentlyContinue }

    # 兜底清场：按「可执行文件在本安装目录下」结束仍在运行的运行时进程，
    # 否则异常退出会留下 mysqld/java，用户下次启动就被误报“端口被占用”。
    $deadline = (Get-Date).AddSeconds(10)
    while ((Get-Date) -lt $deadline) {
        $left = @(Get-CimInstance Win32_Process -Filter "Name='mysqld.exe' or Name='redis-server.exe' or Name='java.exe' or Name='python.exe'" -ErrorAction SilentlyContinue |
            Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($Root, [System.StringComparison]::OrdinalIgnoreCase) })
        if ($left.Count -eq 0) { break }
        foreach ($item in $left) {
            if ($item.ProcessId -ne $PID) { Stop-Process -Id $item.ProcessId -Force -ErrorAction SilentlyContinue }
        }
        Start-Sleep -Milliseconds 500
    }
    }
}
