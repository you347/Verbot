package com.verbot.harness.recovery.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.harness.recovery.execution.RecoveryExecutionException;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;

import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;

/** {@link RecoveryExceptionHandler} 状态码/错误码映射。 */
class RecoveryExceptionHandlerTest {

    private final RecoveryExceptionHandler handler = new RecoveryExceptionHandler();

    private ResponseEntity<ApiResponse<Map<String, String>>> handle(String reason) {
        return handler.handle(new RecoveryExecutionException(reason, "安全文案"));
    }

    @Test
    @DisplayName("任务不存在 → 404 / 40401")
    void taskNotFound() {
        ResponseEntity<ApiResponse<Map<String, String>>> response =
                handle(RecoveryExecutionException.TASK_NOT_FOUND);
        assertEquals(HttpStatus.NOT_FOUND, response.getStatusCode());
        assertEquals(40401, response.getBody().getCode());
        assertEquals("RECOVERY_TASK_NOT_FOUND",
                response.getBody().getData().get("reason_code"));

        ResponseEntity<ApiResponse<Map<String, String>>> missing =
                handle(RecoveryExecutionException.RECOVERY_NOT_FOUND);
        assertEquals(HttpStatus.NOT_FOUND, missing.getStatusCode());
        assertEquals("RECOVERY_NOT_FOUND",
                missing.getBody().getData().get("reason_code"));
    }

    @Test
    @DisplayName("资格拒绝 → 409 / 40901 + reason_code")
    void notEligible() {
        ResponseEntity<ApiResponse<Map<String, String>>> response =
                handle(RecoveryExecutionException.NOT_ELIGIBLE);
        assertEquals(HttpStatus.CONFLICT, response.getStatusCode());
        assertEquals(40901, response.getBody().getCode());
        assertEquals("RECOVERY_NOT_ELIGIBLE",
                response.getBody().getData().get("reason_code"));
    }

    @Test
    @DisplayName("幂等冲突 → 409；执行失败 → 502 / 50001")
    void alreadyExistsAndExecutionFailed() {
        ResponseEntity<ApiResponse<Map<String, String>>> exists =
                handle(RecoveryExecutionException.ALREADY_EXISTS);
        assertEquals(HttpStatus.CONFLICT, exists.getStatusCode());
        assertEquals(40901, exists.getBody().getCode());

        ResponseEntity<ApiResponse<Map<String, String>>> failed =
                handle(RecoveryExecutionException.EXECUTION_FAILED);
        assertEquals(HttpStatus.BAD_GATEWAY, failed.getStatusCode());
        assertEquals(50001, failed.getBody().getCode());
        assertNotNull(failed.getBody().getData());
    }
}