package com.verbot.tool.ledger.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.tool.ledger.dto.InternalToolAttemptFinishRequest;
import com.verbot.tool.ledger.dto.InternalToolAttemptStartRequest;
import com.verbot.tool.ledger.dto.InternalToolExecutionCreateRequest;
import com.verbot.tool.ledger.dto.InternalToolExecutionFinishRequest;
import com.verbot.tool.ledger.dto.InternalToolExecutionListData;
import com.verbot.tool.ledger.dto.ToolAttemptView;
import com.verbot.tool.ledger.dto.ToolExecutionView;
import com.verbot.tool.ledger.service.ToolLedgerService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * 内部工具执行账本控制通道（Python → Java，C3-J · C3-C 契约）。
 *
 * <p>挂载于 {@code /api/v1/internal/**}：由既有 {@code InternalKeyInterceptor} 校验
 * {@code X-Internal-Key}（SaTokenConfig 已放行该前缀），<b>不修改任何安全配置</b>。</p>
 *
 * <p>5 个端点与 C3-P 客户端（{@code ai-python/app/core/tool_ledger.py}）逐项对齐：
 * 创建（幂等键）/开始 attempt/结束 attempt/结束 execution/内部查询。错误语义
 * （400/404/409/503）由 {@link ToolLedgerExceptionHandler} 统一转换。</p>
 */
@RestController
@RequestMapping("/api/v1/internal/tool-executions")
public class InternalToolExecutionController {

    private final ToolLedgerService ledgerService;

    public InternalToolExecutionController(ToolLedgerService ledgerService) {
        this.ledgerService = ledgerService;
    }

    /** 创建（幂等：同一 idempotency_key 返回已有行；同键异坐标 409）。 */
    @PostMapping
    public ApiResponse<ToolExecutionView> create(
            @Valid @RequestBody InternalToolExecutionCreateRequest request) {
        return ApiResponse.ok(ledgerService.create(request));
    }

    /** 内部查询（task_id/state 过滤；created_at ASC 稳定排序）。 */
    @GetMapping
    public ApiResponse<InternalToolExecutionListData> list(
            @RequestParam(value = "task_id", required = false) Long taskId,
            @RequestParam(value = "state", required = false) String state,
            @RequestParam(value = "limit", required = false) Integer limit) {
        return ApiResponse.ok(ledgerService.list(taskId, state, limit));
    }

    /** 开始 attempt（同序号 running 幂等；旧序号终态 409）。 */
    @PostMapping("/{execution_id}/attempts")
    public ApiResponse<ToolAttemptView> startAttempt(
            @PathVariable("execution_id") String executionId,
            @Valid @RequestBody InternalToolAttemptStartRequest request) {
        return ApiResponse.ok(ledgerService.startAttempt(executionId, request));
    }

    /** 回写 attempt 终态（重复同终态幂等；旧 attempt 不得覆盖新 attempt）。 */
    @PutMapping("/{execution_id}/attempts/{attempt_no}")
    public ApiResponse<ToolAttemptView> finishAttempt(
            @PathVariable("execution_id") String executionId,
            @PathVariable("attempt_no") int attemptNo,
            @Valid @RequestBody InternalToolAttemptFinishRequest request) {
        return ApiResponse.ok(ledgerService.finishAttempt(executionId, attemptNo, request));
    }

    /** 结束逻辑执行（终态幂等；unknown 同事务发 canonical 事件）。 */
    @PutMapping("/{execution_id}/finish")
    public ApiResponse<ToolExecutionView> finishExecution(
            @PathVariable("execution_id") String executionId,
            @Valid @RequestBody InternalToolExecutionFinishRequest request) {
        return ApiResponse.ok(ledgerService.finishExecution(executionId, request));
    }
}