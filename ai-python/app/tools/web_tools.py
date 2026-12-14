"""本文件用途
------------
P1 Web 类工具执行层：``web_search``（D37：百炼 ``enable_search``）与
``web_scrape``（D37：httpx 直抓 + 轻量 HTML 解析）。

依据契约
--------
- ``doc/电子规划/p1/P1落地设计.md`` §4.5（web_search）/ §4.6（web_scrape）/ §4.7（出站校验）
- ``doc/架构决策记录.md`` D37（web_search 用百炼 enable_search、web_scrape 用 httpx 直抓）
- ``doc/电子规划/p1/gate0-报告/G0-5-报告.md`` §三：``enable_search`` 必须与 ``search_options``
  同置于 ``extra_body``（把 ``enable_source`` 放顶层无效）。
- **不改** ``app/core/llm.py``（受保护文件）：经 ``build_chat_model(role, **overrides)``
  传入 ``model_kwargs`` 覆盖即可注入 ``enable_search``。

关键约定
--------
- ``results`` 可能为空（百炼返回的是模型汇总文本），**不得伪造链接列表**。
- ``web_scrape`` 每次重定向都重新执行出站校验（逐跳校验，见 §4.7）。
- 上游失败抛 ``UpstreamError``(50001 / 502)。
"""

from __future__ import annotations

import logging
import time
from html.parser import HTMLParser
from typing import Any, Optional, Protocol, runtime_checkable
from urllib.parse import urljoin, urlsplit

import httpx
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.network_retry import ainvoke_with_retry
from app.safety.net_guard import assert_outbound_allowed, assert_outbound_allowed_pinned
from app.schemas.common import ApiError, ErrorCode, UpstreamError
from app.tools.base import ToolResult, assert_tool_invokable, enforce_rate_limit

logger = logging.getLogger(__name__)

#: 重定向最多跟随跳数（每跳都重新做出站校验）
MAX_REDIRECTS = 5
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})

_USER_AGENT = "VerbotAI/1.0 (+P1 static scraper)"

#: 触发"需 JS 渲染"判定的短文本阈值
_RENDER_MIN_CHARS = 80


class SearchResult(BaseModel):
    """搜索结果的统一结构。``results`` 可能为空（不得伪造）。"""

    answer: str = ""
    results: list[dict[str, str]] = Field(default_factory=list)


@runtime_checkable
class SearchProvider(Protocol):
    """搜索提供方协议（D37）。P1 唯一实现为 ``BailianSearchProvider``。"""

    async def search(self, query: str, max_results: int) -> SearchResult:  # pragma: no cover - 协议声明
        ...


class BailianSearchProvider:
    """基于百炼 OpenAI 兼容接口 ``enable_search`` 的搜索实现（D37）。"""

    def __init__(self, model: Any = None) -> None:
        self._model = model

    def _build_model(self) -> Any:
        # 延迟导入：llm 为受保护文件，仅使用其公开工厂；不修改它。
        from app.core.llm import build_chat_model

        extra_body = {
            # G0-5 §三：enable_search 必须与 search_options 一起放进 extra_body
            "enable_search": True,
            "enable_thinking": False,
            "search_options": {"enable_source": True, "enable_citation": True},
        }
        return build_chat_model(
            "chat",
            temperature=0.3,
            model_kwargs={"extra_body": extra_body},
        )

    async def search(self, query: str, max_results: int) -> SearchResult:
        from langchain_core.messages import HumanMessage

        try:
            model = self._model or self._build_model()
            response = await ainvoke_with_retry(
                model, [HumanMessage(content=query)], operation_name="网页搜索"
            )
        except Exception as exc:  # noqa: BLE001 - 统一转成 UpstreamError，不回显堆栈
            logger.warning("百炼 web_search 调用失败：%s", type(exc).__name__)
            raise UpstreamError("网页搜索上游调用失败") from exc

        content = response.content
        answer = content if isinstance(content, str) else str(content)
        # 百炼返回模型汇总文本，不保证有结构化 results，故此处 results 置空（不伪造）
        return SearchResult(answer=answer, results=[])


