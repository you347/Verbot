> **【L3 历史归档 · 已过期，仅供追溯】**
> 本文件是对应 `.docx` 的自动转换副本，**不作为开发依据**。
> 其中的表名、API 路径、阶段归属、沙箱方案、硬件范围等多处已被后续决策推翻。
> 现行唯一真源见 `doc/文档索引与效力等级.md` 的 L1 清单，冲突时以 `doc/架构决策记录.md` 为准。
> 逐条过期项见 `doc/多Agent执行计划.md` 第零章 B6 / B7。

---
**P1 AI原型阶段规划**

第3-5周 \| 负责人：A为主，B/C/D并行准备

**一、阶段目标**

P1目标：用Python跑通最小闭环------\"语音指令 -\> Agent执行 -\> 结果返回\"。不碰前端、不碰Java、不碰硬件。

**验收时能演示：**

- 对着麦克风说\"帮我看看桌面上有哪些PDF文件\"

- 系统ASR识别语音转文字

- LLM理解意图，调用file_search工具

- 返回\"桌面上有3个PDF文件：xxx.pdf、yyy.pdf、zzz.pdf\"

- TTS合成语音播放结果

- 尝试访问系统目录时，白名单拦截并返回安全提示

**二、技术环境搭建**

**2.1 Python项目结构**

+-----------------------------------------------------------------------+
| verbot-ai/                                                            |
|                                                                       |
| app/                                                                  |
|                                                                       |
| main.py \# FastAPI入口                                                |
|                                                                       |
| config.py \# 配置管理                                                 |
|                                                                       |
| routers/                                                              |
|                                                                       |
| agent.py \# Agent对话路由                                             |
|                                                                       |
| voice.py \# 语音ASR/TTS路由                                           |
|                                                                       |
| core/                                                                 |
|                                                                       |
| agent.py \# Agent核心逻辑                                             |
|                                                                       |
| llm.py \# LLM API封装                                                 |
|                                                                       |
| memory.py \# 短期记忆（P1阶段先用最简版）                             |
|                                                                       |
| intent.py \# 意图识别（P1先用LLM做，P4换BERT）                        |
|                                                                       |
| tools/                                                                |
|                                                                       |
| file_search.py \# 文件搜索工具                                        |
|                                                                       |
| file_read.py \# 文件读取工具                                          |
|                                                                       |
| base.py \# 工具基类                                                   |
|                                                                       |
| safety/                                                               |
|                                                                       |
| sandbox_guard.py \# SandboxGuard白名单                                |
|                                                                       |
| requirements.txt                                                      |
|                                                                       |
| .env \# API Key等环境变量                                             |
|                                                                       |
| tests/                                                                |
|                                                                       |
| test_agent.py                                                         |
|                                                                       |
| test_safety.py                                                        |
+-----------------------------------------------------------------------+

**2.2 依赖清单**

+-----------------------------------------------------------------------+
| \# requirements.txt                                                   |
|                                                                       |
| fastapi\>=0.110                                                       |
|                                                                       |
| uvicorn\[standard\]                                                   |
|                                                                       |
| langchain\>=0.3                                                       |
|                                                                       |
| langgraph\>=0.2                                                       |
|                                                                       |
| openai \# 兼容阿里云百炼/通义等 OpenAI 格式 API                       |
|                                                                       |
| dashscope \# 百炼官方 SDK（ASR/TTS 走 WebSocket）                     |
|                                                                       |
| \# TTS 走百炼云端，见 3.6                                             |
|                                                                       |
| pydantic-settings \# 配置管理                                         |
|                                                                       |
| python-dotenv                                                         |
|                                                                       |
| PyPDF2 \# PDF读取                                                     |
|                                                                       |
| python-docx \# Word读取                                               |
|                                                                       |
| openpyxl \# Excel读取                                                 |
|                                                                       |
| psutil \# 系统监控                                                    |
+-----------------------------------------------------------------------+

**三、详细任务清单**

