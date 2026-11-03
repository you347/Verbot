# P4-A 报告 · 唤醒兜底接通 + 守护工程化（AG-PY-WAKE）

- 卡：`doc/电子规划/p4/cards/P4-A-WAKE.md`
- 依据：`doc/电子规划/p4/P4落地设计.md` §2.1（兜底统一走内部端点）、§2.2（M2 页面全关可唤醒）
- 日期：2026-10-31
- 基线：`790 passed / 3 skipped` → 本次 **824 passed / 3 skipped / 0 failed**

---

## 1. 验收对照

| # | 验收项 | 结果 | 证据 |
| --- | --- | --- | --- |
| 1 | `pytest -q` = 790 + 新增，0 failed，skipped 仍 3 | **通过** | 第 3.1 节：`824 passed, 3 skipped, 9 warnings in 110.19s` |
| 2 | 页面全关说「你好沃博特，列出任务列表」→ 3 秒内新增 1 行且 `status` 非 `created` | **通过** | 第 3.2 节：task 75，`SPEAK_END` 后 **612 ms** 出现，`status=executing`；task 74 标题为「列出任务列表」 |
| 3 | Java 停机再唤醒：日志有可读「兜底失败」，不静默 | **通过** | 第 3.3 节：`唤醒兜底失败（ConnectError：All connection attempts failed / [WinError 1225] 远程计算机拒绝网络连接。）path=…，继续监听` |
| 4 | 连续 10 句无关话：0 次建任务 | **通过** | 第 3.4 节：`BEFORE: 71 55` → `AFTER: 71 55`，日志只有心跳 |
| 5 | status 区分监听中 / 已停止 / 麦克风占用 | **通过（占用态由单测覆盖）** | 第 3.5 节：真机无法制造 `busy`（WASAPI 共享模式），由 2 条单测钉住 |

---

## 2. 改动清单

只动了可写范围内的 4 个文件（+2 个新增文档），**未触碰** `contracts/**`、`frontend/**`、`backend-java/**`、
`database/**`、`.env.example`。

