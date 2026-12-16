"""本文件用途
------------
工具（Skill）注册表：登记 Agent 可调用的工具、暴露查询接口，并在调用前统一过门禁。
另提供两个**纯函数**自检 helper（``expected_skill_codes`` / ``skill_binding_gaps``），
用于比对「registry 已注册工具」与 ``skills`` 表种子清单（R-13 / A2-09）。

依据契约
--------
- ``doc/安全沙箱设计.md`` §3.4（工具门禁，ADR D15）
  - P0/P1 禁用 ``shell_exec`` / ``code_exec``，调用即返回「P2 阶段开放」
- ``doc/多Agent执行计划.md`` §1.4 第 1 条（ADR D36）：骨架用 TODO 标注，不写假实现/假数据
- ``contracts/ws/events.md`` §5.2 / §5.5：``tool_used`` / ``steps[].tool`` 使用工具名
  （契约示例出现 ``file_search`` / ``file_read`` / ``code_exec``）
- ``database/seed.sql``：``skills`` 表种子数据（``skill_code`` 与 ``phase`` 字段）
- ``contracts/openapi/java-api.yaml``：``GET /api/v1/skills``（Skills 页面只读展示）

主要责任模块
------------
tools 层；由 ``app/core/orchestrator.py`` 在规划与执行步骤时查询，
调用前必须经 ``app/safety/sandbox_guard.py`` 门禁。

说明
----
本注册表登记的是**执行层工具**（可被 Agent 真正调用的原子能力），
与 ``skills`` 表里的**业务技能**（如 ``frontend_design``，见 seed.sql）是不同粒度：
业务技能通常由多个执行层工具组合而成。

TODO(P1)：执行层工具的最终清单需与 ``database/seed.sql`` 的 skills 种子、
          Skills 页面（只读展示）以及计划生成的工具命名对齐后冻结；
          当前清单仅覆盖契约中已出现或安全基线明确点名的工具。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from app.safety.sandbox_guard import guard_tool_call, is_tool_blocked
from app.tools.base import ToolResult
from app.tools.daymind_tools import (
    daymind_check_habit,
    daymind_create_habit,
    daymind_create_task,
    daymind_delete_task,
    daymind_due_reminders,
    daymind_query_schedule,
    daymind_update_task,
)
from app.tools.exec_tools import code_exec, shell_exec
from app.tools.file_tools import file_read, file_search, file_write
from app.tools.code_tools import apply_patch, code_search, file_edit, grep
from app.tools.browser_tools import BROWSER_INPUT_SCHEMA, browser
from app.tools.interaction_tools import ask_user, todo
from app.tools.kwey_tools import (
    kwey_append,
    kwey_create,
    kwey_read,
    kwey_search,
    kwey_write,
)
from app.tools.office_tools import (
    OFFICE_DOCX_WRITE_INPUT_SCHEMA,
    OFFICE_READ_INPUT_SCHEMA,
    OFFICE_XLSX_WRITE_INPUT_SCHEMA,
    office_docx_write,
    office_read,
    office_xlsx_write,
)
from app.tools.system_tools import system_monitor
from app.tools.pet_tools import pet_emote, pet_move, pet_say
from app.tools.web_tools import web_scrape, web_search

logger = logging.getLogger(__name__)

ASK_USER_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "maxItems": 3,
            "description": "需要用户补充的问题（1-3 个）；每个问题可带选项与跳过默认值。",
            "items": {
                "type": "object",
                "properties": {
                    "slot": {"type": "string", "description": "稳定槽位名，如 target_os"},
                    "question": {"type": "string"},
                    "options": {"type": "array", "items": {"type": "string"}},
                    "defaultIfSkipped": {},
                },
                "required": ["question"],
            },
        },
        "question": {"type": "string", "description": "单问题快捷写法（questions 为空时使用）"},
        "context": {"type": "string", "description": "为什么要问（可选，给用户看的上下文）"},
    },
    "required": [],
}

TODO_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "action": {
            "type": "string",
            "enum": ["list", "write", "replace", "add", "update", "clear"],
            "description": "list/write/add/update/clear",
        },
        "items": {
            "type": "array",
            "description": "write/add 的待办项",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "content": {"type": "string"},
                    "status": {
                        "type": "string",
                        "enum": ["pending", "in_progress", "done", "blocked", "cancelled"],
                    },
                },
                "required": ["content"],
            },
        },
        "id": {"type": "string", "description": "update 的目标待办 id"},
        "status": {"type": "string", "description": "update 的新状态"},
        "content": {"type": "string", "description": "update 的新内容"},
    },
    "required": ["action"],
}


async def _ledger_result_read_handler(
    *,
    ledger_id: int,
    offset: int = 0,
    max_chars: int = 8000,
    workspace_path: Optional[str] = None,
    agent_id: Optional[int] = None,
    task_id: Optional[int] = None,
    run_id: Optional[str] = None,
    user_id: Optional[int] = None,
) -> ToolResult:
    """``tool_result_read`` 的注册用入口：只做签名适配，不改 Lane 语义。

    为什么需要这层：R-01 工具契约要求非 ``CONTEXT_FREE_TOOLS`` 的 handler 显式接收
    ``workspace_path``/``agent_id``（防签名漂移）。账本工具只需要注入的
    ``task_id/user_id/run_id``，因此在这里声明并忽略前两者，实际实现仍由
    ``app.tools.ledger_tools.tool_result_read`` 负责（只调用，不改语义）。
    """
    from app.tools.ledger_tools import DEFAULT_MAX_CHARS, tool_result_read  # noqa: WPS433

    return await tool_result_read(
        ledger_id=ledger_id,
        offset=offset,
        max_chars=max_chars or DEFAULT_MAX_CHARS,
        task_id=task_id,
        run_id=run_id,
        user_id=user_id,
    )


@dataclass(frozen=True)
class ToolSpec:
    """单个执行层工具的元数据 + 执行体绑定。"""

    code: str
    name: str
    description: str
    category: str
    phase: str
    #: 是否需要沙箱隔离执行（P2 起生效）
    requires_sandbox: bool = False
    #: 参数说明（{参数名: 说明}），供 LLM 工具调用 schema 生成
    parameters: dict[str, str] = field(default_factory=dict)
    #: 执行函数绑定（P1 新增：把"只有元数据"变成"真能执行"）。
    #: 保持 Optional 且默认 None，不破坏既有 ToolSpec(...) 构造调用。
    handler: Optional[Callable[..., Awaitable[ToolResult]]] = None
    #: 原始 JSON Schema（WB-2b：MCP 工具的原生 inputSchema）。
    #: 内置工具保持 None（schema 仍由 orchestrator 的元数据表生成，行为零变化）。
    input_schema: Optional[dict[str, Any]] = None

    @property
    def enabled(self) -> bool:
        """当前阶段是否可用（受 P0/P1 门禁约束）。"""
        return not is_tool_blocked(self.code)


# ---------------------------------------------------------------------------
# 内置工具清单
# ---------------------------------------------------------------------------
# 依据：contracts/ws/events.md §5.5（file_search / file_read / code_exec）
#       doc/安全沙箱设计.md §3.4（shell_exec / code_exec 于 P0/P1 禁用，ADR D15）
# TODO(P1)：与 database/seed.sql 的 skills 种子及 Skills 页面清单对齐后冻结完整列表。
_BUILTIN_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        code="file_search",
        name="文件搜索",
        description="在 Agent 工作区内按名称/类型检索文件。",
        category="file",
        phase="P1",
        parameters={"path": "检索根目录（须在工作区白名单内）", "pattern": "匹配模式", "recursive": "是否递归"},
        handler=file_search,
    ),
    ToolSpec(
        code="file_read",
        name="文件读取",
        description="读取工作区/产出目录内的文本类文件；可直接接收 /workspace/... 与 /output/... 路径。",
        category="file",
        phase="P1",
        parameters={"path": "文件路径（须在工作区白名单内）", "page": "PDF 页码（从 1 起，可选）"},
        handler=file_read,
    ),
    ToolSpec(
        code="file_write",
        name="文件写入",
        description="在工作区或产出目录写出文件；支持 /workspace/... 与 /output/... 路径（产出经回调 Java 落库 outputs）。",
        category="file",
        phase="P1",
        parameters={"path": "目标路径（须在产出目录内）", "content": "写入内容", "mode": "写入模式 w/a"},
        handler=file_write,
    ),
    ToolSpec(
        code="file_edit",
        name="精确文件编辑",
        description=(
            "按 old_text → new_text 精确替换文件内容；默认要求唯一命中，"
            "可用 replace_all 或 expected_replacements 控制歧义。"
        ),
        category="file",
        phase="P1",
        parameters={
            "path": "目标文件绝对路径（工作区或产出目录）",
            "old_text": "待替换的原文（必须精确匹配）",
            "new_text": "替换后的文本（可为空串）",
            "replace_all": "是否替换全部命中（默认 false）",
            "expected_replacements": "期望命中数（可选；不符即拒绝）",
        },
        handler=file_edit,
    ),
    ToolSpec(
        code="apply_patch",
        name="补丁应用",
        description=(
            "应用标准 unified diff（@@ hunk）；任一 hunk 上下文不匹配即整体拒绝，"
            "不执行部分写入。支持 /workspace/... 与 /output/... 路径。"
        ),
        category="file",
        phase="P1",
        parameters={"path": "目标文件绝对路径", "patch": "unified diff 文本"},
        handler=apply_patch,
    ),
    ToolSpec(
        code="grep",
        name="内容检索",
        description=(
            "按内容/正则检索工作区文本，返回文件、行号、列号与预览；"
            "支持 /workspace/... 与 /output/... 路径，跳过二进制、密钥文件和依赖/构建目录。"
        ),
        category="file",
        phase="P1",
        parameters={
            "path": "检索根目录或文件",
            "pattern": "内容或正则",
            "glob": "文件名过滤（如 *.py，可逗号分隔）",
            "recursive": "是否递归（默认 true）",
            "case_sensitive": "是否区分大小写（默认 true）",
            "regex": "pattern 是否按正则解释（默认 true）",
            "max_results": "最多返回条数",
            "context_lines": "命中前后上下文行数（0-3）",
        },
        handler=grep,
    ),
    ToolSpec(
        code="code_search",
        name="代码符号检索",
        description=(
            "按符号名检索定义/引用，返回结构化命中并标记疑似定义行；"
            "适合先定位函数/类再精确读取。"
        ),
        category="file",
        phase="P1",
        parameters={
            "query": "符号名（函数/类/变量）",
            "path": "检索根目录或文件",
            "language": "语言过滤（python/typescript/javascript/java/go/rust 等）",
            "max_results": "最多返回条数",
        },
        handler=code_search,
    ),
    # ------------------------------------------------------------------
    # D1-1 Office 工具链（additive；docx/xlsx 写入与读取，仅工作区内）
    # 依据：doc/电子规划/ag/cards/D1-1-OFFICE-TOOLCHAIN.md
    # ------------------------------------------------------------------
    ToolSpec(
        code="office_docx_write",
        name="Word 文档生成",
        description=(
            "按结构化 blocks 在工作区内生成 .docx（标题/段落/列表/表格）；"
            "支持覆盖控制，写后回读校验（段落/表格逐项比对）。"
        ),
        category="office",
        phase="P1",
        parameters={
            "path": "目标 .docx 绝对路径（必须在当前工作区内）",
            "blocks": (
                "内容块数组：[{type: heading|paragraph|bullet|table, text?, level?, "
                "items?, rows?, header?}]"
            ),
            "title": "文档标题（可选，写入 Title 样式）",
            "overwrite": "文件已存在时是否覆盖（默认 true）",
        },
        input_schema=OFFICE_DOCX_WRITE_INPUT_SCHEMA,
        handler=office_docx_write,
    ),
    ToolSpec(
        code="office_xlsx_write",
        name="Excel 工作簿生成",
        description=(
            "按 sheets 在工作区内生成 .xlsx（多 sheet/表头/数字/字符串/公式原样）；"
            "支持覆盖控制，写后回读校验（工作表/单元格逐项比对）。"
        ),
        category="office",
        phase="P1",
        parameters={
            "path": "目标 .xlsx 绝对路径（必须在当前工作区内）",
            "sheets": "工作表数组：[{name?, header?, rows: [[...], ...]}]",
            "overwrite": "文件已存在时是否覆盖（默认 true）",
        },
        input_schema=OFFICE_XLSX_WRITE_INPUT_SCHEMA,
        handler=office_xlsx_write,
    ),
    ToolSpec(
        code="office_read",
        name="Office 文件读取",
        description=(
            "读取工作区内 .docx（段落/表格）或 .xlsx（单元格，公式返回原文）；"
            "限制大小/行数/字符数，截断时显式标注。"
        ),
        category="office",
        phase="P1",
        parameters={"path": "待读取的 .docx / .xlsx 绝对路径（必须在当前工作区内）"},
        input_schema=OFFICE_READ_INPUT_SCHEMA,
        handler=office_read,
    ),
    ToolSpec(
        code="system_monitor",
        name="系统监控",
        description="读取本机 CPU / 内存 / 磁盘 / 进程状态（只读）。",
        category="system",
        phase="P1",
        parameters={"metric": "cpu/memory/disk/process/all"},
        handler=system_monitor,
    ),
    ToolSpec(
        code="web_search",
        name="网页搜索",
        description="经百炼 enable_search 检索互联网信息，返回模型汇总文本。",
        category="web",
        phase="P1",
        parameters={"query": "查询词", "max_results": "返回条数上限"},
        handler=web_search,
    ),
    ToolSpec(
        code="web_scrape",
        name="网页抓取",
        description="抓取指定 URL 的静态网页内容并抽取标题与正文文本。",
        category="web",
        phase="P1",
        parameters={"url": "目标 URL（须过出站白名单）"},
        handler=web_scrape,
    ),
    ToolSpec(
        code="browser",
        name="动态浏览器",
        description=(
            "在联网 Playwright 沙箱中执行动态网页动作：open/click/fill/press/wait/"
            "select/check/screenshot/extract；单次按顺序执行，截图落盘到工作区或产出目录。"
        ),
        category="web",
        phase="P2",
        requires_sandbox=True,
        parameters={"actions": "动作数组（见 JSON Schema）"},
        input_schema=BROWSER_INPUT_SCHEMA,
        handler=browser,
    ),
    ToolSpec(
        code="kwey_search",
        name="Kwey 知识库搜索",
        description=(
            "在 Kwey 知识库中搜索笔记：mode=fts 用 FTS5 BM25；hybrid 融合 FTS+向量+"
            "链接图；支持 path:/tag:/file: 操作符。"
        ),
        category="knowledge",
        phase="P1",
        parameters={
            "query": "检索词（可含 path:/tag:/file: 操作符；空串为纯过滤浏览）",
            "limit": "返回条数上限（1-200，默认 50）",
            "mode": "fts（默认 BM25）/ hybrid（FTS+向量+链接图 RRF）",
        },
        handler=kwey_search,
    ),
    ToolSpec(
        code="kwey_read",
        name="Kwey 笔记读取",
        description="读取 Kwey 笔记正文（默认最多 8000 字符；长文用 offset 续读）。",
        category="knowledge",
        phase="P1",
        parameters={
            "path": "vault 相对路径（正斜杠）",
            "offset": "从第几个字符开始读（默认 0）",
            "max_chars": "本次最多返回多少字符（默认 8000，上限 40000）",
        },
        handler=kwey_read,
    ),
    ToolSpec(
        code="kwey_write",
        name="Kwey 笔记写入",
        description="覆盖写入 Kwey 笔记正文；可带 frontmatter 与 base_mtime 乐观锁（冲突 409）。",
        category="knowledge",
        phase="P1",
        parameters={
            "path": "vault 相对路径（正斜杠）",
            "content": "新正文（允许空串清空）",
            "frontmatter": "frontmatter 字段对象（可选；不传则保留磁盘现有值）",
            "base_mtime": "乐观锁：与磁盘 mtime 不符时 Kwey 返回 409（可选）",
        },
        handler=kwey_write,
    ),
    ToolSpec(
        code="kwey_create",
        name="Kwey 笔记新建",
        description="在 Kwey 知识库新建笔记（已存在则冲突）；content 缺省由 Kwey 生成标题行。",
        category="knowledge",
        phase="P1",
        parameters={
            "path": "vault 相对路径（正斜杠，缺省自动补 .md）",
            "content": "正文（可选；缺省生成标题行）",
            "frontmatter": "frontmatter 字段对象（可选）",
        },
        handler=kwey_create,
    ),
    ToolSpec(
        code="kwey_append",
        name="Kwey 笔记追加",
        description="在 Kwey 笔记正文末尾追加文本（原有内容一字不改，独立成行）。",
        category="knowledge",
        phase="P1",
        parameters={
            "path": "vault 相对路径（正斜杠）",
            "text": "要追加的文本",
        },
        handler=kwey_append,
    ),
    ToolSpec(
        code="code_exec",
        name="代码执行",
        description=(
            "在 L2 Docker 沙箱（断网）中执行代码（P0/P1 禁用，P2 起开放）。"
            "工作区 /workspace 只读，唯一可写目录是 /output；产出请写 /output/...。"
            "只读执行（产出目录无变化）不要求 expected_path；写 /output 时请声明 expected_path。"
            "沙箱内置 Python 3.13：numpy/pandas/openpyxl/python-docx/requests + "
            "matplotlib/Pillow/scipy/scikit-learn/seaborn/pypdf/pdfplumber/reportlab/python-pptx；"
            "Node.js 18（node/npm）可在 Python 中用 subprocess 调用（如 node --check）。"
            "若输出是 pytest/jest/tsc/eslint 等测试或 lint 结果，会附带结构化 diagnostics。"
        ),
        category="compute",
        phase="P2",
        requires_sandbox=True,
        parameters={
            "language": "语言（当前仅 python）",
            "source": "源代码",
            "background": "是否后台执行（true 立即返回 job_id；需 HARNESS_JOBS_ENABLED=true）",
        },
        handler=code_exec,
    ),
    ToolSpec(
        code="shell_exec",
        name="Shell 命令执行",
        description=(
            "在 L2 Docker 沙箱（断网）中执行 Shell 命令（P0/P1 禁用，P2 起开放）。"
            "工作区 /workspace 只读，唯一可写目录是 /output；产出请写 /output/...。"
            "可用命令：python / node / npm / git / jq / zip / unzip / file / "
            "pandoc / soffice / tesseract / gcc / curl / wget 及基础 Unix 工具。"
            "沙箱断网：npm install / pip install 不可用；工作区已有 node_modules 可直接调用。"
            "只读执行（产出目录无变化）不要求 expected_path；写 /output 时请声明 expected_path。"
            "运行测试/lint 时返回结构化 diagnostics（通过/失败/错误位置）。"
        ),
        category="compute",
        phase="P2",
        requires_sandbox=True,
        parameters={
            "command": "命令",
            "cwd": "工作目录（须在工作区内）",
            "background": "是否后台执行（true 立即返回 job_id；需 HARNESS_JOBS_ENABLED=true）",
        },
        handler=shell_exec,
    ),
    # ------------------------------------------------------------------
    # DayMind 日程编排（本机日程应用，Bearer Key 鉴权）
    # 依据：DayMind/docs/AGENT_API.md；配置项 DAYMIND_BASE_URL / DAYMIND_API_KEY
    # ------------------------------------------------------------------
    ToolSpec(
        code="daymind_query_schedule",
        name="日程查询",
        description="查询 DayMind 中指定日期范围的日程与习惯今日打卡状态。",
        category="schedule",
        phase="P1",
        parameters={"date": "起始日期 YYYY-MM-DD，缺省今天", "days": "覆盖天数 1–7，缺省 1"},
        handler=daymind_query_schedule,
    ),
    ToolSpec(
        code="daymind_create_task",
        name="创建日程任务",
        description="在 DayMind 创建任务，可设置重复规则与到点提醒。",
        category="schedule",
        phase="P1",
        parameters={
            "title": "任务标题（≤80 字）",
            "date": "日期 YYYY-MM-DD",
            "time_key": "时间 HH:mm",
            "desc": "一句话说明",
            "priority": "low/medium/high",
            "repeat_rule": "none/daily/weekdays/weekly（非 none 展开 30 天）",
            "reminder_at": "提醒时间 YYYY-MM-DDTHH:mm（可选）",
        },
        handler=daymind_create_task,
    ),
    ToolSpec(
        code="daymind_update_task",
        name="调整日程任务",
        description="修改 DayMind 已有任务的标题、日期、时间或完成状态。",
        category="schedule",
        phase="P1",
        parameters={
            "task_id": "任务 id（来自日程查询）",
            "title": "新标题（可选）",
            "date": "新日期（可选）",
            "time_key": "新时间 HH:mm（可选）",
            "completed": "是否完成（可选）",
        },
        handler=daymind_update_task,
    ),
    ToolSpec(
        code="daymind_delete_task",
        name="删除日程任务",
        description="删除 DayMind 中的任务（不可恢复，需用户明确确认）。",
        category="schedule",
        phase="P1",
        parameters={"task_id": "任务 id"},
        handler=daymind_delete_task,
    ),
    ToolSpec(
        code="daymind_create_habit",
        name="创建习惯",
        description="在 DayMind 创建每日习惯（如喝水、阅读、运动）。",
        category="schedule",
        phase="P1",
        parameters={"name": "习惯名（≤30 字）", "icon": "图标名（可选）", "color": "配色（可选）"},
        handler=daymind_create_habit,
    ),
    ToolSpec(
        code="daymind_check_habit",
        name="习惯打卡",
        description="按习惯名在 DayMind 打卡或取消打卡。",
        category="schedule",
        phase="P1",
        parameters={
            "habit": "习惯名",
            "date": "打卡日期 YYYY-MM-DD（缺省今天）",
            "checked": "目标状态（省略为切换）",
        },
        handler=daymind_check_habit,
    ),
    ToolSpec(
        code="daymind_due_reminders",
        name="待提醒日程",
        description="拉取未来 N 分钟内到点的未完成任务，供 Verbot 做桌面/语音提醒。",
        category="schedule",
        phase="P1",
        parameters={"window_minutes": "回看窗口分钟数，默认 15"},
        handler=daymind_due_reminders,
    ),
    ToolSpec(
        code="ask_user",
        name="向用户追问",
        description=(
            "信息不足时发结构化澄清卡（最多 3 问，可带选项/跳过默认值）并等待用户作答；"
            "不要在能自行查证时滥用。"
        ),
        category="interaction",
        phase="P1",
        parameters={"questions": "问题数组或单问题 question"},
        input_schema=ASK_USER_INPUT_SCHEMA,
        handler=ask_user,
    ),
    ToolSpec(
        code="todo",
        name="任务待办状态",
        description=(
            "维护当前长任务的待办/计划状态（list/write/add/update/clear），"
            "Redis 持久化，任务跨轮次可恢复。"
        ),
        category="interaction",
        phase="P1",
        parameters={"action": "list/write/add/update/clear", "items": "待办数组"},
        input_schema=TODO_INPUT_SCHEMA,
        handler=todo,
    ),
    # ------------------------------------------------------------------
    # 桌宠动作（AI 自主控制；低风险、强打扰 → 工具层带频率限制）
    # ------------------------------------------------------------------
    ToolSpec(
        code="pet_emote",
        name="桌宠表情",
        description=(
            "让桌面宠物换一个表情（11 档：neutral/happy/excited/sad/worried/shy/"
            "surprised/angry/confused/sleepy/proud），约 2.4 秒后回落。"
            "只在用户情绪或任务节点需要反馈时用，不要连续调用。"
        ),
        category="interaction",
        phase="P1",
        parameters={"emotion": "情绪标签（11 选 1）"},
        handler=pet_emote,
    ),
    ToolSpec(
        code="pet_say",
        name="桌宠说话",
        description=(
            "让桌面宠物在气泡里说一句不超过 80 字的短话（可同时换表情）。"
            "适合一句结果提示或俏皮反馈，不要复述完整回答。"
        ),
        category="interaction",
        phase="P1",
        parameters={"text": "气泡文案（≤80 字）", "emotion": "可选情绪标签"},
        handler=pet_say,
    ),
    ToolSpec(
        code="pet_move",
        name="桌宠移动",
        description=(
            "把桌面宠物移动到屏幕坐标（物理像素，duration_ms 默认 400）。"
            "坐标越界会被钳制到显示器工作区，撞到主窗口安全区会自动找最近合法点。"
            "不要频繁移动打扰用户。"
        ),
        category="interaction",
        phase="P1",
        parameters={"x": "屏幕横向物理像素", "y": "屏幕纵向物理像素", "duration_ms": "移动时长（0-2000）"},
        handler=pet_move,
    ),
)


def _builtin_tools() -> tuple[ToolSpec, ...]:
    """当前进程可注册的内置工具清单。

    WB-8：``delegate``（manager-as-tools）只在 ``ag_subagent_delegate_enabled`` 开启时追加，
    默认关闭时工具目录与既有 supervisor 路径**零差异**（V-5）。开关读取失败按关闭处理
    （安全默认：不暴露管理类工具）。

    CLC-R1/R1-B：``tool_result_read`` 只在 ``context_ledger_hydration_enabled`` 开启时追加；
    它是只读补账工具，参数 schema 不含 ``task_id/user_id/run_id``（由 W1 注入）。

    WB-2b：``ag_mcp_enabled`` 开启时把**已加载**的 MCP 工具合并进目录（``mcp__server__tool``
    命名空间，不会与内置名冲突）；同名已登记时**跳过并告警**，内置优先。关闭时目录零差异。
    """
    tools: list[ToolSpec] = list(_BUILTIN_TOOLS)
    try:
        from app.core.config import settings  # noqa: WPS433 - 延迟导入，避免模块环

        if bool(getattr(settings, "context_ledger_hydration_enabled", False)):
            from app.tools.ledger_tools import (  # noqa: WPS433
                TOOL_CODE,
                TOOL_DESCRIPTION,
                TOOL_NAME,
                TOOL_PARAMETERS,
            )

            tools.append(
                ToolSpec(
                    code=TOOL_CODE,
                    name=TOOL_NAME,
                    description=TOOL_DESCRIPTION,
                    category="context",
                    phase="P1",
                    parameters={
                        "ledger_id": "账本行 id（tool_result_events#<id>）",
                        "offset": "切片起始字符偏移（默认 0）",
                        "max_chars": "单次最大字符数（默认 8000，上限 12000）",
                    },
                    # 原生 schema 保证必填/整数/上限，且**不含** task_id/user_id/run_id。
                    input_schema=dict(TOOL_PARAMETERS),
                    handler=_ledger_result_read_handler,
                )
            )
    except Exception as exc:  # noqa: BLE001 - 配置/导入异常不应拖垮工具注册
        logger.warning(
            "tool_result_read 工具注册跳过（开关/导入失败）：%s", type(exc).__name__
        )
    try:
        from app.core.config import settings  # noqa: WPS433

        if bool(getattr(settings, "ag_subagent_delegate_enabled", False)):
            from app.tools.delegate_tool import build_delegate_tool_spec  # noqa: WPS433

            tools.append(build_delegate_tool_spec())
    except Exception as exc:  # noqa: BLE001 - 配置/导入异常不应拖垮工具注册
        logger.warning("delegate 工具注册跳过（开关读取失败）：%s", type(exc).__name__)
    try:
        from app.core.config import settings  # noqa: WPS433

        if bool(getattr(settings, "ag_mcp_enabled", False)):
            from app.mcp import runtime as mcp_runtime  # noqa: WPS433

            existing = {spec.code for spec in tools}
            for spec in mcp_runtime.cached_tool_specs():
                if spec.code in existing:
                    logger.warning(
                        "MCP 工具与已登记工具同名，跳过（内置优先）：%s", spec.code
                    )
                    continue
                tools.append(spec)
                existing.add(spec.code)
    except Exception as exc:  # noqa: BLE001 - MCP 目录异常不应拖垮工具注册
        logger.warning("MCP 工具注册跳过（目录读取失败）：%s", type(exc).__name__)
    return tuple(tools)


class ToolRegistry:
    """工具注册表。"""

    def __init__(self, tools: Optional[tuple[ToolSpec, ...]] = None) -> None:
        self._tools: dict[str, ToolSpec] = {}
        for spec in tools if tools is not None else _builtin_tools():
            self.register(spec)

    def register(self, spec: ToolSpec) -> None:
        """登记一个工具（同名覆盖）。"""
        self._tools[spec.code] = spec

    def merge_external_tools(self, specs: Optional[list[ToolSpec]]) -> list[ToolSpec]:
        """合并外部（MCP）工具：**不覆盖内置同名工具**，冲突跳过并告警。

        WB-2b：MCP 工具名带 ``mcp__`` 命名空间前缀，正常不会与内置同名；
        真正的冲突来自「同 code 已被别的 spec 占用」。同一对象重复合并（每轮任务
        都会调一次）静默跳过，避免日志刷屏。返回本次真正新增的 spec。
        """
        added: list[ToolSpec] = []
        for spec in specs or []:
            current = self._tools.get(spec.code)
            if current is spec:
                continue  # 幂等重放：同一个已加载 spec
            if current is not None:
                logger.warning(
                    "工具名冲突：%s 已登记为「%s」，跳过 MCP 工具「%s」（内置优先）",
                    spec.code,
                    current.name,
                    spec.name,
                )
                continue
            self._tools[spec.code] = spec
            added.append(spec)
        return added

    def get(self, code: str) -> Optional[ToolSpec]:
        """按 code 查询工具。"""
        return self._tools.get(code)

    def list_all(self) -> list[ToolSpec]:
        """列出全部工具（含当前阶段被禁用的）。"""
        return list(self._tools.values())

    def list_enabled(self) -> list[ToolSpec]:
        """列出当前阶段可用的工具（已过滤 P0/P1 门禁工具）。"""
        return [spec for spec in self._tools.values() if spec.enabled]

    def assert_invokable(self, code: str) -> ToolSpec:
        """调用前校验：工具存在且未被当前阶段门禁拦截。

        Raises:
            app.schemas.common.ApiError: 工具不存在（40401）。
            app.safety.sandbox_guard.ToolBlockedError: 工具在当前阶段被禁用（40301，「P2 阶段开放」）。
        """
        from app.schemas.common import ApiError, ErrorCode

        spec = self.get(code)
        if spec is None:
            raise ApiError(ErrorCode.NOT_FOUND, "资源不存在", http_status=404)
        guard_tool_call(code)
        return spec

    def to_catalog(self) -> list[dict[str, Any]]:
        """导出为只读目录（供 Skills 页面 / 自检使用；字段为 snake_case）。"""
        return [
            {
                "skill_code": spec.code,
                "name": spec.name,
                "description": spec.description,
                "category": spec.category,
                "phase": spec.phase,
                "requires_sandbox": spec.requires_sandbox,
                "enabled": spec.enabled,
                "parameters": dict(spec.parameters),
            }
            for spec in self._tools.values()
        ]


_registry: Optional[ToolRegistry] = None


# ---------------------------------------------------------------------------
# R-13 工具绑定自检（纯函数；不查库、不读配置、不阻塞启动）
# ---------------------------------------------------------------------------
def expected_skill_codes() -> tuple[str, ...]:
    """``skills`` 种子应登记的内置工具 code（顺序 = 内置清单声明顺序）。

    只覆盖 ``_BUILTIN_TOOLS``：``delegate``（WB-8）与 MCP 工具（WB-2b）是运行时
    开关动态追加的，不属于 ``skills`` 种子，因此不参与差集；``skills`` 表中若另有
    非工具型技能（历史数据），差集计算会自然忽略（只算「registry 有、库里没有」）。
    """
    return tuple(spec.code for spec in _BUILTIN_TOOLS)


def skill_binding_gaps(skill_codes: Iterable[str]) -> list[str]:
    """计算「registry 已注册内置工具 - 已登记 skills code」的差集（升序）。

    纯函数：不访问 MySQL/Redis/配置，可安全地在启动期或 ``GET /health`` 中调用；
    调用方负责把结果作为 additive 字段 ``tool_binding_gaps`` 输出（只告警不阻断），
    数据库读取失败时传空集合即可（此时返回全部内置 code）。

    Args:
        skill_codes: 已登记的 ``skills.skill_code`` 集合（或 seed 清单）。

    Returns:
        缺失的工具 code 列表；空列表表示差集为 0（绑定完整）。
    """
    present = {
        code.strip()
        for code in skill_codes
        if isinstance(code, str) and code.strip()
    }
    return sorted(set(expected_skill_codes()) - present)


def get_tool_registry() -> ToolRegistry:
    """获取进程内单例工具注册表。"""
    global _registry
    if _registry is None:
        _registry = ToolRegistry()
    return _registry


__all__ = [
    "ToolRegistry",
    "ToolSpec",
    "expected_skill_codes",
    "get_tool_registry",
    "skill_binding_gaps",
]