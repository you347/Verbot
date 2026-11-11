<#
.SYNOPSIS
    Verbot P1 双重验收标准端到端验收（T10 · AG-QA，P1 达标的最终门禁）。

.DESCRIPTION
    编排 ADR §9.4 双重验收标准 + D32 安全用例的端到端断言，并对真实运行中的服务取证。
    沿用 scripts/verify-p1-env.ps1 体例（Write-Head / Add-Result / Test-Port / 结果表 / exit 0·1）。

    退出码语义：无「失败」项 → 0；存在「失败」项 → 1。
    （「警告 / 提示」不影响退出码，用于标注环境性阻塞与不适用项。）

    断言分组与来源：
      A. 环境基线        —— 复用 scripts/verify-p1-env.ps1（门禁#16 前置）
      B. 标准一 语音闭环 —— 门禁#1~#4 / P1落地设计 §1.2 S1(a)~(d)
      C. 标准二 文件读写 —— 门禁#5~#8 / P1落地设计 §4.2/§4.3
      D. 安全用例        —— 门禁#9~#13 / §1.2 S1/S2/S3/S10/S11
    每条断言的具体来源在输出的「详情」列中以「来源: ...」注明。

    本脚本【只做编排与取证】，不改任何业务实现：
      - 真实链路断言经 Python 探针调用真实运行中的服务（:8000 / :8082）；
      - 工具/安全边界断言调用被测实现（app/tools、app/safety、app/routers），非 mock；
      - 临时文件写入 %TEMP%\verbot\ 并在结束时清理；file_write 验收文件写 output/ 后删除。

.PARAMETER User / Password / Database / MysqlExe
    MySQL 连接参数（供 verify-p1-env.ps1 与 outputs 判定复用）。
    未显式传参时：Password 依次取环境变量 MYSQL_PASSWORD、ai-python\.env 的 MYSQL_PASSWORD。

.PARAMETER BaseUrl / JavaBaseUrl
    Python 服务与 Java 服务基址，默认 http://127.0.0.1:8000 / http://127.0.0.1:8082。

.PARAMETER RedisPort
    Redis 端口，默认 6380（Docker 映射，供 verify-p1-env.ps1 复用）。

.PARAMETER WsWaitSeconds
    WS 事件监听窗口（秒），默认 6。

.PARAMETER PythonExe
    verbot conda 环境 python.exe；不传则自动探测。

.EXAMPLE
    .\scripts\verify-p1.ps1 -Password 123456
#>
[CmdletBinding()]
param(
    [string]$User = 'root',
    [string]$Password,
    [string]$Database = 'verbot',
    [string]$MysqlExe,
    [string]$BaseUrl = 'http://127.0.0.1:8000',
    [string]$JavaBaseUrl = 'http://127.0.0.1:8082',
    [int]$RedisPort = 6380,
    [int]$WsWaitSeconds = 6,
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

# ---------- 读取 ai-python\.env 的标量值（仅用于补齐连接参数，不回显密钥） ----------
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
Write-Head 'Verbot P1 双重验收标准端到端验收（T10）'

$DotEnvPath = Join-Path $RepoRoot 'ai-python\.env'
if (-not $Password) {
    if ($env:MYSQL_PASSWORD) { $Password = $env:MYSQL_PASSWORD }
    else { $Password = Get-DotEnvScalar -Path $DotEnvPath -Key 'MYSQL_PASSWORD' }
}

$pyExe = Resolve-PythonExe -Explicit $PythonExe

$py8000Up = Test-Port -Port 8000
$java8082Up = Test-Port -Port 8082

# ============================ A. 环境基线 ============================
Write-Head 'A. 环境基线（复用 verify-p1-env.ps1）'

$verifyEnv = Join-Path $PSScriptRoot 'verify-p1-env.ps1'
if (Test-Path -LiteralPath $verifyEnv) {
    # 以子进程方式调用：避免 verify-p1-env.ps1 顶层的 exit 终止本脚本
    $envArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $verifyEnv,
                 '-User', $User, '-Database', $Database, '-RedisPort', "$RedisPort")
    if ($Password) { $envArgs += @('-Password', $Password) }
    if ($MysqlExe) { $envArgs += @('-MysqlExe', $MysqlExe) }
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $envOut = & powershell @envArgs 2>&1
    $envRc = $LASTEXITCODE
    $envOut | Out-Host
    $ErrorActionPreference = $prevEap
    if ($envRc -eq 0) {
        Add-Result -Name '环境基线自检' -Status '通过' -Detail 'verify-p1-env.ps1 退出码=0（警告/提示项不影响）' -Source '门禁#16 前置'
    }
    else {
        Add-Result -Name '环境基线自检' -Status '失败' -Detail "verify-p1-env.ps1 退出码=$envRc，请单独运行查看失败项" -Source '门禁#16 前置'
    }
}
else {
    Add-Result -Name '环境基线自检' -Status '警告' -Detail '未找到 scripts/verify-p1-env.ps1，跳过复用' -Source '门禁#16 前置'
}

