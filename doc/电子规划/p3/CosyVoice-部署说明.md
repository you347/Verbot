# CosyVoice 本地语音通道 · 部署说明（P3 / T36）

> 效力：**操作说明**，不是契约。接口字段仍以 `contracts/openapi/python-voice.yaml` 为准，
> 决策以 `doc/电子规划/p3/P3落地设计.md` §1.4 与 `doc/架构决策记录.md` D19 / D40 为准。
>
> **本阶段边界**：P3 只做 provider 抽象（`ai-python/app/services/tts_providers.py`）与本部署文档，
> **不实现 CosyVoice 调用、不下载模型、不在主环境安装 torch**。本文所有步骤都是未来独立服务的前置准备，
> 不得并进 `ai-python` 的 `environment.yml`。

## 1. 为什么是独立服务

| 约束 | 说明 |
| --- | --- |
| D40 | 主服务（`ai-python`）不得引入 `torch` / `funasr`；已有测试 `tests/test_tts_provider.py::test_app_package_never_imports_torch_or_cosyvoice` 锁定 |
| D19 | 云端通道（百炼）是默认路径，CosyVoice 只作为可选的本地通道 |
| 硬件 | 开发机 RTX 3080 Laptop 16G，可在独立进程里跑 0.5B 模型，但不适合和主服务同进程 |
| 契约 | `/voice/tts` 仍是「整段文本 → 整段音频」；流式改造不属 P3 |

因此形态是：**独立进程 + 独立 Python 环境 + 本机 HTTP 接口**，主服务未来通过一个
`TtsProvider` 实现调用它，而不是 `import cosyvoice`。

## 2. 目录与模型

建议统一放在仓库之外，避免被 git 跟踪：

```
D:\models\CosyVoice2-0.5B\          # 模型权重（ModelScope 下载）
D:\services\CosyVoice\             # 官方代码仓库克隆（含 third_party/Matcha-TTS）
```

下载（任选其一）：

```powershell
# 方式 A：ModelScope CLI
pip install modelscope
modelscope download --model iic/CosyVoice2-0.5B --local_dir D:\models\CosyVoice2-0.5B

# 方式 B：git + lfs
git clone https://github.com/FunAudioLLM/CosyVoice.git D:\services\CosyVoice
cd D:\services\CosyVoice
git submodule update --init --recursive
```

模型选型：`CosyVoice2-0.5B`（0.5B 参数，中文效果与显存占用平衡最好；`CosyVoice-300M` 更省显存但音质略弱）。

## 3. 独立环境

**不要**装进 `C:\Users\Lenovo\.conda\envs\verbot`。新建环境：

```powershell
conda create -n cosyvoice python=3.10 -y
conda activate cosyvoice
# CUDA 12.1 轮子（RTX 3080 Laptop 对应驱动需 >= 530）
pip install torch==2.3.1 torchaudio==2.3.1 --index-url https://download.pytorch.org/whl/cu121
pip install -r D:\services\CosyVoice\requirements.txt
```

Windows 注意：

- 官方仓库主要在 Linux 验证；`pynini` / `WeTextProcessing` 在 Windows 上编译常失败。
  若卡住，优先用 **WSL2**（同一台机器，GPU 直通可用），把本服务跑在 WSL 里、端口映射到 Windows 宿主。
- `Matcha-TTS` 是 git submodule，克隆后必须 `git submodule update --init --recursive`，否则 flow 模块导入失败。

## 4. 端口与显存

| 项 | 建议值 | 说明 |
| --- | --- | --- |
| 服务端口 | **8093** | 避开已占用：8000（FastAPI）、8082（Java）、5175（Vue）、3307（MySQL）、6380（Redis）、8002（RedisInsight）、8080 / 8001 / 5173；**8090 归本地 LLM、8092 归本地 ASR（P4 端口表）** |
| WebUI 端口（可选） | 8091 | 仅在调试时临时打开，用完关闭 |
| 监听地址 | `127.0.0.1` | 只给本机主服务调用，不对外暴露 |

显存估算（RTX 3080 Laptop 16G，FP16）：

| 组成 | 估算 |
| --- | --- |
| CosyVoice2-0.5B 权重 | ~1.0–1.5 GB |
| flow / hift 声码器与激活 | ~2.5–4 GB |
| 推理峰值（含 KV cache、批量 1） | **约 4–6 GB** |
| 16G 卡余量 | 可同时保留桌面与浏览器；不建议再并行跑第二个 TTS 实例 |

以上为量级估算，**未在本机实测**（P3 不部署）。首跑后用
`nvidia-smi --query-gpu=memory.used --format=csv` 校准，并写回本表。

## 5. 启动方式（未来独立服务）

官方仓库自带两种入口，按需选择：

```powershell
# 1) WebUI（仅调试，8091）
conda run -n cosyvoice python D:\services\CosyVoice\webui.py `
  --port 8091 --model_dir D:\models\CosyVoice2-0.5B

# 2) FastAPI / gRPC 服务（长期形态，8093）
#    官方 runtime 示例在 D:\services\CosyVoice\runtime\python\
#    启动后只监听 127.0.0.1:8093
```

健康检查约定（未来实现时遵守）：

- `GET /health` → `{"status": "ok", "model": "CosyVoice2-0.5B", "sample_rate": 24000}`
- 合成接口返回 **wav 字节 + sample_rate=24000**；失败返回非 200，**不得返回静音占位**。

## 6. 与主服务的边界（未来接入方式）

P3 已把通道抽象为 `TtsProvider`（`synthesize` / `audio_format` / `sample_rate`）。未来接入只需：

1. 新增 `CosyVoiceTtsProvider`（放在独立模块，**不 import torch/cosyvoice**，只 `httpx` 调 `127.0.0.1:8093`）；
2. 在 `get_tts_provider()` 里增加一个分支与 `tts_provider` 配置枚举值；
3. `services/tts.synthesize()` 与 `routers/voice.py` **零改动**；
4. 契约不改：仍返回整段 `audio_base64`；若要做流式，另开 P4 契约（`StreamingTtsSession` 目前是 P2 占位）。

接入前必须满足：

- [ ] 8093 未监听时主服务回退百炼，且日志可区分（不静默）
- [ ] 本地通道失败 → `TtsUpstreamError`（code 50001 / HTTP 502），不返回空音频
- [ ] 主环境 `pytest tests/test_tts_provider.py` 仍全绿（无 torch 导入）
- [ ] 单条 ≤ 20 字真机合成，`audio_format=wav`、`sample_rate=24000` 与配置一致

## 7. 已知风险

| 风险 | 说明 |
| --- | --- |
| Windows 编译依赖 | `pynini` / `WeTextProcessing` 在原生 Windows 易失败，优先 WSL2 |
| 首包延迟 | 0.5B 非流式整段合成在 3080 Laptop 上预计 1–3 秒/句（未实测），不适合长文本 |
| 显存竞争 | 与本地 LLM、Stable Diffusion 同跑会 OOM；本服务建议独占 |
| 版本漂移 | CosyVoice2 与 CosyVoice1 的模型目录/接口不同，升级时同步改本文件 |
| 许可 | 模型权重许可以 ModelScope 页面为准，商用前需复核 |
