package com.verbot.tool.ledger.dto;

import java.util.List;

/**
 * 内部工具执行查询结果（{@code InternalToolExecutionListData}；data.executions 可能为空）。
 */
public record InternalToolExecutionListData(List<ToolExecutionView> executions) {
}