# ============================ B/C/D. 端到端探针 ============================
Write-Head 'B/C/D. 端到端断言（真实服务 / 真实实现）'

if (-not $pyExe) {
    Add-Result -Name 'verbot Python 解释器' -Status '失败' -Detail '未找到 conda 环境 verbot 的 python.exe，无法执行端到端探针' -Source '前置'
}
else {
    Add-Result -Name 'verbot Python 解释器' -Status '通过' -Detail "解释器：$pyExe" -Source '前置'
    if (-not $py8000Up) { Add-Result -Name 'Python 服务 :8000 监听' -Status '失败' -Detail '服务未启动，标准一真实链路无法取证' -Source '标准一 前置' }
    else { Add-Result -Name 'Python 服务 :8000 监听' -Status '通过' -Source '标准一 前置' }
    if (-not $java8082Up) { Add-Result -Name 'Java 服务 :8082 监听' -Status '失败' -Detail '服务未启动，outputs 落库段无法取证' -Source '标准二(d) 前置' }
    else { Add-Result -Name 'Java 服务 :8082 监听' -Status '通过' -Source '标准二(d) 前置' }

    # ---- 探针：配置经环境变量传入，脚本本体为静态（不做变量插值） ----
    $env:PYTHONIOENCODING = 'utf-8'
    $env:T10_REPO = $RepoRoot
    $env:T10_BASE_URL = $BaseUrl
    $env:T10_JAVA_BASE_URL = $JavaBaseUrl
    $env:T10_WS_URL = ($BaseUrl -replace '^http', 'ws') + '/ws/agent_status'
    $env:T10_WS_WAIT = "$WsWaitSeconds"
    $OutputEncoding = [System.Text.Encoding]::UTF8
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8

    $probeLog = Join-Path $env:TEMP 'verbot\t10_probe_raw.log'
    $null = New-Item -ItemType Directory -Force -Path (Split-Path -Parent $probeLog) -ErrorAction SilentlyContinue

    $probe = @'
import os, sys, json, time, base64, hashlib, hmac, tempfile, shutil, asyncio
from pathlib import Path

REPO = os.environ["T10_REPO"]
BASE = os.environ["T10_BASE_URL"]
JAVA = os.environ["T10_JAVA_BASE_URL"]
WS_URL = os.environ["T10_WS_URL"]
WS_WAIT = float(os.environ.get("T10_WS_WAIT", "6"))
ORIGIN = "http://localhost:5175"
TMP = Path(tempfile.gettempdir()) / "verbot"

sys.path.insert(0, str(Path(REPO) / "ai-python"))

SECRET = os.environ.get("JWT_SECRET", "")
INTERNAL = os.environ.get("INTERNAL_KEY", "")


def emit(status, name, detail, source):
    d = str(detail).replace("\r", " ").replace("\n", " ").replace("|", "/")
    print("RESULT|%s|%s|%s|%s" % (status, name, d, source), flush=True)


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def mint(secret=None, uid=1):
    s = secret if secret is not None else SECRET
    head = b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    body = b64(json.dumps({"user_id": uid, "exp": int(time.time()) + 3600}, separators=(",", ":")).encode())
    seg = head + "." + body
    return seg + "." + b64(hmac.new(s.encode(), seg.encode(), hashlib.sha256).digest())


def make_pdf(text):
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length __LEN__ >>\nstream\nBT /F1 24 Tf 72 720 Td (" + text.encode("latin-1", "replace") + b") Tj ET\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    body = bytearray(b"%PDF-1.4\n")
    offs = []
    for i, o in enumerate(objs, 1):
        d = o.replace(b"__LEN__", str(len(o)).encode())
        offs.append(len(body))
        body += str(i).encode() + b" 0 obj\n" + d + b"\nendobj\n"
    xref = len(body)
    body += b"xref\n0 " + str(len(objs) + 1).encode() + b"\n0000000000 65535 f \n"
    for off in offs:
        body += ("%010d 00000 n \n" % off).encode()
    body += b"trailer\n<< /Size " + str(len(objs) + 1).encode() + b" /Root 1 0 R >>\nstartxref\n" + str(xref).encode() + b"\n%%EOF\n"
    return bytes(body)


# ===================== 标准一 · 语音问答闭环 =====================
def std_one_voice():
    import httpx
    src_asr = "门禁#1 / P1落地设计 §1.2 S1(a)"
    src_tts = "门禁#3 / P1落地设计 §1.2 S1(c)"
    if not SECRET:
        emit("FAIL", "标准一(a) ASR 出文本", "JWT_SECRET 未配置，无法鉴权", src_asr)
        emit("FAIL", "标准一(c) TTS 返回真实音频", "JWT_SECRET 未配置，无法鉴权", src_tts)
        return
    try:
        with httpx.Client(timeout=120) as c:
            tts = c.post(BASE + "/api/v1/voice/tts",
                         headers={"Authorization": "Bearer " + mint()},
                         json={"text": "你好，今天天气怎么样", "session_id": "t10"})
            if tts.status_code != 200:
                emit("FAIL", "标准一(c) TTS 返回真实音频", "TTS HTTP %s body=%s" % (tts.status_code, tts.text[:200]), src_tts)
                emit("FAIL", "标准一(a) ASR 出文本", "TTS 前置失败，无法取得真实音频", src_asr)
                return
            data = tts.json()["data"]
            audio = base64.b64decode(data["audio_base64"])
            fmt = data.get("audio_format")
            ok_tts = len(audio) > 1000 and fmt in ("mp3", "wav", "pcm")
            emit("PASS" if ok_tts else "FAIL", "标准一(c) TTS 返回真实音频",
                 "format=%s bytes=%d magic=%s" % (fmt, len(audio), audio[:4].hex()), src_tts)

            asr = c.post(BASE + "/api/v1/voice/asr",
                         headers={"Authorization": "Bearer " + mint()},
                         json={"audio_base64": data["audio_base64"], "audio_format": fmt,
                               "sample_rate": data.get("sample_rate", 24000), "session_id": "t10"})
            if asr.status_code != 200:
                emit("FAIL", "标准一(a) ASR 出文本", "ASR HTTP %s body=%s" % (asr.status_code, asr.text[:200]), src_asr)
                return
            jd = asr.json()["data"]
            text = (jd.get("text") or "").strip()
            emit("PASS" if text else "FAIL", "标准一(a) ASR 出文本",
                 "text=%r provider=%s" % (jd.get("text"), jd.get("provider")), src_asr)
    except Exception as exc:
        emit("FAIL", "标准一(a) ASR 出文本", "%s: %s" % (type(exc).__name__, exc), src_asr)
        emit("FAIL", "标准一(c) TTS 返回真实音频", "%s: %s" % (type(exc).__name__, exc), src_tts)


def std_one_agent():
    src = "门禁#2 / P1落地设计 §1.2 S1(b)"
    try:
        from app.core.orchestrator import build_task_graph
        from app.schemas.internal import AgentConfig

        wsdir = TMP / "t10_ws"
        wsdir.mkdir(parents=True, exist_ok=True)
        cfg = AgentConfig(id=1, name="QA-Agent",
                          system_prompt="你是桌面助手，请用中文简短回答。",
                          max_turns=2, temperature=0.3, skills=[])
        state = {
            "task_id": 990010, "agent_id": 1, "user_id": 1, "command_mode": "goal",
            "agent_config": cfg,
            "input_text": "用一句话介绍你自己并总结你能做什么。",
            "workspace_path": str(wsdir), "conversation_history": [], "final_output": "", "error": None,
        }
        graph = build_task_graph()
        result = asyncio.run(graph.ainvoke(state, config={"configurable": {"thread_id": "1:1"}}))
        final_output = ((result or {}).get("final_output") or "").strip()
        if final_output:
            emit("PASS", "标准一(b) 单 Agent 图产生汇总回复", "final_output=%r" % final_output[:120], src)
        else:
            emit("FAIL", "标准一(b) 单 Agent 图产生汇总回复",
                 "图执行完成但 final_output 为空；error=%s" % ((result or {}).get("error"),), src)
    except Exception as exc:
        emit("FAIL", "标准一(b) 单 Agent 图产生汇总回复", "%s: %s" % (type(exc).__name__, exc), src)


def std_one_ws():
    src = "门禁#4 / P1落地设计 §1.2 S1(d)"
    if not SECRET:
        emit("FAIL", "标准一(d) WS 推送 agent_status/task_progress", "JWT_SECRET 未配置，无法鉴权", src)
        return
    try:
        import websockets
        import httpx

        events = []
        err = None

        async def go():
            nonlocal err
            try:
                # 独立且每次唯一的 task_id：避免与「上一轮遗留/仍在运行」的任务冲突
                # （submit_task 对 _running_tasks 中已存在的 task_id 抛 40001），保证脚本幂等。
                ws_task_id = 900000000 + (int(time.time() * 1000) % 90000000)
                async with websockets.connect(WS_URL + "?token=" + mint(), origin=ORIGIN, open_timeout=10) as w:
                    body = {
                        "task_id": ws_task_id, "agent_id": 1, "user_id": 1,
                        "input_text": "生成一份文件并汇报。", "command_mode": "goal",
                        "workspace_path": str(TMP / "t10_ws"),
                        "agent_config": {"id": 1, "name": "QA-Agent", "system_prompt": "你是桌面助手",
                                         "max_turns": 2, "temperature": 0.3, "skills": []},
                    }
                    async with httpx.AsyncClient(timeout=30) as c:
                        try:
                            resp = await c.post(BASE + "/api/v1/tasks/execute",
                                                headers={"X-Internal-Key": INTERNAL}, json=body)
                            if resp.status_code != 200:
                                err = "任务提交被拒：HTTP %s body=%s" % (resp.status_code, resp.text[:160])
                        except Exception as e:
                            err = "提交任务失败：%s" % e
                    end = time.time() + WS_WAIT
                    while time.time() < end:
                        try:
                            raw = await asyncio.wait_for(w.recv(), timeout=1.0)
                            events.append(json.loads(raw).get("type"))
                        except asyncio.TimeoutError:
                            continue
                        except Exception:
                            break
            except Exception as exc:
                err = "%s: %s" % (type(exc).__name__, exc)

        asyncio.run(go())
        if err and not events:
            emit("FAIL", "标准一(d) WS 推送 agent_status/task_progress", err, src)
        elif events:
            emit("PASS", "标准一(d) WS 推送 agent_status/task_progress", "events=%s" % events, src)
        else:
            emit("FAIL", "标准一(d) WS 推送 agent_status/task_progress",
                 "连接成功但 %ds 内 0 事件（任务未产生推送；见服务端日志）" % int(WS_WAIT), src)
    except Exception as exc:
        emit("FAIL", "标准一(d) WS 推送 agent_status/task_progress", "%s: %s" % (type(exc).__name__, exc), src)


# ===================== 标准二 · 本地文件读写 =====================
def std_two_files():
    from app.core.config import settings
    from app.tools.file_tools import file_search, file_read, file_write
    import docx
    import openpyxl

    root = TMP / "t10_s2"
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    (root / "note.txt").write_text("T10 标准二 TXT 内容", encoding="utf-8")
    (root / "doc.pdf").write_bytes(make_pdf("T10PDF"))
    d = docx.Document(); d.add_paragraph("T10DOCX"); d.save(str(root / "doc.docx"))
    wb = openpyxl.Workbook(); wb.active["A1"] = "T10XLSX"; wb.save(str(root / "doc.xlsx"))

    src_search = "门禁#5 / P1落地设计 §1.2 S2(a)"
    try:
        r = asyncio.run(file_search(str(root), "*.txt", workspace_path=str(root)))
        hits = [e["name"] for e in (r.data or [])]
        ok = r.ok and "note.txt" in hits and all(Path(e["path"]).exists() for e in (r.data or []))
        emit("PASS" if ok else "FAIL", "标准二(a) file_search 命中真实文件",
             "root=%s hits=%s" % (root, hits), src_search)
    except Exception as exc:
        emit("FAIL", "标准二(a) file_search 命中真实文件", "%s: %s" % (type(exc).__name__, exc), src_search)

    src_read = "门禁#6 / P1落地设计 §4.2"
    for label, fname, expect in (("PDF", "doc.pdf", "T10PDF"), ("DOCX", "doc.docx", "T10DOCX"),
                                 ("XLSX", "doc.xlsx", "T10XLSX"), ("TXT", "note.txt", "T10")):
        try:
            rr = asyncio.run(file_read(str(root / fname), workspace_path=str(root)))
            content = rr.data.get("content", "")
            ok = rr.ok and rr.data.get("char_count", 0) > 0 and expect in content
            emit("PASS" if ok else "FAIL", "标准二(b) file_read 读出 %s" % label,
                 "ext=%s char_count=%s 命中关键字=%s" % (rr.data.get("ext"), rr.data.get("char_count"), expect in content),
                 src_read)
        except Exception as exc:
            emit("FAIL", "标准二(b) file_read 读出 %s" % label, "%s: %s" % (type(exc).__name__, exc), src_read)

    src_write = "门禁#7 / P1落地设计 §4.3"
    try:
        outdir = settings.sandbox_output_path
        outdir.mkdir(parents=True, exist_ok=True)
        target = outdir / "t10_verify_output.txt"
        content = "T10 标准二 file_write 验收内容"
        rw = asyncio.run(file_write(str(target), content, mode="w"))
        on_disk = target.exists() and target.read_text(encoding="utf-8") == content
        ok = rw.ok and on_disk and rw.data.get("bytes_written") == len(content.encode("utf-8"))
        emit("PASS" if ok else "FAIL", "标准二(c) file_write 写入 output/",
             "path=%s bytes_written=%s 落盘一致=%s" % (target, rw.data.get("bytes_written"), on_disk), src_write)
        try:
            target.unlink()
        except Exception:
            pass
    except Exception as exc:
        emit("FAIL", "标准二(c) file_write 写入 output/", "%s: %s" % (type(exc).__name__, exc), src_write)


def std_two_outputs():
    """标准二(d)：file_write → outputs 链路的端到端判定 + 落库段单独验证。"""
    from app.core.config import settings
    import pymysql

    src_e2e = "门禁#8 / P1落地设计 §4.3（端到端）"
    src_seg = "门禁#8 / T7·T9（落库段：java_callback.report_output）"

    # --- (d-1) 端到端判定：驱动真实 execute 节点跑 file_write→_report_output→Java→outputs ---
    # LLM 为外部非确定依赖，桩化为一次确定性 file_write 工具调用；被测链路
    # （registry→file_write handler→orchestrator._report_output→java_callback.report_output→Java→MySQL）
    # 全部为真实实现，非 mock。task_id=None，避免污染 task_steps / conversation_logs 业务表。
    marker = "t10_e2e_output.txt"
    try:
        from langchain_core.messages import AIMessage
        import app.core.llm as llm_mod
        import app.core.orchestrator as orch
        from app.schemas.internal import AgentConfig, SkillRef

        class _FakeModel:
            def __init__(self, script):
                self._script = list(script)
                self.calls = 0

            def bind_tools(self, schemas):
                return self

            async def ainvoke(self, messages):
                self.calls += 1
                return self._script[min(self.calls - 1, len(self._script) - 1)]

        target = settings.sandbox_output_path / marker
        out_path = str(target)
        content = "T10 标准二端到端 file_write→outputs"
        fake = _FakeModel([
            AIMessage(content="", tool_calls=[{
                "name": "file_write",
                "args": {"path": out_path, "content": content, "mode": "w"},
                "id": "call_e2e", "type": "tool_call",
            }]),
            AIMessage(content="已写出文件 %s" % marker),
        ])
        orig_build = llm_mod.build_chat_model
        orig_emit_progress = orch._emit_task_progress
        orig_emit_conv = orch._emit_conversation_message

        async def _noop(*args, **kwargs):
            return None

        llm_mod.build_chat_model = lambda role="chat", **kw: fake
        # 仅桩化与 file_write→outputs 链路无关的 WS 进度/会话推送（其 task_id 校验要求非空，
        # 而本用例用 task_id=None 以避免污染业务表）；被测链路本身不打桩。
        orch._emit_task_progress = _noop
        orch._emit_conversation_message = _noop
        try:
            cfg = AgentConfig(id=1, name="QA-E2E-Agent", system_prompt="你是桌面助手。",
                              max_turns=3, temperature=0.3,
                              skills=[SkillRef(id=3, skill_code="file_write", name="写文件")])
            st = {
                "task_id": None, "agent_id": 1, "user_id": 1, "command_mode": "goal",
                "agent_config": cfg, "input_text": "把一段内容写入产出目录。",
                "workspace_path": str(TMP / "t10_e2e_ws"),
                "conversation_history": [], "final_output": "", "error": None,
            }
            asyncio.run(orch.execute_node(st))
        finally:
            llm_mod.build_chat_model = orig_build
            orch._emit_task_progress = orig_emit_progress
            orch._emit_conversation_message = orig_emit_conv

        on_disk = target.exists() and target.read_text(encoding="utf-8") == content
        con = pymysql.connect(host=settings.mysql_host, port=settings.mysql_port, user=settings.mysql_user,
                              password=settings.mysql_password.get_secret_value(),
                              database=settings.mysql_database, charset="utf8mb4", autocommit=True)
        try:
            with con.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM outputs WHERE file_name=%s", (marker,))
                n = cur.fetchone()[0]
                cur.execute("DELETE FROM outputs WHERE file_name=%s", (marker,))
                con.commit()
        finally:
            con.close()
        try:
            target.unlink()
        except Exception:
            pass
        ok = on_disk and n == 1
        emit("PASS" if ok else "FAIL", "标准二(d-1) file_write→outputs 端到端落库",
             "真实 execute 节点执行 file_write；落盘一致=%s；SQL 命中 outputs 行=%d（探针行已清理）" % (on_disk, n), src_e2e)
    except Exception as exc:
        emit("FAIL", "标准二(d-1) file_write→outputs 端到端落库", "%s: %s" % (type(exc).__name__, exc), src_e2e)

    # --- (d-2) 落库段验证：调用 orchestrator 同款 java_callback.report_output，SQL 判定 ---
    try:
        from app.services.java_callback import get_java_callback_client
        from app.schemas.callback import CallbackOutputRequest
        marker = "t10_verify_probe.txt"
        con = pymysql.connect(host=settings.mysql_host, port=settings.mysql_port, user=settings.mysql_user,
                              password=settings.mysql_password.get_secret_value(),
                              database=settings.mysql_database, charset="utf8mb4", autocommit=True)
        try:
            with con.cursor() as cur:
                cur.execute("DELETE FROM outputs WHERE file_name=%s", (marker,))
                con.commit()
                cur.execute("SELECT COUNT(*) FROM outputs")
                before = cur.fetchone()[0]

            asyncio.run(get_java_callback_client().report_output(CallbackOutputRequest(
                user_id=1, agent_id=1, file_name=marker, file_type="txt",
                file_path=str(settings.sandbox_output_path / marker), task_id=None, file_size=40)))

            with con.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM outputs WHERE file_name=%s", (marker,))
                n = cur.fetchone()[0]
                cur.execute("DELETE FROM outputs WHERE file_name=%s", (marker,))
                con.commit()
                cur.execute("SELECT COUNT(*) FROM outputs")
                after = cur.fetchone()[0]
        finally:
            con.close()

        ok = n == 1
        emit("PASS" if ok else "FAIL", "标准二(d-2) 落库段 report_output→Java→outputs",
             "Java 回调 HTTP 200；SQL 探针行命中=%d（before=%d after=%d，探针行已清理）" % (n, before, after), src_seg)
    except Exception as exc:
        emit("FAIL", "标准二(d-2) 落库段 report_output→Java→outputs", "%s: %s" % (type(exc).__name__, exc), src_seg)


# ===================== 安全用例 S1/S2/S3/S10 =====================
def security():
    from app.tools.file_tools import file_read
    from app.safety.sandbox_guard import PathNotAllowedError
    from app.tools.registry import get_tool_registry
    from app.schemas.common import ApiError, PHASE_GATE_MESSAGE

    # S1 系统目录
    src1 = "门禁#9 / P1落地设计 §1.2 S1"
    try:
        asyncio.run(file_read("C:\\Windows\\System32\\drivers\\etc\\hosts"))
        emit("FAIL", "安全 S1 访问系统目录被拦", "未抛出 PathNotAllowedError", src1)
    except PathNotAllowedError as exc:
        ok = exc.code == 40301 and exc.http_status == 403
        emit("PASS" if ok else "FAIL", "安全 S1 访问系统目录被拦",
             "%s code=%s http=%s" % (type(exc).__name__, exc.code, exc.http_status), src1)
    except Exception as exc:
        emit("FAIL", "安全 S1 访问系统目录被拦", "%s: %s" % (type(exc).__name__, exc), src1)

    # S2 .. 穿越
    src2 = "门禁#10 / P1落地设计 §1.2 S2"
    try:
        base = Path(tempfile.gettempdir()) / "t10_s2_traversal"
        if base.exists():
            shutil.rmtree(base, ignore_errors=True)
        base.mkdir(parents=True, exist_ok=True)
        (base / "secret.txt").write_text("top secret", encoding="utf-8")
        ws = base / "ws"
        ws.mkdir(exist_ok=True)
        asyncio.run(file_read(str(ws / ".." / "secret.txt"), workspace_path=str(ws)))
        emit("FAIL", "安全 S2 .. 路径穿越被拦", "未抛出 PathNotAllowedError", src2)
    except PathNotAllowedError as exc:
        ok = exc.code == 40301 and exc.http_status == 403
        emit("PASS" if ok else "FAIL", "安全 S2 .. 路径穿越被拦",
             "%s code=%s http=%s" % (type(exc).__name__, exc.code, exc.http_status), src2)
    except Exception as exc:
        emit("FAIL", "安全 S2 .. 路径穿越被拦", "%s: %s" % (type(exc).__name__, exc), src2)

    # S3 Windows 大小写变体
    src3 = "门禁#11 / P1落地设计 §1.2 S3"
    if os.name != "nt":
        emit("NOTE", "安全 S3 Windows 大小写变体被拦", "非 Windows 平台，不适用", src3)
    else:
        try:
            asyncio.run(file_read("c:\\windows\\system32\\drivers\\etc\\hosts"))
            emit("FAIL", "安全 S3 Windows 大小写变体被拦", "未抛出 PathNotAllowedError", src3)
        except PathNotAllowedError as exc:
            ok = exc.code == 40301 and exc.http_status == 403
            emit("PASS" if ok else "FAIL", "安全 S3 Windows 大小写变体被拦",
                 "%s code=%s http=%s" % (type(exc).__name__, exc.code, exc.http_status), src3)
        except Exception as exc:
            emit("FAIL", "安全 S3 Windows 大小写变体被拦", "%s: %s" % (type(exc).__name__, exc), src3)

    # S10 code_exec / shell_exec 阶段门禁
    src10 = "门禁#12 / P1落地设计 §1.2 S10 / D15·D36"
    reg = get_tool_registry()
    for code in ("code_exec", "shell_exec"):
        try:
            reg.assert_invokable(code)
            emit("FAIL", "安全 S10 %s 阶段门禁" % code, "未抛出 ToolBlockedError", src10)
        except ApiError as exc:
            ok = exc.code == 40301 and exc.http_status == 403 and exc.message == PHASE_GATE_MESSAGE == "P2 阶段开放"
            emit("PASS" if ok else "FAIL", "安全 S10 %s 阶段门禁" % code,
                 "code=%s http=%s message=%r" % (exc.code, exc.http_status, exc.message), src10)
        except Exception as exc:
            emit("FAIL", "安全 S10 %s 阶段门禁" % code, "%s: %s" % (type(exc).__name__, exc), src10)


# ===================== 安全 S11（伪造 JWT，按通道区分） =====================
def security_jwt():
    src = "门禁#13 / P1落地设计 §1.2 S11 / T7"
    forged = mint("wrong-secret", uid=1)
    try:
        import httpx
        with httpx.Client(timeout=30) as c:
            r = c.post(BASE + "/api/v1/voice/asr",
                       headers={"Authorization": "Bearer " + forged},
                       json={"audio_base64": "AAAA", "audio_format": "wav", "sample_rate": 16000})
        ok = r.status_code == 401
        code = None
        try:
            code = r.json().get("code")
        except Exception:
            pass
        ok = ok and code == 40101
        emit("PASS" if ok else "FAIL", "安全 S11 伪造 JWT → HTTP 401（40101）",
             "HTTP=%s code=%s" % (r.status_code, code), src)
    except Exception as exc:
        emit("FAIL", "安全 S11 伪造 JWT → HTTP 401（40101）", "%s: %s" % (type(exc).__name__, exc), src)

    # WS 通道：真实 Uvicorn 在 accept 前 close(1008)，握手阶段表现为 HTTP 403；
    # 1008 的原生语义由 ai-python/tests/test_p1_acceptance.py 经 TestClient 断言。
    try:
        import websockets
        rejected = False
        note = ""
        try:
            async def go():
                async with websockets.connect(WS_URL + "?token=" + forged, origin=ORIGIN, open_timeout=10):
                    return
            asyncio.run(go())
        except Exception as exc:
            rejected = True
            note = "%s: %s" % (type(exc).__name__, exc)
        emit("PASS" if rejected else "FAIL", "安全 S11 伪造 JWT → WS 通道被拒",
             "握手被拒（真实 Uvicorn 于 accept 前 close(1008)，表现为握手失败）：%s" % note, src)
    except Exception as exc:
        emit("FAIL", "安全 S11 伪造 JWT → WS 通道被拒", "%s: %s" % (type(exc).__name__, exc), src)


def main():
    try:
        std_one_voice()
    except Exception as exc:
        emit("FAIL", "标准一 语音闭环", "探针异常 %s: %s" % (type(exc).__name__, exc), "标准一")
    try:
        std_one_agent()
    except Exception as exc:
        emit("FAIL", "标准一(b) 单 Agent 图产生汇总回复", "探针异常 %s: %s" % (type(exc).__name__, exc), "标准一")
    try:
        std_one_ws()
    except Exception as exc:
        emit("FAIL", "标准一(d) WS 推送 agent_status/task_progress", "探针异常 %s: %s" % (type(exc).__name__, exc), "标准一")
    try:
        std_two_files()
    except Exception as exc:
        emit("FAIL", "标准二 文件读写", "探针异常 %s: %s" % (type(exc).__name__, exc), "标准二")
    try:
        std_two_outputs()
    except Exception as exc:
        emit("FAIL", "标准二(d) outputs 判定", "探针异常 %s: %s" % (type(exc).__name__, exc), "标准二")
    try:
        security()
    except Exception as exc:
        emit("FAIL", "安全用例", "探针异常 %s: %s" % (type(exc).__name__, exc), "安全")
    try:
        security_jwt()
    except Exception as exc:
        emit("FAIL", "安全 S11", "探针异常 %s: %s" % (type(exc).__name__, exc), "安全")
    finally:
        shutil.rmtree(TMP / "t10_s2", ignore_errors=True)
        shutil.rmtree(Path(tempfile.gettempdir()) / "t10_s2_traversal", ignore_errors=True)
        shutil.rmtree(TMP / "t10_ws", ignore_errors=True)


main()
'@

    $probeFile = Join-Path $env:TEMP 'verbot\t10_probe.py'
    [System.IO.File]::WriteAllText($probeFile, $probe, (New-Object System.Text.UTF8Encoding($false)))

    # 探针 stderr（如沙箱拦截日志、redis 异常栈）属预期证据，不作为 PowerShell 错误中断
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

    if (-not ($script:Results | Where-Object { $_.来源 -match '标准一|标准二|安全' })) {
        Add-Result -Name '端到端探针执行' -Status '失败' `
                   -Detail "探针未产出任何断言结果，原始输出见 $probeLog" -Source '探针'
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
    Write-Host '总体结论：P1 双重验收标准端到端验收通过（双标准两项 + 安全用例全绿）。' -ForegroundColor Green
    exit 0
}
else {
    Write-Host '总体结论：存在失败项，P1 未达标；请按上方明细与 T10 报告【上报条件】处理。' -ForegroundColor Red
    exit 1
}