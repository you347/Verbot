# 唤醒回落 · Python 侧 · 交付报告（report-01-python）

- 任务编号：唤醒回落 · Python 侧（AG-FE-WAKE-PY）
- 执行时间：2026-10-28 首次；2026-10-29 00:26-00:36 全量复验（本文件输出以 2026-10-29 复验为准）
- 仓库根：`c:\Users\Lenovo\Desktop\Verbot`
- 解释器：`C:\Users\Lenovo\.conda\envs\verbot\python.exe`
- 环境：web 5175 / java 8082 / python 8000；MySQL 3307 / Redis 6380（容器 `verbot-mysql` / `verbot-redis`）
- 可写边界：只改了 `ai-python/**` 与 `contracts/openapi/python-voice.yaml`；未碰 `frontend/**`、`backend-java/**`、`contracts/openapi/java-api.yaml`、`contracts/ws/events.md`。

## 一、实际执行的完整命令清单

```powershell
# 0) 基线勘察（只读）
git status --short
git log --oneline -8
Get-ChildItem -Path .\doc -Directory
Select-String -Path .\contracts\openapi\java-api.yaml -Pattern '^  /api'

# 1) 单测（新增文件 + 既有唤醒测试）
cd ai-python
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m pytest tests/test_wake_endpoint.py tests/test_wake.py -q

# 2) 全量回归
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m pytest -q

# 3) 只重启 AI 服务（不动 java / web）
$old = Get-Content 'c:\Users\Lenovo\Desktop\Verbot\.run\ai.pid'
taskkill /PID $old /T /F
Start-Process -FilePath 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' `
  -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8000' `
  -WorkingDirectory 'c:\Users\Lenovo\Desktop\Verbot\ai-python' `
  -RedirectStandardOutput 'c:\Users\Lenovo\Desktop\Verbot\.run\logs\ai.out.log' `
  -RedirectStandardError 'c:\Users\Lenovo\Desktop\Verbot\.run\logs\ai.err.log' `
  -WindowStyle Hidden -PassThru
Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8000/health' -TimeoutSec 10

# 4) 真实 JWT 验收（demo / VerbotDemo2026!）
$login = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8082/api/v1/auth/login' `
  -ContentType 'application/json; charset=utf-8' `
  -Body '{"method":"password","username":"demo","password":"VerbotDemo2026!"}'
$login.data.token | Set-Content -Path 'C:\Users\Lenovo\Desktop\Verbot\.run\demo.jwt' -Encoding ascii

# 4.1) 按守护进程的真实写入格式播种 Redis（at = 当前 Unix 秒）
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -c "import redis,json,time; r=redis.Redis(host='127.0.0.1',port=6380,db=0); print('seeded:', r.set('verbot:wake:last', json.dumps({'text':'列出任务列表','matched':'你好沃博特','at':int(time.time())}, ensure_ascii=False), ex=600))"

# 4.2) 轮询端点：同一 since=0 连调两次
curl.exe -s "http://127.0.0.1:8000/api/v1/voice/wake/last?since=0" -H "Authorization: Bearer $token"
curl.exe -s "http://127.0.0.1:8000/api/v1/voice/wake/last?since=0" -H "Authorization: Bearer $token"

# 5) 兜底状态：三要件缺省 / 只缺两项 / 全齐
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m app.wake_cli status
$env:VERBOT_WAKE_FALLBACK_URL='http://127.0.0.1:8082'
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m app.wake_cli status
$env:VERBOT_WAKE_FALLBACK_URL='http://127.0.0.1:8082'
$env:VERBOT_WAKE_USER_ID='1'
$env:VERBOT_WAKE_AGENT_ID='2'
$env:VERBOT_WAKE_WORKSPACE='C:/Users/Lenovo/Desktop/Verbot/demo-workspace'
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m app.wake_cli status

# 6) 兜底未配置时的真实日志（直接调用兜底入口，不依赖语音）
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -c "import asyncio,logging; logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s'); from app.services.wake import WakeDaemon; d=WakeDaemon(); asyncio.run(d._deliver_fallback('列出任务列表')); print('events=', d.events)"

# 7) 真机守护（失败兜底四要件未配置时）与心跳
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m app.wake_cli enable
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m app.wake_cli run *> 'C:\Users\Lenovo\Desktop\Verbot\.run\logs\wake-test-2.log'
# 用系统 SAPI（Microsoft Huihui Desktop, zh-CN）播放唤醒词与指令：
#   $s = New-Object System.Speech.Synthesis.SpeechSynthesizer
#   $s.SelectVoice('Microsoft Huihui Desktop'); $s.Speak('你好，沃博特')
#   Start-Sleep -Milliseconds 1800; $s.Speak('列出任务列表')
Get-Content 'C:\Users\Lenovo\Desktop\Verbot\.run\logs\wake-test-2.log' -Tail 30
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m app.wake_cli disable

# 8) 契约 B 的 Java 侧探针（只读 GET，不带副作用）
$code = curl.exe -s -o NUL -w "%{http_code}" "http://127.0.0.1:8082/api/v1/callback/wake"
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -c "import httpx; from app.core.config import settings; r = httpx.get('http://127.0.0.1:8082/api/v1/callback/wake', headers={'X-Internal-Key': settings.require_internal_key()}, timeout=5); print('GET with internal key ->', r.status_code)"
```

