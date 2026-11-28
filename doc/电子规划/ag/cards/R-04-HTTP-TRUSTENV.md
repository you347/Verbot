# R-04 · 出站客户端 `trust_env=False`（内部/本机通道）

- 依据：`doc/audit_2026-11-27/99-final-audit-report.md` TOP4；A6b-01；`10-remediation-upgrade-plan.md` v1.1 W2.1。
- 基线：master `79575f4`；Batch 1；**可与 Lane P 并行（只改独立文件，不碰 orchestrator/config）**。
- 角色：Python 基础设施工程师。
- 依赖：无（R-03 的 Redis 改动不涉及本卡）。

## 1. 目标

所有**本机/内部** HTTP 客户端不读取宿主 `HTTP(S)_PROXY/NO_PROXY`，避免 `NO_PROXY` 含 IPv6 字面量等异常配置导致 `httpx` 构造/请求直接抛 `InvalidURL`，进而让 Java 回调、TTS、团队/唤醒/日程通道全断（"WS 说 done、DB 是 error"）。

### 非目标（硬边界）

- 不改公网抓取 `web_scrape` 的代理行为（它可能需要宿主代理；保持 `trust_env=True` 或显式配置）。
- 不改任何 URL/超时/重试/协议；不改业务逻辑。
- 不改 Java/前端/contracts/DB。
- 不引入新依赖；不全局 monkeypatch `httpx`。

## 2. 现状清单（已核实）

| 文件:行 | 用途 | 当前 | 处置 |
|---|---|---|---|
| `app/services/java_callback.py:142-146` | Python→Java 回调 | 无 `trust_env` | **改 False** |
| `app/services/team_run.py:252` | 团队成员执行（Java 内部） | 无 | **改 False** |
| `app/services/wake.py:503` | 唤醒兜底（Java 内部 URL） | 无 | **改 False** |
| `app/services/tts_providers.py:346` | Breeze 本地 TTS | 无 | **改 False** |
| `app/services/tts_providers.py:133` | 其它 TTS 供应商（可能公网） | 无 | 保持，按 base_url 显式配置 |
| `app/services/asr.py:415` | ASR 上传（云/本地两用） | 无 | 按 provider 决定；本地 provider 用 False |
| `app/tools/daymind_tools.py:85` | DayMind 本机服务 | 无 | **改 False** |
| `app/tools/kwey_tools.py:60` | Kwey 本机服务 | 已 `trust_env=False` | 不动，作为范例 |
| `app/mcp/http.py:93` | MCP HTTP | 已 False | 不动 |
| `app/tools/web_tools.py:236` | 公网抓取 | 无 | 保持（代理可能必需）；加注释说明 |

## 3. 改动设计

1. 新增 `ai-python/app/core/http.py`：

```python
def internal_async_client(**kwargs) -> httpx.AsyncClient:
    """本机/内部服务专用：不读取宿主代理环境。"""
    kwargs.setdefault("trust_env", False)
    return httpx.AsyncClient(**kwargs)
```

2. 上表"改 False"的客户端全部改用 `internal_async_client(...)`（或显式 `trust_env=False`，工厂优先）。
3. 对公网/云供应商客户端保持原样，并在调用处注释"允许宿主代理"；`asr` 按 provider 分支：
   - `ASR_PROVIDER=local` / base_url 指向 loopback → 内部工厂；
   - 云端 DashScope → 保持默认。
4. 新增测试 `ai-python/tests/test_http_trust_env.py`：
   - monkeypatch `os.environ["NO_PROXY"]="::1"`、`HTTP_PROXY` 指向非法地址；
   - 断言 `internal_async_client()` 可构造、`java_callback` 客户端可构造；不真发请求；
   - 断言 `web_scrape` 客户端仍读取环境（若实现为显式）。
5. 运行 `grep -rn "httpx.AsyncClient(" app --include=*.py`，报告逐项分类（内部/公网/已正确）。

## 4. 可写白名单

- 新增 `ai-python/app/core/http.py`。
- `ai-python/app/services/java_callback.py`、`team_run.py`、`wake.py`、`tts_providers.py`、`asr.py`。
- `ai-python/app/tools/daymind_tools.py`（仅客户端构造行）。
- `ai-python/tests/test_http_trust_env.py`。
- 报告：`doc/电子规划/ag/report/R-04-报告.md`。
- **不改**：`kwey_tools.py`、`mcp/http.py`、`web_tools.py` 的抓取语义、`config.py`、`orchestrator.py`、Java/前端/契约/DB。

## 5. 已知陷阱

1. `trust_env=False` 会同时忽略 `HTTP_PROXY/HTTPS_PROXY/ALL_PROXY`；本机服务不需要代理，这是目的，但要在注释写清"不是 bug"。
2. 不要给 `web_scrape` 也关代理：公网抓取在企业代理环境下会直接失败。
3. `NO_PROXY=::1` 在部分 httpx 版本会在解析阶段抛 `InvalidURL`；测试要构造"构造客户端"而不是真请求，避免网络依赖。
4. 不要把 `trust_env=False` 写成全局默认（例如 monkeypatch 模块）；只改指定客户端。
5. `asr.py` 同一文件可能既有本地又有云端分支；按 provider 分支，不要一刀切。
6. TTS 的 Breeze 通道是 `127.0.0.1:8080`，必须 False；云端 TTS 供应商不要误改。
7. 测试里改环境变量后要恢复（monkeypatch 自动恢复），避免污染其它测试。
8. 不读取/打印 `.env` 值；测试只用假环境变量。

## 6. 验收（V-1..V-4）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 内部客户端在恶意 `NO_PROXY` 下可构造 | `pytest tests/test_http_trust_env.py` |
| V-2 | `grep` 清单中内部客户端全部 `trust_env=False`/内部工厂；公网保留并注释 | grep 输出 |
| V-3 | 既有回调/TTS/团队/唤醒单测全绿（不依赖网络） | 定向 pytest |
| V-4 | 一次真任务在异常 `NO_PROXY` 下回调正常（主控执行） | 服务日志/DB |

## 7. 测试与停手

- 定向：`pytest tests/test_http_trust_env.py tests/test_java_callback.py tests/test_ag_mcp_transports.py`；不启动服务。
- **停手**：需要改公网抓取代理策略、需要新配置项、需要改 Java 内部地址、测试必须真连外网/Java。
- 报告含：客户端分类表、grep 原始输出、测试输出、未实测项。