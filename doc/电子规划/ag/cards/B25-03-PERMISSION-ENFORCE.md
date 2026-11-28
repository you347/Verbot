# B25-03 权限 enforce 能力覆盖与验证

## 目标

回答"能否把 `ag_permission_enforce_mode` 从 shadow 切到 enforce"：先证明所有可调用工具都有能力分类，再用真实/集成请求验证 allow/ask/deny 矩阵。

## 允许修改

- `ai-python/app/safety/permission_policy.py`（只加覆盖检查辅助函数；不改默认值）
- `ai-python/tests/test_ag_permission_policy.py`
- `ai-python/tests/test_permission_enforce_matrix.py`（新增）
- `doc/电子规划/ag/report/B25-03-报告.md`

## 禁止修改

- `config.py` 默认值（切换由 Gate 统一决策）
- `orchestrator.py`、`exec_tools.py`、`registry.py`（H3A-P2 单写者）
- 不新增 Settings 页/前端

## 实现要求

1. 新增纯函数：

```python
def missing_tool_capabilities(tools: Iterable[str]) -> list[str]:
    """返回未在 DEFAULT_TOOL_CAPABILITIES / policy.tool_capabilities 分类的工具。"""
```

2. 枚举真实工具名：从 `app/tools/registry.py` 与 `_TOOL_REQUIRED_PARAMS` 读取，测试断言 `missing == []`。若缺分类：
   - 仅按代码事实补分类（READ/WRITE/EXEC/NETWORK/EXTERNAL），注明依据；
   - 不确定的一律不猜，列入报告阻塞项。
3. 覆盖矩阵（纯函数级）：
   - 只读工作区内 allow；工作区外 ask/deny（按现有规则）；
   - `file_write` 工作区内 allow；敏感后缀 `.env/.git/.ssh/scripts` ask；
   - `shell_exec/code_exec` 非 danger 模式 ask/deny（按现有规则）；
   - `web_search/web_scrape` NETWORK ask；
   - `delegate/daymind_*_write` EXTERNAL ask；
   - 未知工具 deny；
   - `read_only` 模式写 deny。
4. 用 `resolve_enforcement_mode` 验证：`shadow` 只记录不改变控制流；`enforce` 才拦截。补一个"shadow 下应拦截但放行、enforce 下拦截"的对照用例。
5. 产出切换建议：若覆盖缺口为 0，在报告给出"可切 enforce"的证据与回滚 env；若有缺口，列出工具与阻塞原因。

## 测试

- 新增矩阵 + 覆盖测试；`test_ag_permission_policy.py` 全绿。
- 回归：`test_tool_kernel.py` 中权限相关用例。
- 原始输出入报告。

## 报告

`doc/电子规划/ag/report/B25-03-报告.md`：覆盖清单、矩阵、缺口、切换建议、未实测（真实服务 enforce 留给 Gate）。