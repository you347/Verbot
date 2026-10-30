# 任务卡 · T36 · TTS provider 可插拔 + CosyVoice 部署文档（AG-PY-TTS）

- 任务编号：P3-W2-F（对应 `P3落地设计.md` T36）
- 角色：**AG-PY-TTS**（只做 Python + 文档）
- 仓库根：`c:\Users\Lenovo\Desktop\Verbot`
- 解释器：`C:\Users\Lenovo\.conda\envs\verbot\python.exe`
- 可写路径：
  - `ai-python/app/services/tts.py`（可拆出 `ai-python/app/services/tts_providers.py`）
  - `ai-python/tests/**`（只加/改 TTS 相关测试）
  - `doc/电子规划/p3/CosyVoice-部署说明.md`（新增）
- 交付物：`doc/电子规划/p3/report/T36-报告.md`

## 一、现状（开工前复核）

| 事实 | 证据 |
| --- | --- |
| provider 逻辑耦合在单文件 | `services/tts.py#synthesize()` 直接用 `_synthesize_via_dashscope`，`settings.tts_provider` 只用于日志 |
| 配置只有 bailian / edge | `app/core/config.py` 的 `tts_provider: Literal["bailian","edge"]` |
| edge 分支已废弃 | ADR D19 定百炼；代码里没有独立 edge 实现 |
| 流式 TTS 不属本卡 | `StreamingTtsSession` 仍是 `NotImplementedYetError`（P2 范围） |
| 基线 | A 卡合并后全量 **726 passed, 3 skipped**（以实际开工前跑到的数为准，不得回退） |

## 二、输入

1. `doc/电子规划/p3/P3落地设计.md` T36、§1.4（不实现 CosyVoice）。
2. `doc/架构决策记录.md` D19（model/voice 同系列）、D40（不引入 torch）。
3. `contracts/openapi/python-voice.yaml`（`/voice/tts` 契约，本卡不改）。
4. `ai-python/tests/test_voice_tts.py`（现有行为基线）。

## 三、动作

1. 抽出 provider 接口（Protocol 或 ABC），至少覆盖：
   - `async synthesize(text, *, instruction, session_id) -> TtsResult`
   - `audio_format` / `sample_rate` 的取值来源
   - 上游错误 → 可读 `TtsUpstreamError` 的转换
2. 把现有百炼逻辑原样搬进 `BailianTtsProvider`：
   - `HttpSpeechSynthesizer` 调用、OSS `audio_url` 下载、超时、`InvalidParameter` 转换全部保持；
   - 输出字段（audio/format/sample_rate/session_id）与日志字段**零变化**。
3. `get_tts_provider()` 工厂按 `settings.tts_provider` 选择：
   - `bailian` → 百炼实现；
   - `edge` → 按代码事实处理：当前没有独立实现，保持现状（可映射到百炼）并在报告写明；
     不得新增假的 edge 实现；
   - 未知值 → 抛可读 `ApiError`（不静默回退）。
4. `services/tts.synthesize()` 改为委托 `get_tts_provider()`；调用方（router）不改。
5. 新增 `doc/电子规划/p3/CosyVoice-部署说明.md`：
   - 模型下载与放置、独立环境（允许 torch）、端口建议（避开 8000/8082/5175/3307/6380/8002/8080/5173/8001）、
     RTX 3080 Laptop 16G 显存估算、启动命令、与主服务的边界；
   - 明确写「P3 只留接口与部署文档，**不实现调用**」。
6. 测试：
   - 现有 `tests/test_voice_tts.py` 不改断言、全绿；
   - 新增 `tests/test_tts_provider.py`：工厂选择、未知 provider 报错、用两个假 provider 证明
     换 provider 不需要改 `synthesize()` 调用方、百炼结果字段不变；
   - 断言 `ai-python/app` 不导入 torch / cosyvoice。

## 四、禁止

- 不实现 CosyVoice 调用、不下载模型、不在主环境引入 torch。
- 不做流式 TTS（`StreamingTtsSession` 保持未实现）。
- 不改 `contracts/**`、`frontend/**`、`backend-java/**`、`database/**`。
- 不改 `/voice/tts` 的请求/响应字段与错误码。
- 不碰 memory / state / orchestrator / wake.py（其它卡的领地）。
- 不伪造音频、不返回静音占位。

## 五、验收（贴原始输出）

```powershell
cd ai-python
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m pytest -q
& 'C:\Users\Lenovo\.conda\envs\verbot\python.exe' -m pytest -q tests/test_voice_tts.py tests/test_tts_provider.py
```

- 全量：**726 + 新增全绿，skipped 仍为 3**（以开工前实测基线为准，不回退）。
- 新增用例覆盖 §3.6 的四点。
- 可选真机：用 demo JWT 调 `POST /api/v1/voice/tts`（文本 ≤ 20 字），确认 `audio_base64` 非空、
  `audio_format/sample_rate` 与配置一致；若因额度不跑，在报告写明「未跑，原因」。
- `Select-String -Path ai-python/app/**/*.py -Pattern 'torch|cosyvoice'` 无命中（除文档）。

## 六、风险

| 风险 | 说明 |
| --- | --- |
| 抽象过度 | 只有两个实现时不要造多层工厂；接口 3 个方法以内 |
| edge 语义 | 当前代码实际总是走百炼；改动时保持事实，不新增/删除用户可见行为 |
| 真机额度 | 百炼 TTS 调用会计费，真机用例可选，单测用假 provider 覆盖 |
