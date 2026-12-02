package com.verbot.harness.recovery.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.harness.recovery.execution.RecoveryExecutionException;
import com.verbot.harness.recovery.execution.RecoveryExecutionService;
import com.verbot.harness.recovery.service.RecoveryStatusService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 恢复人工触发入口（H3-02 内部通道）。
 *
 * <p>挂载于 {@code /api/v1/internal/**}：由既有 {@code InternalKeyInterceptor} 校验
 * {@code X-Internal-Key}（SaTokenConfig 已放行该前缀），<b>不修改任何安全配置</b>。</p>
 *
 * <p>本端点只做「触发一次执行层闭环」：资格判定、创建 target run、H3-01 恢复记录、
 * {@code run_recovery_requested} 事件、Python 重挂全部由
 * {@link RecoveryExecutionService} 完成；失败已由其补偿（recovery failed + target run 收口），
 * 异常映射见 {@link RecoveryExceptionHandler}。</p>
 */
@RestController
@RequestMapping("/api/v1/internal/recovery")
public class InternalRecoveryController {

    private final RecoveryExecutionService recoveryExecutionService;

    private final RecoveryStatusService recoveryStatusService;

    public InternalRecoveryController(RecoveryExecutionService recoveryExecutionService,
                                      RecoveryStatusService recoveryStatusService) {
        this.recoveryExecutionService = recoveryExecutionService;
        this.recoveryStatusService = recoveryStatusService;
    }

    /** 触发一次 waiting_input 自动恢复（task_id + source_run_id）。 */
    @PostMapping("/run")
    public ApiResponse<RecoveryRunData> run(@Valid @RequestBody RecoveryRunRequest request) {
        return ApiResponse.ok(RecoveryRunData.from(
                recoveryExecutionService.execute(request.getTaskId(), request.getSourceRunId())));
    }

    /** 只读恢复状态（Python pre-start 重放前复核；不含正文/密钥）。 */
    @GetMapping("/{recovery_id}")
    public ApiResponse<RecoveryStatusData> status(
            @PathVariable("recovery_id") String recoveryId) {
        return ApiResponse.ok(recoveryStatusService.find(recoveryId)
                .orElseThrow(() -> new RecoveryExecutionException(
                        RecoveryExecutionException.RECOVERY_NOT_FOUND, "恢复记录不存在")));
    }
}