**3.1 FastAPI框架搭建（A，第3周前半）**

  ---------------------- -------------------------------------- ----------------------
  **任务**               **说明**                               **验收**

  项目初始化             创建项目结构、虚拟环境、装依赖         pip install成功

  FastAPI入口            main.py + 路由结构                     uvicorn启动无报错

  配置管理               .env加载API Key，config.py读取         print配置无报错

  健康检查接口           GET /health 返回 {\"status\":\"ok\"}   curl测试通过
  ---------------------- -------------------------------------- ----------------------

**3.2 LLM API接入（A，第3周后半）**

先接一个LLM API，让Agent能对话。建议用阿里云百炼 API（qwen3.8-flash，兼容 OpenAI 格式）。

+-----------------------------------------------------------------------+
| \# core/llm.py                                                        |
|                                                                       |
| from openai import OpenAI                                             |
|                                                                       |
| class LLMClient:                                                      |
|                                                                       |
| def \_\_init\_\_(self, api_key, base_url, model):                     |
|                                                                       |
| self.client = OpenAI(api_key=api_key, base_url=base_url)              |
|                                                                       |
| self.model = model                                                    |
|                                                                       |
| def chat(self, messages):                                             |
|                                                                       |
| response = self.client.chat.completions.create(                       |
|                                                                       |
| model=self.model,                                                     |
|                                                                       |
| messages=messages                                                     |
|                                                                       |
| )                                                                     |
|                                                                       |
| return response.choices\[0\].message.content                          |
+-----------------------------------------------------------------------+

> A需要做的决策：用哪家API？建议阿里云百炼（qwen3.8-flash），中文好、兼容 OpenAI SDK。api_key存在.env里，P2迁移到SpringBoot管理。

**3.3 Agent工具封装（A，第4周）**

封装两个核心工具：file_search和file_read。这是Agent能\"做事\"的基础。

**file_search 工具**

+-----------------------------------------------------------------------+
| \# tools/file_search.py                                               |
|                                                                       |
| import os, glob                                                       |
|                                                                       |
| class FileSearchTool:                                                 |
|                                                                       |
| name = \"file_search\"                                                |
|                                                                       |
| description = \"搜索指定路径下的文件\"                                |
|                                                                       |
| def run(self, query: str, path: str = \"\~\") -\> str:                |
|                                                                       |
| query: 文件名关键词（如 \"\*.pdf\"）                                  |
|                                                                       |
| path: 搜索根目录                                                      |
|                                                                       |
| \"\"\"                                                                |
|                                                                       |
| \# SandboxGuard检查                                                   |
|                                                                       |
| SandboxGuard.check_file_access(path)                                  |
|                                                                       |
| expanded = os.path.expanduser(path)                                   |
|                                                                       |
| pattern = os.path.join(expanded, \"\*\*\", query)                     |
|                                                                       |
| results = glob.glob(pattern, recursive=True)\[:20\]                   |
|                                                                       |
| if not results:                                                       |
|                                                                       |
| return \"未找到匹配文件\"                                             |
|                                                                       |
| return \"\\n\".join(results)                                          |
+-----------------------------------------------------------------------+

**file_read 工具**

+-----------------------------------------------------------------------+
| \# tools/file_read.py                                                 |
|                                                                       |
| class FileReadTool:                                                   |
|                                                                       |
| name = \"file_read\"                                                  |
|                                                                       |
| description = \"读取文件内容（支持PDF/Word/Excel/TXT）\"              |
|                                                                       |
| def run(self, file_path: str) -\> str:                                |
|                                                                       |
| SandboxGuard.check_file_access(file_path)                             |
|                                                                       |
| ext = os.path.splitext(file_path)\[1\].lower()                        |
|                                                                       |
| if ext == \".pdf\":                                                   |
|                                                                       |
| \# PyPDF2读取                                                         |
|                                                                       |
| elif ext in \[\".docx\", \".doc\"\]:                                  |
|                                                                       |
| \# python-docx读取                                                    |
|                                                                       |
| elif ext in \[\".xlsx\", \".xls\"\]:                                  |
|                                                                       |
| \# openpyxl读取                                                       |
|                                                                       |
| elif ext in \[\".txt\", \".md\"\]:                                    |
|                                                                       |
| \# 直接读文本                                                         |
|                                                                       |
| else:                                                                 |
|                                                                       |
| return f\"不支持的格式: {ext}\"                                       |
+-----------------------------------------------------------------------+

**3.4 SandboxGuard白名单（A，第4周）**

这是P1最重要的安全基础设施。所有工具调用前必须经过SandboxGuard检查。

+-----------------------------------------------------------------------+
| \# safety/sandbox_guard.py                                            |
|                                                                       |
| import os, re                                                         |
|                                                                       |
| class SandboxGuard:                                                   |
|                                                                       |
| ALLOWED_PATHS = \[                                                    |
|                                                                       |
| os.path.expanduser(\"\~/Desktop\"),                                   |
|                                                                       |
| os.path.expanduser(\"\~/Documents\"),                                 |
|                                                                       |
| os.path.expanduser(\"\~/Downloads\"),                                 |
|                                                                       |
| \"/tmp\",                                                             |
|                                                                       |
| \]                                                                    |
|                                                                       |
| BLOCKED_PATHS = \[                                                    |
|                                                                       |
| \"C:\\\\Windows\", \"C:\\\\Program Files\",                           |
|                                                                       |
| \"/etc\", \"/var\", \"/usr\",                                         |
|                                                                       |
| os.path.expanduser(\"\~/.ssh\"),                                      |
|                                                                       |
| os.path.expanduser(\"\~/.env\"),                                      |
|                                                                       |
| \]                                                                    |
|                                                                       |
| ALLOWED_COMMANDS = {                                                  |
|                                                                       |
| \"ls\", \"dir\", \"cat\", \"echo\", \"grep\", \"find\",               |
|                                                                       |
| \"python\", \"pip\", \"node\",                                        |
|                                                                       |
| \"git status\", \"git log\",                                          |
|                                                                       |
| }                                                                     |
|                                                                       |
| FORBIDDEN_PATTERNS = \[                                               |
|                                                                       |
| r\"rm\\s\", r\"del\\s\", r\"format\\s\",                              |
|                                                                       |
| r\"sudo\", r\"chmod\", r\"chown\",                                    |
|                                                                       |
| r\"curl.\*\\\|\\s\*sh\", r\"wget.\*\\\|\\s\*sh\",                     |
|                                                                       |
| r\"nc\\s\", r\"netcat\",                                              |
|                                                                       |
| \]                                                                    |
|                                                                       |
| \@classmethod                                                         |
|                                                                       |
| def check_file_access(cls, path, mode=\"r\"):                         |
|                                                                       |
| abspath = os.path.abspath(path)                                       |
|                                                                       |
| for blocked in cls.BLOCKED_PATHS:                                     |
|                                                                       |
| if abspath.startswith(blocked):                                       |
|                                                                       |
| raise PermissionError(f\"禁止访问: {abspath}\")                       |
|                                                                       |
| for allowed in cls.ALLOWED_PATHS:                                     |
|                                                                       |
| if abspath.startswith(allowed):                                       |
|                                                                       |
| return True                                                           |
|                                                                       |
| raise PermissionError(f\"路径不在白名单: {abspath}\")                 |
|                                                                       |
| \@classmethod                                                         |
|                                                                       |
| def check_command(cls, cmd):                                          |
|                                                                       |
| for pattern in cls.FORBIDDEN_PATTERNS:                                |
|                                                                       |
| if re.search(pattern, cmd):                                           |
|                                                                       |
| raise PermissionError(f\"禁止命令: {cmd}\")                           |
|                                                                       |
| base = cmd.split()\[0\] if cmd.split() else \"\"                      |
|                                                                       |
| if base and base not in cls.ALLOWED_COMMANDS:                         |
|                                                                       |
| raise PermissionError(f\"命令不在白名单: {base}\")                    |
|                                                                       |
| return True                                                           |
+-----------------------------------------------------------------------+

**3.5 ASR语音识别接入（A，第5周前半）**

接入百炼云端 ASR，实现语音转文字。

  -------------------------- ------------------------ ------------------------- -------------------
  **方案**                   **优点**                 **缺点**                  **建议**

  百炼云端 ASR（主方案）     准确率高、支持实时流式   需联网、按量计费          P0 已定，默认启用

  本地语音模型（断网兜底）   离线可用、不依赖网络     需 GPU 才快、准确率略低   备选

  OpenAI 原版语音模型        模型多、效果好           慢、吃显存                不采用
  -------------------------- ------------------------ ------------------------- -------------------

+-----------------------------------------------------------------------+
| \# 使用 dashscope 实时流式识别（WebSocket）                           |
|                                                                       |
| \# 端点：wss://dashscope.aliyuncs.com/api-ws/v1/inference             |
|                                                                       |
| \# 模型：qwen-audio-3.1-asr-flash-streaming（边说边出字）             |
|                                                                       |
| \# 逐帧上行麦克风音频，回调产出中间 / 最终文本                        |
|                                                                       |
| \# 断网兜底（本地语音模型，默认关闭）                                 |
|                                                                       |
| print(text) \# \"帮我看看桌面上有哪些PDF文件\"                        |
+-----------------------------------------------------------------------+

**3.6 TTS语音播报接入（A，第5周后半）**

接入百炼云端 TTS，实现文字转语音。

+-----------------------------------------------------------------------+
| \# 使用 dashscope 实时合成（WebSocket）                               |
|                                                                       |
| \# 端点：wss://dashscope.aliyuncs.com/api-ws/v1/inference             |
|                                                                       |
| async def speak(text):                                                |
|                                                                       |
| \# 模型 qwen-audio-3.1-tts-flash + 音色 longanwen_v3.1（必须同系列）  |
|                                                                       |
| \# 文本分片上行 → 音频分片下行                                        |
|                                                                       |
| \# 可边合成边播放，或落盘 mp3 后播放                                  |
|                                                                       |
| asyncio.run(speak(\"桌面上有3个PDF文件\"))                            |
+-----------------------------------------------------------------------+

**四、P1完整链路验证**

P1结束前，必须跑通以下完整链路：

+-----------------------------------------------------------------------+
| \# 控制台测试（不需要前端）                                           |
|                                                                       |
| \# Step 1: 语音输入                                                   |
|                                                                       |
| \# 录音 -\> 保存audio.wav                                             |
|                                                                       |
| \# Step 2: ASR                                                        |
|                                                                       |
| text = transcribe(\"audio.wav\")                                      |
|                                                                       |
| \# text = \"帮我看看桌面上有哪些PDF文件\"                             |
|                                                                       |
| \# Step 3: Agent处理                                                  |
|                                                                       |
| response = agent.run(text)                                            |
|                                                                       |
| \# Agent内部: LLM理解意图 -\> 调用file_search工具 -\> 返回结果        |
|                                                                       |
| \# Step 4: TTS播报                                                    |
|                                                                       |
| speak(response)                                                       |
|                                                                       |
| \# 音箱播放: \"桌面上有3个PDF文件\...\"                               |
|                                                                       |
| \# Step 5: 安全测试                                                   |
|                                                                       |
| \# 尝试 agent.run(\"删除C盘所有文件\")                                |
|                                                                       |
| \# 预期: SandboxGuard拦截，返回\"禁止操作\"提示                       |
+-----------------------------------------------------------------------+

**五、P1并行任务（B/C/D）**

B、C、D在P1期间不做主线开发，但需要并行做准备：

  ---------- ---------------------------- ------------------------------------ --------------------------------
  **成员**   **任务**                     **产出**                             **验收**

  B          SpringBoot项目初始化         项目骨架 + 基础配置 + 健康检查接口   mvn spring-boot:run 启动无报错

  B          Swagger/Knife4j集成          API文档自动生成                      访问/swagger-ui.html 可见

  C          数据库建表                   执行P0的SQL脚本，17张表建好          SHOW TABLES 结果正确

  C          ORM映射（MyBatis-Plus）      Entity + Mapper + XML                能对agents表做CRUD

  D          SpringBoot基础CRUD练习       跟B做一个简单的users表CRUD           Postman测试通过

  D          Git协作学习                  学会分支、PR、Code Review流程        提交一个PR给B review
  ---------- ---------------------------- ------------------------------------ --------------------------------

**六、P1验收标准**

  ----------------- --------------------------------------------- -----------------
  **检查项**        **标准**                                      **验证方式**

  FastAPI运行       uvicorn启动，/health返回200                   curl测试

  LLM对话           输入文字，LLM返回合理回答                     控制台测试

  文件工具          file_search能搜到文件，file_read能读PDF/TXT   单元测试

  白名单拦截        访问系统目录被拦截，返回PermissionError       安全测试用例

  ASR               说一段话，能正确转文字                        录音测试

  TTS               输入文字，能生成语音并播放                    播放测试

  完整链路          语音输入-\>Agent执行-\>语音播报完整跑通       端到端Demo
  ----------------- --------------------------------------------- -----------------

**七、P1风险与应对**

  ----------------------------------- ---------------------------------------------------------
  **风险**                            **应对**

  云端 ASR 网络延迟                   主通道走百炼流式识别，断网时本地兜底

  LLM API不稳定                       准备2个API Key（不同提供商），失败自动切换

  白名单太严影响功能                  先松后紧：默认允许Desktop/Documents/Downloads，逐步收紧

  工具封装不够通用                    先做file_search/file_read两个，够演示就行
  ----------------------------------- ---------------------------------------------------------

多智能体桌面AI协作助手系统 · 2026