## 二、原始输出

### 2.1 单测（新增 6 个用例 + 既有唤醒用例）

```
.......................                                                  [100%]
23 passed, 2 warnings in 4.48s
```

### 2.2 全量回归

```
........................................................................ [ 10%]
........................................................................ [ 20%]
.................................s...................................... [ 31%]
........................................................................ [ 41%]
.....................................................ss................. [ 52%]
........................................................................ [ 62%]
........................................................................ [ 73%]
........................................................................ [ 83%]
........................................................................ [ 94%]
......................................                                   [100%]
683 passed, 3 skipped, 9 warnings in 90.78s (0:01:30)
```

基线 677 passed + 3 skipped；新增 6 个用例后为 **683 passed, 3 skipped**。

### 2.3 轮询端点（since 语义）

```
--- 第一次 since=0 ---
{"text":"列出任务列表","matched":"你好沃博特","at":1793201657}
--- 第二次 同一 since=0 ---
null
```

服务端日志（`ai.err.log`）：

```
2026-10-29 00:34:18,016 INFO [app.routers.voice] 前端取走唤醒指令：at=1793201657 len=6
```

（2.6 是真机守护写进去的指令，同样走这个端点取走一次。）

### 2.4 `wake_cli status` 的 fallback 字段

三要件全缺：

```json
{
  "enabled": false,
  "redis_key": "verbot:wake:enabled",
  "last_key": "verbot:wake:last",
  "last": null,
  "available": true,
  "unavailable_reason": null,
  "fallback": {
    "enabled": false,
    "endpoint": null,
    "reason": "缺少 VERBOT_WAKE_FALLBACK_URL / VERBOT_WAKE_USER_ID / VERBOT_WAKE_AGENT_ID",
    "user_id": 0,
    "agent_id": 0,
    "workspace_configured": false
  }
}
```

只配 URL（缺两项）：

```json
{
  "fallback": {
    "enabled": false,
    "endpoint": null,
    "reason": "缺少 VERBOT_WAKE_USER_ID / VERBOT_WAKE_AGENT_ID",
    "user_id": 0,
    "agent_id": 0,
    "workspace_configured": false
  }
}
```

三要件 + 工作区全齐：

```json
{
  "fallback": {
    "enabled": true,
    "endpoint": "http://127.0.0.1:8082/api/v1/callback/wake",
    "reason": null,
    "user_id": 1,
    "agent_id": 2,
    "workspace_configured": true
  }
}
```

### 2.5 兜底未配置：只记 warning，不发任何请求

```
2026-10-29 00:17:54,395 WARNING app.services.wake: 唤醒兜底未启用：缺少 VERBOT_WAKE_FALLBACK_URL / VERBOT_WAKE_USER_ID / VERBOT_WAKE_AGENT_ID
events= []
```

对应单测 `test_fallback_not_configured_sends_nothing` 同时打桩了 `httpx.AsyncClient`，
断言 `created == []`（客户端根本未被创建）与事件序列只有 `wake / reply / utterance`。

### 2.6 真机守护：唤醒 → 兜底 warning → 心跳继续（2026-10-29 00:34 复验）

首轮（00:13）曾因麦克风收音问题没出字；2026-10-29 00:34 重新跑真机后通过，日志（`.run/logs/wake-test-2.log`）：

