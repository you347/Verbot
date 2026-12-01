"""H3-02 恢复 E2E 专用入口：真实 ``app.main:app`` + 确定性假 LLM。

只把「模型层」打桩：意图识别、计划生成、ReAct 汇总返回固定结果；
其余（FastAPI 路由、LangGraph 图/检查点、Redis 面包屑、Java 回调、恢复重挂）
全部走真实实现。用于 ``scripts/gate_h3_recovery_e2e.py``，不用于生产。

启动方式（由门禁脚本设置 PYTHONPATH 含 ai-python 与 scripts）::

    uvicorn h3_recovery_fake_llm:app --app-dir scripts
"""

from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage

from app.core import llm as llm_module

__all__ = ["app"]

_PLAN_JSON = '[{"order":1,"description":"根据用户请求给出结论","tool":"none"}]'
_FINAL_TEXT = "已按计划完成：这是 H3 恢复 E2E 的确定性答复。"


def _message_text(messages: Any) -> str:
    parts: list[str] = []
    for message in messages or ():
        content = getattr(message, "content", "")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for item in content:
                if isinstance(item, dict):
                    parts.append(str(item.get("text", "")))
                else:
                    parts.append(str(item))
    return "\n".join(parts)


class _StructuredInvoker:
    """``with_structured_output`` 的确定性实现（意图识别用）。"""

    def __init__(self, schema: Any) -> None:
        self._schema = schema

    async def ainvoke(self, messages: Any) -> dict[str, Any]:
        parsed = self._schema(
            command_mode="plan",
            intent="complex_task",
            confidence=0.95,
            suggested_skills=[],
            reasoning="deterministic fake llm",
        )
        return {"parsed": parsed, "raw": AIMessage(content=parsed.model_dump_json())}


class _FakeChatModel:
    """最小的 ChatModel 形状：bind_tools / with_structured_output / ainvoke。"""

    def bind_tools(self, schemas: Any, **kwargs: Any) -> "_FakeChatModel":
        return self

    def bind(self, **kwargs: Any) -> "_FakeChatModel":
        return self

    def with_structured_output(self, schema: Any, **kwargs: Any) -> _StructuredInvoker:
        return _StructuredInvoker(schema)

    async def ainvoke(self, messages: Any) -> AIMessage:
        text = _message_text(messages)
        if "【输出格式】" in text or "只输出一个 JSON 数组" in text:
            return AIMessage(content=_PLAN_JSON)
        return AIMessage(content=_FINAL_TEXT)


def _fake_build_chat_model(role: str = "chat", *, temperature: float = 0.7,
                           **overrides: Any) -> _FakeChatModel:
    return _FakeChatModel()


llm_module.build_chat_model = _fake_build_chat_model  # type: ignore[assignment]
try:  # 清掉进程内可能已构建的真实客户端（正常启动时尚为空）
    llm_module._cached_model.cache_clear()  # type: ignore[attr-defined]
except Exception:  # noqa: BLE001 - 清缓存失败不影响打桩
    pass

# 打桩之后再导入真实 ASGI app，确保应用启动期也不会构造真实模型客户端。
from app.main import app  # noqa: E402,F401 - uvicorn 需要的 ASGI app