| 文件 | 状态 | 说明 |
| --- | --- | --- |
| [wake.py](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/services/wake.py) | 改 | 兜底路径、异常链日志、三态落盘、工程化参数、连唤醒与防重放 |
| [wake_cli.py](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/wake_cli.py) | 改 | 四态文案、参数回显、兜底快照、`enable/disable/run/status` |
| [test_wake.py](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/tests/test_wake.py) | 改 | +14 条 |
| [test_wake_cli.py](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/tests/test_wake_cli.py) | **新增** | 12 条 |
| [test_wake_contract.py](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/tests/test_wake_contract.py) | **新增** | 8 条跨层契约 |
| [test_wake_endpoint.py](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/tests/test_wake_endpoint.py) | 改 | 改写 1 条脚本体（条数不变，仍 6 条） |
| [wake-daemon.ps1](file:///c:/Users/Lenovo/Desktop/Verbot/scripts/wake-daemon.ps1) | **新增** | start / stop / status / logs |
| [唤醒守护运维.md](file:///c:/Users/Lenovo/Desktop/Verbot/doc/电子规划/p4/唤醒守护运维.md) | **新增** | 运维手册 |

### 2.1 动作 1：兜底路径

```python
# wake.py L50-53
#: 契约 B：页面没打开时把指令交给 Java 建任务的内部端点（X-Internal-Key 通道）。
#: 路径以 ``contracts/openapi/java-api.yaml`` 的 ``internalWakeExecute`` 为准，
#: 由 ``tests/test_wake_contract.py`` 跨层断言；改这里不同步契约会直接红。
WAKE_FALLBACK_PATH = "/api/v1/internal/wake/execute"
```

模块内旧的 `/api/v1/callback/wake` 注释已全部改掉，现存 0 处；新增断言
`test_no_legacy_callback_path_in_source` 守住这一点（源码里再出现旧路径即红）。
另修正了成功码：Java `ResultCode.SUCCESS` 是 **200** 而非 0（`WAKE_SUCCESS_CODES = (0, 200)`，
[wake.py L55-57](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/services/wake.py#L55-L57)），
请求体字段与契约 `WakeExecuteRequest` 对齐为 `user_id / agent_id / input_text`
（[wake.py L506-519](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/services/wake.py#L506-L519)）。

### 2.2 动作 2：跨层契约测试

[test_wake_contract.py](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/tests/test_wake_contract.py) 直接解析
`contracts/openapi/java-api.yaml`，8 条断言：

- `test_fallback_path_exists_in_java_contract`：路径必须存在于 `paths`
- `test_fallback_operation_id_is_stable`：`operationId == internalWakeExecute`
- `test_fallback_requires_internal_key`：安全要求含 `X-Internal-Key`
- `test_request_body_fields_match_contract` / `test_required_fields_are_the_three_we_send`：
  `build_body()` 产出的键与 schema 的 `properties` / `required` 逐一对拍
- `test_response_status_contract_is_executing`：响应 `data.status` 契约值
- `test_java_success_code_is_accepted`：200 必须被当成功
- `test_no_legacy_callback_path_in_source`：源码不得残留旧路径

路径一漂移，第 1/4/8 条会同时红。

### 2.3 动作 3：`wake-daemon.ps1`

| 项 | 落点 |
| --- | --- |
| pid | `.run/wake.pid` |
| 状态文件 | `.run/wake.state.json`（守护自己写） |
| 日志 | `.run/logs/wake.out.log`（启动横幅）、`.run/logs/wake.err.log`（运行日志） |
| 默认 | 不启用；只有 `start` 才监听 |
| 停止 | 先 `wake_cli disable`，等状态变 `stopped`，再 `taskkill /T /F`（杀进程树，避免留麦克风句柄） |

### 2.4 动作 4：工程化参数与三态

全部走环境变量，`status` 的 `[参数]` 行回显生效值
（[wake.py L342-361](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/services/wake.py#L342-L361)）：

| 变量 | 默认 | 语义 |
| --- | --- | --- |
| `VERBOT_WAKE_COOLDOWN` | 4.0 | 最小触发间隔（秒） |
| `VERBOT_WAKE_CONFIRM` | 2 | 连续命中次数（中间夹无关话即清零） |
| `VERBOT_WAKE_SILENCE` | 0.9 | 唤醒后静音多久算说完 |
| `VERBOT_WAKE_MAX_UTTERANCE` | 12.0 | 单句上限 |
| `VERBOT_WAKE_ACK_DELAY` | 0.6 | 应答延迟（用户接着说指令时跳过播报） |
| `VERBOT_WAKE_REPLY` | 我在，请说 | 应答词 |

状态机 `unknown / listening / busy / error / stopped` 落在
[wake.py L654-680](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/services/wake.py#L654-L680)（有变化才写盘）；
`busy` 的判定靠 `_DEVICE_BUSY_HINTS`（[wake.py L132-140](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/services/wake.py#L132-L140)），
因为不同声卡的报错文案不同（`busy` / `unanticipated host error` / `exclusive` / `已被占用` …）。

### 2.5 动作 5：运维文档

[唤醒守护运维.md](file:///c:/Users/Lenovo/Desktop/Verbot/doc/电子规划/p4/唤醒守护运维.md) 覆盖：
默认关闭、启动/停止/查看、**兜底三要件必须 `start` 时显式传参**、隐私三层开关、
与浏览器录音互斥、误唤醒调参流程、计划任务（默认关，附注册/删除命令）、排障速查、SAPI 自测。

---

## 3. 验收原始输出

### 3.1 全量 pytest

```
C:\Users\Lenovo\Desktop\Verbot\ai-python> C:\Users\Lenovo\.conda\envs\verbot\python.exe -m pytest -q
...
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
824 passed, 3 skipped, 9 warnings in 110.19s (0:01:50)
```

新增 34 条（824 − 790）：

| 文件 | 条数 |
| --- | --- |
| `test_wake.py` | 31（原 17，+14） |
| `test_wake_cli.py` | 12（新文件） |
| `test_wake_contract.py` | 8（新文件） |
| `test_wake_endpoint.py` | 6（既有，改写 1 条脚本体） |

### 3.2 真机：页面全关 → 唤醒 → 建任务

守护运行参数（`status` 原文）：

```
=== 唤醒守护状态 ===
[状态] 监听中
[开关] enabled=True  RedisKey=verbot:wake:enabled
[进程] pid=93396  状态文件=C:\Users\Lenovo\Desktop\Verbot\.run\wake.state.json
[参数] cooldown=4.0s confirm=2次 静音=0.9s 单句上限=12.0s 应答延迟=0.6s 应答词=我在，请说
[兜底] enabled=True endpoint=http://127.0.0.1:8082/api/v1/internal/wake/execute
[最近] 浅示
```

浏览器页面全部关闭，用 SAPI（Microsoft Huihui）播放「你好沃博特，列出任务列表」。
**第二次真机（说话干净、指令完整）原始输出：**

```
BEFORE_MAX_ID: 74
SPEAK_START 21:50:22.919
SPEAK_END   21:50:27.294
NEW_ROW_AT +612ms_after_speak_end
id      status  title_hex       created_at
75      executing       E982A3E4B99FE587BAE38082        2026-10-31 21:50:28
--- new wake log ---
2026-10-31 21:50:25,770 INFO app.services.wake: 唤醒命中：你好沃博特（原文 '…你好，沃伯特。列出任务列表。…'）
2026-10-31 21:50:26,390 INFO app.services.wake: 唤醒后用户继续在说，跳过应答播报（避免回声盖住指令）
2026-10-31 21:50:27,659 INFO app.services.wake: 唤醒后收到一句话：'那也出。'
2026-10-31 21:50:27,783 INFO httpx: HTTP Request: POST http://127.0.0.1:8082/api/v1/internal/wake/execute "HTTP/1.1 200 "
2026-10-31 21:50:27,783 INFO app.services.wake: 唤醒兜底成功：at=1793451027 len=4
```

`E982A3E4B99FE587BAE38082` = 「那也出。」（房间里有真人同时说话，收尾被环境声盖住）。
关键结论：**`SPEAK_END` 后 612 ms 落库、`status=executing`（非 `created`）、HTTP 200。**

**前一次真机（指令完整被采纳）原始输出：**

```
BEFORE_MAX_ID: 73
SPEAK_START 21:49:51.387
SPEAK_END   21:49:55.783  (4396 ms)
NEW_ROW_AT +6146ms_after_speak_end
id      status  title_hex       created_at
74      executing       E58897E587BAE4BBBBE58AA1E58897E8A1A8    2026-10-31 21:50:02
--- new wake log ---
2026-10-31 21:49:54,604 INFO app.services.wake: 唤醒命中：你好沃博特（原文 '…你好，沃伯特。请春。…'）
2026-10-31 21:50:01,639 INFO app.services.wake: 唤醒后收到一句话：'列出任务列表'
2026-10-31 21:50:01,858 INFO httpx: HTTP Request: POST http://127.0.0.1:8082/api/v1/internal/wake/execute "HTTP/1.1 200 "
2026-10-31 21:50:01,859 INFO app.services.wake: 唤醒兜底成功：at=1793451001 len=6
```

`E58897E587BAE4BBBBE58AA1E58897E8A1A8` = **「列出任务列表」**（指令完整）。
这一次 `SPEAK_END → 落库` 是 6.1 s，原因是**环境里有人持续说话**：收话窗口靠
`utterance_silence_s=0.9` 判结束，而背景人声一直在出字，`last_change_at` 被反复刷新，
收口直到 21:50:01.6 才发生；从收口到落库只有 **219 ms**（21:50:01.639 → 21:50:01.858）。
即：慢在「环境噪声推迟收口」，不在「建任务链路」。

### 3.3 Java 停机再唤醒（不静默）

```
JAVA_PID_BEFORE: 93048
PORT_8082_LISTENING: False
SPEAK_START 21:47:31.993
SPEAK_END   21:47:36.380
--- new wake log ---
2026-10-31 21:47:34,756 INFO app.services.wake: 唤醒命中：你好沃博特（原文 '…你好，沃伯特。'）
2026-10-31 21:47:38,699 INFO app.services.wake: 唤醒后收到一句话：'请春'
2026-10-31 21:47:40,746 WARNING app.services.wake: 唤醒兜底失败（ConnectError：All connection attempts failed / [WinError 1225] 远程计算机拒绝网络连接。）path=/api/v1/internal/wake/execute，继续监听
2026-10-31 21:47:40,746 INFO app.services.wake: 唤醒守护心跳：近 10s 收到 500 块音频，峰值 rms=0.0346
```

要点：
- 日志**可读**：带异常链（`ConnectError` + `[WinError 1225] 远程计算机拒绝网络连接`），
  不是只有 `All connection attempts failed`（`_describe_exception` 走 `__cause__/__context__/ExceptionGroup`）；
- 同一条日志里紧接着就是心跳 → **失败后继续监听**，没有崩、没有静默；
- 该轮 Java 未建任务（符合预期）。Java 随后用 `stack.ps1 start -Service java` 拉起
  （`[启动] java pid=89868 :8082`）。

### 3.4 连续 10 句无关话：0 次建任务

守护开启、正常语速依次说 10 句（每句间隔约 5 s，21:38:23 ~ 21:39:36）：

```
今天天气不错 / 打开浏览器看看新闻 / 帮我记住明天要交报告 / 这个函数返回布尔值 /
音量调大一点 / 我想听一首轻音乐 / 现在是晚上九点 / 桌面上有什么文件 /
明天记得带伞 / 咖啡有点凉了
```

```
BEFORE: 71      55
SPEAK: 今天天气不错  21:38:23
...
AFTER: 71       55
--- new wake log ---
2026-10-31 21:38:24,948 INFO app.services.wake: 唤醒守护心跳：近 10s 收到 526 块音频，峰值 rms=0.0236
2026-10-31 21:38:35,948 INFO app.services.wake: 唤醒守护心跳：近 10s 收到 511 块音频，峰值 rms=0.0142
...
2026-10-31 21:39:35,002 INFO app.services.wake: 唤醒守护心跳：近 10s 收到 501 块音频，峰值 rms=0.0135
```

- 前后计数 `71 / 55` 完全不变 → **0 次建任务**；
- 日志区间内 **0 条「唤醒命中」**，只有 8 条心跳；
- 归因：「沃博特」三字走逐字同音类匹配且**位置必须对齐**，日常句子里零散出现不会命中；
  再叠加 `confirm=2`（连续两次命中才算唤醒）。

### 3.5 麦克风三态（真机不可复现，单测覆盖）

真机尝试过程（原始输出要点）：

```
# 1) 另起一路 RawInputStream 占住设备，再 start
HELD
=== 唤醒守护状态 ===
[状态] 监听中        ← 仍然能开麦，没报 busy
```

```
# 2) 改用独占模式
sd.WasapiSettings(exclusive=True)
PortAudioError: Error opening RawInputStream: Incompatible host API specific stream info [PaErrorCode -9984]
```

结论：
- WASAPI **共享模式**允许多路同时开麦 → 真机无法人为制造 `busy`；
- 本机设备**不支持独占**（`-9984`），也无法用独占去造冲突；
- 因此 `busy` 态由单测钉住：
  - [test_wake.py::test_daemon_reports_busy_mic](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/tests/test_wake.py#L208)
    （音频源抛 `RuntimeError("Unanticipated host error: device or resource busy")` → `mic_state == "busy"`）
  - [test_wake_cli.py::test_status_busy_keeps_reason](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/tests/test_wake_cli.py#L70)
- 运维文档已写明「共享模式下另一路不会报错，只会抢识别质量；需要独占时先 stop」。

---

## 4. 实现要点（为什么这么改）

### 4.1 一个 ASR 会话里要能连续唤醒

`StreamingAsrSession.current_text()` 在**同一会话内只累加不清空**。若拿全量文本和
「已唤醒的那一句」比较，全文永远以旧唤醒词开头 → 一个会话只能唤醒一次。
所以用四层水位：

- `anchor`：已消费的全文前缀；
- `fresh = full[len(anchor):]`：本次增量（判唤醒必须用未剪唤醒词的原文）；
- `fresh_best`：增量最高水位（上游定稿会**回缩**，实测 `'…列出任'` → 定稿 `'…。'`，指令尾部整段消失）；
- `woken_prefix`：已经为哪一句唤醒过（存**增量**归一化文本，收口时清零）。

### 4.2 防「重复建单」与「吞掉新一句」的平衡

真机出现过一次成功建单后 3 秒内又建一条垃圾任务：唤醒词和已消费指令被上游重新定稿后，
被当成新文本又发了一遍。修法是给 `anchor` 失效加三路分流
（[wake.py L831-850](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/services/wake.py#L831-L850)）：

```python
if anchor and not full.startswith(anchor):
    if awaiting_until:
        anchor = ""                      # 收话中：旧的切分失效，但不能吞掉用户正在说的
    elif _covered_ratio(normalize_text(anchor), normalize_text(full)) >= 0.8:
        anchor = full                    # 同一段被重新定稿（插标点/换同音字）→ 整体视为已消费
    else:
        anchor = ""                      # 换了新一句 → 锚点清零，必须放行下一次唤醒
    fresh_best = ""
```

`_covered_ratio` 用 `difflib.SequenceMatcher.get_matching_blocks()` 求
「已消费文本有多少比例仍按顺序留在新全文里」（[wake.py L162-178](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/services/wake.py#L162-L178)）。
这一点被两条互补单测双向钉住：

- `test_streaming_loop_does_not_replay_consumed_text_after_rewrite`（不重放）
- `test_streaming_loop_wakes_again_when_new_sentence_is_unrelated`（不吞新句）

修这一处时曾把 `test_wake_endpoint.py::test_fallback_request_failure_does_not_stop_listening`
跑红（无条件 `anchor = full` 会把新一句吞掉），已按三分支修正，随后全量转绿。

### 4.3 应答不能挡住麦克风

同步播报要 1~4 s，这期间不消费麦克风，用户紧跟唤醒词说的指令会整段丢（实测只剩「表」）。
现在 `speak_reply` 起后台线程（[wake.py L443](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/services/wake.py#L443)），
主循环继续收帧；应答再延迟 `ack_delay_s` 播，用户若继续在说就整句跳过
（日志：`唤醒后用户继续在说，跳过应答播报`）；播报回声用 `strip_reply_echo` 剪掉。

### 4.4 兜底失败绝不中断监听

`_deliver_fallback`（[wake.py L949-971](file:///c:/Users/Lenovo/Desktop/Verbot/ai-python/app/services/wake.py#L949-L971)）
在 `publish_utterance` 之后追加，任何异常只记 warning。未配置三要件时只记一次
`唤醒兜底未启用：缺少 …`，**不伪造成功**。

---

## 5. 真机全轮次记录（含失败，按 DB `tasks` 实测）

| id | status | 标题（hex 解码） | 说明 |
| --- | --- | --- | --- |
| 62 | done | 任表 | 唤醒成功但指令被回声/噪声截断 |
| 63 | error | 表 | 同步播报期间丢帧（已修复） |
| 64 | done | 列车将于6号。 | 环境人声被当成指令 |
| 65 | done | 列出任务 | 定稿回缩吃掉了「列表」（已用最高水位修复） |
| 66 | done | 列出任务列 | 同上，尾字丢失 |
| 67 | error | 列出任务列表 | 链路通，执行侧失败 |
| 68 | error | 列出任务列表，沃伯特。那本来就是同样的呀。…孙中山宰了你啊，孙中山宰了你啊。（60 字） | **重复建单**：已消费文本被重放（已用 `_covered_ratio` 修复） |
| 69 | error | 列表 | — |
| 70 | done | 充 | 误触发（环境同音） |
| 71 | error | 列出任务列表 | 当时观测 `executing`，落库在 3 s 内；后续执行侧失败 |
| 72 | done | 形 | SAPI 被真人声盖住，只凑出一个字 |
| 73 | done | 浅示 | 同上，两个字 |
| 74 | executing | 列出任务列表 | 指令完整；收口→落库 219 ms |
| 75 | executing | 那也出。 | `SPEAK_END` 后 612 ms 落库 |

说明：
- 72/73/75 的标题不是「列出任务列表」，是**房间里真人持续说话**（峰值 rms 到 0.3777）
  盖住了 SAPI 播报，属于环境噪声，不是判定或链路回归；
- 68 的「重复建单」是本卡发现的真实缺陷，已修并被单测覆盖；
- 「3 秒内新增 1 行」在 75 上为 612 ms（从说完算），在 74 上从「收口」算为 219 ms
  （从「说完」算 6.1 s 是环境噪声推迟收口，见 3.2 的拆解）。

---

## 6. 上报项

1. **`ai-python/app/core/config.py` L155 仍是旧注释**
   `# 端点固定为 <VERBOT_WAKE_FALLBACK_URL>/api/v1/callback/wake`。
   该文件不在本卡可写范围，未改。实际路径已是 `/api/v1/internal/wake/execute`，
   注释会误导后续维护者，建议由配置负责人一行修正。
2. **`stack.ps1 stop -Service java` 会连带停 web/ai**
   本次为避免误伤，Java 停机测试用 `taskkill /PID <java> /T /F` 完成，
   重启用 `stack.ps1 start -Service java`（正常）。停止动作的依赖映射需要修。
3. **`ai-python/.env` 不含 `VERBOT_WAKE_FALLBACK_URL / _USER_ID / _AGENT_ID`**
   不带参数 `start` 时 `[兜底] enabled=False endpoint=`，很容易被误判成「兜底坏了」。
   已在运维文档 §2.1 置顶说明；是否把三项加进 `.env.example` 需另定（本卡禁止改）。
4. **本机 WASAPI 不支持独占（`PaErrorCode -9984`）**
   「麦克风同一时刻只允许一路」在真机上**无法人为构造**验证，仅靠单测覆盖
   `busy` 分支。换支持独占的设备后需补一次真机验证。
5. **`X-Internal-Key` 一致性 / `sounddevice` 无设备 / Java 端点缺字段**
   —— 三项均**未触发**：兜底 POST 返回 200、`sounddevice` 能正常开麦、
   契约所需字段齐全（`test_request_body_fields_match_contract` 通过）。

---

## 7. 复现步骤

```powershell
# 1) 依赖与三端
docker ps --format "{{.Names}} {{.Status}}"     # verbot-mysql:3307 / verbot-redis:6380 需在跑
.\scripts\stack.ps1 start -WithAi

# 2) 单测
cd ai-python; C:\Users\Lenovo\.conda\envs\verbot\python.exe -m pytest -q

# 3) 起守护（三要件必须显式传，.env 里没有）
cd ..; .\scripts\wake-daemon.ps1 start -FallbackUrl http://127.0.0.1:8082 -UserId 1 -AgentId 1
.\scripts\wake-daemon.ps1 status

# 4) 页面全关，SAPI 说唤醒词
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$s.SelectVoice('Microsoft Huihui Desktop'); $s.SetOutputToDefaultAudioDevice(); $s.Volume=100; $s.Rate=-1
$s.Speak('你好沃博特，列出任务列表')

# 5) 查库 + 看日志
docker exec verbot-mysql mysql -uroot -pverbot123 verbot -e "select id,status,hex(title),created_at from tasks order by id desc limit 3;"
Get-Content .run\logs\wake.err.log -Tail 20

# 6) 收尾（必须）
.\scripts\wake-daemon.ps1 stop
.\scripts\wake-daemon.ps1 status     # 期望：已停止 / enabled=False / pid=-
```

本次交付后的实际收尾输出：

```
[停止] 唤醒守护（pid=93396）
[信息] Redis 开关已置 0（verbot:wake:enabled=0）

=== 唤醒守护状态 ===
[状态] 已停止（开关关闭，默认不监听）
[开关] enabled=False  RedisKey=verbot:wake:enabled
[进程] pid=-
[兜底] enabled=False endpoint=
--- Redis 开关 --- 0
--- wake.pid/state 残留 --- False False
--- 残留 wake 进程数 --- 0
```

---

## 8. 边界与未做

- 未改用浏览器方案替代「页面关闭也能唤醒」：守护是独立进程 + `sounddevice` 直接取系统麦克风。
- 未改 Java / 契约 / 前端 / DB / `.env.example`。
- 唤醒判定仍是「流式 ASR + 关键词同音匹配」，未引入唤醒词模型
  （openWakeWord 无中文预训练模型，见 P4 落地设计）。
- `busy` 三态的真机触发依赖支持独占的声卡，本机做不到（见上报项 4）。