class _TextExtractor(HTMLParser):
    """轻量正文/标题抽取（标准库，避免引入 selectolax 等新依赖）。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_title = False
        self._skip_depth = 0
        self._title_parts: list[str] = []
        self._text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag == "title":
            self._in_title = True
        if tag in ("script", "style", "noscript", "head"):
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self._in_title = False
        if tag in ("script", "style", "noscript", "head") and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._title_parts.append(data)
        elif self._skip_depth == 0:
            stripped = data.strip()
            if stripped:
                self._text_parts.append(stripped)

    @property
    def title(self) -> str:
        return "".join(self._title_parts).strip()

    @property
    def text(self) -> str:
        return "\n".join(self._text_parts)


def _decode_body(raw: bytes, content_type: str) -> str:
    charset = ""
    if "charset=" in content_type.lower():
        charset = content_type.lower().split("charset=", 1)[1].split(";", 1)[0].strip()
    for encoding in filter(None, [charset, "utf-8", "gb18030"]):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def parse_html(html: str) -> tuple[str, str]:
    """返回 (title, visible_text)。"""
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    return parser.title, parser.text


async def web_search(
    query: str,
    max_results: int = 5,
    *,
    provider: Optional[SearchProvider] = None,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """经百炼 ``enable_search`` 检索互联网信息，返回模型汇总文本。

    ``results`` 可能为空，**不得伪造链接列表**（P1落地设计 §4.5）。
    """
    start = time.perf_counter()
    assert_tool_invokable("web_search")
    enforce_rate_limit(agent_id)

    if not query or not query.strip():
        raise ApiError(ErrorCode.PARAM_INVALID, "查询词不能为空", http_status=400)

    active_provider = provider or BailianSearchProvider()
    result = await active_provider.search(query, max_results)

    data: dict[str, Any] = {"answer": result.answer}
    if result.results:
        data["results"] = result.results
    return ToolResult(
        tool="web_search",
        ok=True,
        data=data,
        message="搜索完成",
        elapsed_ms=int((time.perf_counter() - start) * 1000),
    )


async def web_scrape(
    url: str,
    extract_text: bool = True,
    *,
    agent_id: Optional[int] = None,
) -> ToolResult:
    """抓取指定 URL 的静态内容，抽取标题与正文文本。

    - 先过出站校验；重定向**每一跳都重新校验**（P1落地设计 §4.7）。
    - 响应体上限 ``web_scrape_max_response_mb``，超限置 ``truncated=True``。
    - 需 JS 渲染的页面返回明确的"需渲染"提示，不返回空白正文。
    """
    start = time.perf_counter()
    assert_tool_invokable("web_scrape")
    enforce_rate_limit(agent_id)

    scheme = (urlsplit(url).scheme or "").lower()
    if scheme not in ("http", "https"):
        return ToolResult(
            tool="web_scrape",
            ok=False,
            message=f"不支持的协议（{scheme or '空'}）：P1 仅支持 http/https",
            elapsed_ms=int((time.perf_counter() - start) * 1000),
        )

    timeout = httpx.Timeout(
        connect=settings.web_scrape_timeout_connect,
        read=settings.web_scrape_timeout_read,
        write=settings.web_scrape_timeout_read,
        pool=settings.web_scrape_timeout_connect,
    )
    max_bytes = settings.web_scrape_max_response_mb * 1024 * 1024

    current = url
    status_code = 0
    content_type = ""
    raw = b""
    byte_size = 0
    truncated = False

    try:
        # R-04 硬边界：web_scrape 是**公网抓取**，保持 httpx 默认 trust_env=True，
        # 允许宿主 HTTP(S)_PROXY/NO_PROXY（企业代理环境下关闭代理会直接失败）。
        # 不要改成 app.core.http.internal_async_client；内部通道才需要 trust_env=False。
        async with httpx.AsyncClient(follow_redirects=False, timeout=timeout) as client:
            redirects = 0
            while True:
                # 每一跳（含初始与每次重定向）都重新做出站校验。
                # P2/T25（TOCTOU 缓解）：校验同时给出「钉住」信息 —— 无出站代理时
                # 用**已校验的 IP 直连**并显式设 Host 头（+ TLS SNI），使「校验用的解析结果」
                # 与「实际连接用的解析结果」一致，消除二次解析窗口；
                # 检测到代理时 pinned=False，回退为普通请求（经代理时 IP 直连不成立）。
                target = assert_outbound_allowed_pinned(current)
                request_headers: dict[str, str] = {"User-Agent": _USER_AGENT}
                stream_kwargs: dict[str, Any] = {}
                if target.pinned:
                    request_headers["Host"] = target.host_header
                    stream_kwargs["extensions"] = {"sni_hostname": target.sni_hostname}
                async with client.stream(
                    "GET", target.pinned_url, headers=request_headers, **stream_kwargs
                ) as response:
                    if response.status_code in _REDIRECT_CODES:
                        location = response.headers.get("location")
                        redirects += 1
                        if not location or redirects > MAX_REDIRECTS:
                            return ToolResult(
                                tool="web_scrape",
                                ok=False,
                                message="重定向次数过多或缺失 Location，已按安全策略拒绝跟随",
                                elapsed_ms=int((time.perf_counter() - start) * 1000),
                            )
                        current = urljoin(current, location)
                        continue

                    status_code = response.status_code
                    content_type = response.headers.get("content-type", "")
                    chunks: list[bytes] = []
                    async for chunk in response.aiter_bytes():
                        remaining = max_bytes - byte_size
                        if len(chunk) > remaining:
                            chunks.append(chunk[: max(0, remaining)])
                            byte_size += max(0, remaining)
                            truncated = True
                            break
                        chunks.append(chunk)
                        byte_size += len(chunk)
                    raw = b"".join(chunks)
                    break
    except httpx.HTTPError as exc:
        logger.warning("web_scrape 出站请求失败：%s", type(exc).__name__)
        raise UpstreamError("网页抓取出站请求失败") from exc

    body_text = _decode_body(raw, content_type)
    if extract_text:
        title, text = parse_html(body_text)
    else:
        title, text = "", body_text

    message = f"抓取完成，HTTP {status_code}"
    if truncated:
        message = f"响应体超过 {settings.web_scrape_max_response_mb}MB 上限，已截断；{message}"

    needs_render = (
        extract_text
        and len(text.strip()) < _RENDER_MIN_CHARS
        and "<script" in body_text.lower()
    )
    if needs_render:
        return ToolResult(
            tool="web_scrape",
            ok=False,
            data={
                "url": current,
                "status_code": status_code,
                "title": title,
                "text": text,
                "content_type": content_type,
                "byte_size": byte_size,
            },
            message="页面疑似需 JS 渲染：P1 仅静态抓取，渲染型抓取 P2 支持",
            truncated=truncated,
            elapsed_ms=int((time.perf_counter() - start) * 1000),
        )

    return ToolResult(
        tool="web_scrape",
        ok=True,
        data={
            "url": current,
            "status_code": status_code,
            "title": title,
            "text": text,
            "content_type": content_type,
            "byte_size": byte_size,
        },
        message=message,
        truncated=truncated,
        elapsed_ms=int((time.perf_counter() - start) * 1000),
    )


__all__ = [
    "MAX_REDIRECTS",
    "BailianSearchProvider",
    "SearchProvider",
    "SearchResult",
    "parse_html",
    "web_scrape",
    "web_search",
]