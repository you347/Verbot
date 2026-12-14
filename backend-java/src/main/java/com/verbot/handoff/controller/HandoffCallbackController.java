package com.verbot.handoff.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.handoff.dto.CallbackTaskHandoffData;
import com.verbot.handoff.dto.CallbackTaskHandoffRequest;
import com.verbot.handoff.dto.CallbackTaskHandoffWriteData;
import com.verbot.handoff.service.HandoffService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * Python -> Java 交接契约回调（CLC-R1 / H1，03 §4.3）。
 *
 * <p>挂载于 {@code /api/v1/callback/tasks/{task_id}/handoffs[/latest]}，
 * 由既有 {@code InternalKeyConfig} 的 X-Internal-Key 拦截器统一鉴权，
 * 不新增鉴权方式、不改拦截器。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code POST /api/v1/callback/tasks/{task_id}/handoffs}、
 * {@code GET /api/v1/callback/tasks/{task_id}/handoffs/latest}。</p>
 */
@RestController
@RequestMapping("/api/v1/callback/tasks")
public class HandoffCallbackController {

    private final HandoffService handoffService;

    public HandoffCallbackController(HandoffService handoffService) {
        this.handoffService = handoffService;
    }

    /**
     * 写入一条交接契约（只追加；同 (task_id, run_id, handoff_hash) 幂等）。
     */
    @PostMapping("/{task_id}/handoffs")
    public ApiResponse<CallbackTaskHandoffWriteData> write(
            @PathVariable("task_id") String taskId,
            @Valid @RequestBody CallbackTaskHandoffRequest request) {
        return ApiResponse.ok(handoffService.write(parseId(taskId, "task_id"), request));
    }

    /**
     * 读取该用户该任务最新一条交接契约；{@code run_id} 可选。
     */
    @GetMapping("/{task_id}/handoffs/latest")
    public ApiResponse<CallbackTaskHandoffData> latest(
            @PathVariable("task_id") String taskId,
            @RequestParam("user_id") String userId,
            @RequestParam(value = "run_id", required = false) String runId) {
        Long parsedUserId = parseId(userId, "user_id");
        return ApiResponse.ok(handoffService.latest(parseId(taskId, "task_id"), parsedUserId, runId));
    }

    /** 路径/查询 ID 手工解析：非法值返回 400（40001），不落到 500。 */
    private static long parseId(String raw, String field) {
        if (raw == null || raw.isBlank()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, field + " 不能为空");
        }
        try {
            long value = Long.parseLong(raw.trim());
            if (value <= 0) {
                throw new NumberFormatException("non-positive");
            }
            return value;
        } catch (NumberFormatException ex) {
            throw new BusinessException(ResultCode.PARAM_INVALID, field + " 必须为正整数");
        }
    }
}