```
2026-10-29 00:34:39,374 INFO app.services.wake: 唤醒守护已启动（唤醒词：你好沃博特 / 您好沃博特 / 嘿沃博特 / 沃博特）
2026-10-29 00:34:39,805 INFO app.services.asr: 流式 ASR 会话已建立：session_id=feb34ae074c04c51be86fd48c62972cd model=qwen-audio-3.1-asr-flash-streaming format=pcm sample_rate=16000
2026-10-29 00:34:49,818 INFO app.services.wake: 唤醒守护心跳：近 10s 收到 520 块音频，峰值 rms=0.0061
2026-10-29 00:34:59,824 INFO app.services.wake: 唤醒守护心跳：近 10s 收到 500 块音频，峰值 rms=0.0291
2026-10-29 00:35:09,833 INFO app.services.wake: 唤醒守护心跳：近 10s 收到 500 块音频，峰值 rms=0.3628
2026-10-29 00:35:12,091 INFO app.services.wake: 唤醒命中：你好沃博特（原文 '你好，沃伯特'）
2026-10-29 00:35:17,086 INFO app.services.wake: 唤醒后收到一句话：'列出列出任务'
2026-10-29 00:35:17,091 WARNING app.services.wake: 唤醒兜底未启用：缺少 VERBOT_WAKE_FALLBACK_URL / VERBOT_WAKE_US
ER_ID / VERBOT_WAKE_AGENT_ID
2026-10-29 00:35:19,850 INFO app.services.wake: 唤醒守护心跳：近 10s 收到 361 块音频，峰值 rms=0.4059
2026-10-29 00:35:29,851 INFO app.services.wake: 唤醒守护心跳：近 10s 收到 500 块音频，峰值 rms=0.0222
2026-10-29 00:35:39,874 INFO app.services.wake: 唤醒守护心跳：近 10s 收到 502 块音频，峰值 rms=0.0156
2026-10-29 00:35:49,876 INFO app.services.wake: 唤醒守护心跳：近 10s 收到 500 块音频，峰值 rms=0.0072
```

结论：
- 唤醒命中（同音「沃伯特」被同音类接住）；
- 兜底未配置时**只出现一条 warning**，没有发起任何请求；
- warning 之后守护继续心跳（00:35:19 起连续 4 条），线程未退出。

紧接着用真实 JWT 取走这条真机指令（没有再播种 Redis）：

```
--- 真机唤醒后 第一次 since=0 ---
{"text":"列出列出任务","matched":"wake","at":1793201717}
--- 同一 since=0 第二次 ---
null
```

说明「守护写 Redis → 前端轮询取走一次」的整链在真机上通了。`matched` 实际值是
`publish_utterance` 写入的来源标记 `wake`（不是唤醒词变体），契约描述已按实际值修正。

### 2.7 契约 B 的 Java 侧尚未落地

```
GET /api/v1/callback/wake -> HTTP 401     # 无 X-Internal-Key，被内部通道拦截器拦下
GET with internal key -> 404              # 带真实内部密钥后：路由不存在
```

`backend-java` 中没有任何 wake 相关代码（全仓 grep `wake` 只命中 ai-python），
说明 Java 卡还未实现 `POST /api/v1/callback/wake`。Python 侧已按约定路径调用，
在 Java 卡落地前配置兜底只会得到 404 → 记 warning、守护继续，不会伪造成功。

> 复验结束后已执行 `wake_cli disable` 并停止守护进程，`verbot:wake:enabled` 恢复为 `0`，
> 与复验前状态一致；未留下任何后台 daemon 进程。

## 三、改动位置

| 文件 | 改动 | 关键位置 |
| --- | --- | --- |
| `ai-python/app/routers/voice.py` | 新增 `GET /api/v1/voice/wake/last`（挂现有 router，JWT 自动继承） | L210-L263 |
| `ai-python/app/schemas/voice.py` | 新增 `WakeLastResponse`（text / matched / at） | L85-L96 |
| `ai-python/app/services/wake.py` | `WAKE_FALLBACK_PATH`、`WakeFallbackClient`、`fallback_status()`、`build_wake_fallback()`；`_listen_streaming` 在 `publish_utterance` 之后追加 `_deliver_fallback` | L46、L282-L412、L613、L624-L644 |
| `ai-python/app/core/config.py` | `verbot_wake_fallback_url/user_id/agent_id/workspace` + 空串转 0 校验 + `wake_fallback_missing` | L153-L160、L189-L200、L325-L335 |
| `ai-python/.env.example` | 新增 `VERBOT_WAKE_*` 四要件说明 | L155-L165 |
| `ai-python/app/wake_cli.py` | `status` 与 `run` 输出带 `fallback` 字段 | L21-L45、L71-L74 |
| `contracts/openapi/python-voice.yaml` | 新增 path + `WakeLastResponse` schema + 文件头第 7 条边界说明 | L34-L39、L168-L208、L340-L362 |
| `ai-python/tests/test_wake_endpoint.py` | 新增 6 个用例（since 语义 4 + 兜底 2） | 全文件 |

