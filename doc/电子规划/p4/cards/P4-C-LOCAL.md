# P4-C · 本地 LLM + 本地 ASR 部署与切换（AG-OPS-LOCAL）

- 依据：`P4落地设计.md` §2.2 / §2.4；D40、D11；T45、T46
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 可写路径：`scripts/local-llm.ps1`（新增）、`scripts/local-asr.ps1`（新增）、
  `doc/电子规划/p4/本地模型部署.md`（新增）、`ai-python/.env.example`（仅追加本地模型段）、
  `doc/电子规划/p3/CosyVoice-部署说明.md`（**仅端口 8090→8093**）
- 禁止：`ai-python/app/core/llm.py` 兜底分支、`services/asr.py` 云端分支、`environment.yml`、
  `contracts/**`、`frontend/**`、`backend-java/**`、`database/**`
- 交付物：`doc/电子规划/p4/report/P4-C-报告.md`

## 动作

1. 端口表落定：本地 LLM **8090**、SenseVoice **8092**、CosyVoice **8093**；同步 CosyVoice 文档。
2. `scripts/local-llm.ps1`：模型检查/下载提示、llama.cpp server 启动、停止、状态、健康检查；
   模型先用 E4B Q4，26B MoE 只写说明不默认启用。
3. `scripts/local-asr.ps1`：独立环境提示、SenseVoice 服务启动/停止/状态；必须兼容
   `POST /v1/audio/transcriptions` 且 `model=sensevoice`。
4. `.env.example` 追加：`LOCAL_LLM_ENABLED / LOCAL_LLM_BASE_URL / LOCAL_LLM_MODEL`、
   `ASR_PROVIDER / LOCAL_ASR_BASE_URL`；默认关闭。
5. `本地模型部署.md`：模型下载、显存估算、独立环境、断网切换、回滚云端、常见错误。
6. 能实测则实测；资产/网络不可用 → 交付脚本与文档并在报告标注“未实测/原因”，不得用云端冒充本地。

## 验收

1. 脚本 `status` 能区分未启动/启动中/健康；重复 start 幂等。
2. `conda verbot` 的 `pip list` 允许存在 torch，但**仅限 `silero-vad` 引入**
   （`pip show torch` 的 `Required-by` 只能有 `silero-vad`），且不得出现 `funasr`；
   `pytest` 基线 790 不回退。（2026-10-31 口径调整，依据见 `report/P4-C-报告.md` §9.1）
3. 若资产可用：
   - 断网三用例（自我介绍 / 读本地文件总结 / 拒绝越界路径）均有合理回答；
   - `ASR_PROVIDER=local` 下语音页可识别；切回 `bailian_streaming` 不回归；
   - 记录首字延迟与显存占用。
4. 若资产不可用：如实上报阻塞点，不伪造数字。

## 上报

- 模型下载需外网且当前无网络、显存不足 10 秒首字、端口冲突无法解决 → 停，上报。
- 不得把 `funasr` 装进 `conda verbot`，也不得为本地 ASR 新增 torch 依赖
  （`silero-vad` 的既有依赖按 2026-10-31 口径豁免）；不得改云端 ASR/LLM 分支。
