"""services 包：外部依赖与跨服务调用的封装层。

子模块
------
- ``asr``           语音识别（dashscope 实时流式 WebSocket；TODO(P1)）+ faster-whisper 断网兜底
- ``tts``           语音合成（dashscope 实时合成 WebSocket；TODO(P1)）
- ``java_callback`` Python → Java 回调客户端（``/api/v1/callback/**``，X-Internal-Key）
- ``embedding``     统一嵌入入口（百炼 OpenAI 兼容端点，P3 / T29）
- ``vector_store``  ChromaDB 向量库封装（本地持久化目录，P3 记忆系统）

约定
----
1. 重量级第三方依赖（dashscope / chromadb / httpx 等）一律在**函数内部**导入，
   保证 ``import app.main`` 在未安装这些包时也能完成，便于骨架期与单元测试。
2. 未实现能力抛 ``app.schemas.common.NotImplementedYetError`` 并标注 TODO(Pn)，
   禁止返回伪造结果（doc/多Agent执行计划.md §1.4 第 1 条）。
"""

from __future__ import annotations

__all__ = ["asr", "embedding", "java_callback", "tts", "vector_store"]