### 实现要点

1. **轮询端点不 new `WakeController`**：直接 `core_state.get_redis()` 读 `LAST_KEY`，
   复用 uvicorn 进程内单例，避免「按当前事件循环自建客户端 → 连接漏」。
   无记录 / `at <= since` → `200 + null`（不是 204）。
2. **取走即消费**：命中时 `DELETE verbot:wake:last`，返回值为 1 才返回记录，保证
   「同一条只返回一次」；不新增任何 Redis 键。`wake_cli status` 的 `last` 因此在被取走后变 `null`。
3. **兜底客户端**：惰性创建 `httpx.AsyncClient` 单例，按事件循环变化重建（与
   `WakeController._client` 同一理由）；超时 3s；不发重试、不写死信——它跑在监听线程里，
   `JavaCallbackClient` 的 1+3 次指数退避最长 13s，会积压麦克风音频。
4. **请求体**：`{text, user_id, agent_id, workspace_path, at}`，`workspace_path` 未配置时省略；
   请求头 `X-Internal-Key` 来自 `settings.require_internal_key()`，绝不写日志。
5. **异常处理**：`deliver()` 把任何异常收敛成 `False` + warning；`_deliver_fallback()` 再包一层
   兜底，记一条 `events {type: fallback}`，绝不冒泡到 `_listen_streaming`。
6. **红线**：`find_wake_span` / `strip_wake` / 收口状态机一行未改；仅在
   `publish_utterance` 与 `anchor = full_text` 之后追加了一次兜底调用。未新增 WS 事件。

## 四、已知限制

1. **契约 B 还未在 Java 落地**：`/api/v1/callback/wake` 目前 404。Python 侧已按约定实现，
   Java 卡补齐后即可联通；在此之前配置兜底只会记 warning，不会伪造任务创建成功。
2. **没有「页面是否打开」的在线信号**：兜底按配置无条件触发。页面开着且配置了兜底时，
   前端轮询与 Java 兜底可能各建一条任务。已在 `.env.example` 明确写出「页面开着时不要配」。
   若后续契约增加 presence 键（如前端轮询时刷新心跳），应在这里加判定。
3. **ASR 识别质量**：真机复验时把「列出任务列表」识别成「列出列出任务」、把「沃博特」识别成
   「沃伯特」。这是 ASR 侧的口音/回声问题，不是唤醒回落的改动；唤醒词靠同音类正常命中。
   兜底与轮询都按识别出的原文工作，不做二次改写。
4. **消费语义**：`GET` 会删除 `verbot:wake:last`，所以 `wake_cli status` 在被前端取走后
   看不到最近一条。若之后需要「前端看过还能回看」，应新增独立的消费水位键（当前契约未定义，
   故未自行新增 Redis 键）。
5. **并发窗口**：`GET` 是「先 get 再 delete」，两个并发请求里只有 delete 返回 1 的那个会
   返回记录；极端情况下若在 get 与 delete 之间守护进程写入了一条更新的记录，会被这次
   delete 一并删掉（窗口为一次网络往返，Redis 5.0 不支持 GETDEL；需要更强保证时改用 Lua CAS）。
6. **兜底客户端未显式 `aclose`**：红线不允许改 `_listen_streaming` 的 `finally` 收口块；
   客户端随事件循环生命周期走，循环变化时重建，进程常驻期间只有 1 个连接池，不会每次调用新建。
7. **`matched` 字段语义**：实际存储值是 `wake`（`publish_utterance` 的来源标记），不是命中的
   唤醒词变体。契约与本卡未要求改存储体，故保持原值并修正文档描述。

## 五、验收对照

| 验收项 | 结果 |
| --- | --- |
| `pytest -q` 677 + 新增全绿、skipped 3 | ✅ 683 passed, 3 skipped |
| `curl ...?since=0` 首次返回记录、同一 since 再调 null | ✅ 见 2.3（播种）与 2.6（真机指令） |
| `python -m app.wake_cli status` 有 fallback 字段 | ✅ 见 2.4（三种配置形态） |
| 兜底四要件未配置：只 warning、守护继续心跳 | ✅ 真机复验通过，见 2.6 |
| 交付物 `doc/唤醒回落/report-01-python.md` | ✅ 本文件 |
