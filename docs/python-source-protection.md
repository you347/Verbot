# Python 源码保护评估（2026-12-21）

> 背景：便携包当前只保留 `.pyc` 并删除 `.py`（`scripts/pack-portable.ps1`）。`.pyc` 只能防普通查看，专业工具仍可反编译/反汇编，产品取舍项要求评估是否加强。

## 1. 现状

- `pack-portable.ps1` 使用 staging 自带 Python 执行 `compileall -b`，随后删除 `.py` 与 `__pycache__`。
- 便携启动器以 `runtime\python\python.exe -m uvicorn app.main:app` 启动；源码/字节码位于 `ai-python\app`。
- 保护目标仅是提高普通用户阅读/复制源码的门槛；**不能**把本地分发视为秘密保管——任何能在同一用户下运行的程序都能逆向或直接调用本地 API。

## 2. 可选方案对比

| 方案 | 保护强度 | 构建成本/风险 | 结论 |
|---|---|---|---|
| 现状 `.pyc` | 低（防打开编辑器查看） | 极低、稳定 | 保留为默认回退 |
| Cython 编译为 `.pyd` | 中（C 扩展 + 字节码，可反编译但门槛更高） | 需要 MSVC + 逐模块改造（动态导入/数据文件/包结构）；`Cython` 当前环境未安装 | 不优先 |
| Nuitka 编译（`--standalone`/`--onefile` 或 `--module`） | 中高（C 编译产物，无 `.pyc` 直接可读） | 本机已安装 Nuitka 4.4.3，但整包（FastAPI + LangGraph + ChromaDB + DashScope 等）存在大量动态导入/数据文件/隐藏依赖，需专门打包实验与长时间构建；体积显著增大，排障/升级成本高 | 作为可选强化路径做后续 spike |
| PyInstaller | 中（打包为 exe + 归档字节码） | 本机已安装；同样需要处理隐藏导入/数据资产（tokenizer、skills 等），且启动器需改为直接启动打包 exe | 与 Nuitka 二选一评估 |
| 启动器/HTTP 鉴权边界 | ——（不是混淆，而是缩小攻击面） | 已有：仅 127.0.0.1 + 用户登录 + 内部密钥分域 + 敏感文件兜底 | 继续保留 |

## 3. 建议路线

1. **默认保持 `.pyc`**：便携单机、低维护成本；在 README/报告中明确「仅防普通查看，不是安全边界」。
2. **新增独立构建实验（不替换默认打包）**：在 `scripts/` 增加 Nuitka/PyInstaller 可选脚本前，先用 `py -3.14 -m nuitka --standalone` 对 `uvicorn app.main:app` 做一次可行性验证，记录：
   - 启动/导入是否完整（uvicorn、langgraph、chromadb、dashscope、tokenizer 数据文件、skills 种子等）；
   - 包体大小、冷启动耗时、日志/崩溃上报路径；
   - 升级/回滚流程（打包 exe 与当前 `runtime\python` 启动二选一）。
3. **验收门槛**：只有在包体/启动延迟可接受、全量接口烟测（含真实模型）通过、且回滚到 `.pyc` 模式一键可用后，才把 Nuitka/PyInstaller 提升为便携发行默认；否则保留 `.pyc` 并登记为已接受风险。

## 4. 风险边界

- 任何本地 Python 保护都挡不住同用户进程的内存 dump/调试附加；不要把「源码隐藏」当作防止 API Key 泄漏、越权或抓包复用的替代品。
- 真正敏感的是运行时密钥（`JWT_SECRET`、`API_KEY_SECRET`、`VERBOT_INTERNAL_KEY_*`）：继续依赖安装时随机生成、仅本机用户可读的 `config.env` 与最小权限数据库账号。
