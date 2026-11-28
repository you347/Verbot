package com.verbot.tool.ledger.service;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 工具账本状态机纯函数测试（C3-J；不依赖 DB）。
 *
 * <p>把这些口径固定下来：succeeded/unknown 不可逆；failed 可被重试推进；
 * finish 只接受 succeeded/failed/unknown（客户端不得写 retry_wait）；attempt 不承载 retry_wait；
 * 重试可用性只由策略快照（retry_mode/max_attempts/attempt_no）判断。</p>
 */
class ToolLedgerStateMachineTest {

    @Test
    @DisplayName("execution 状态集合与不可逆终态")
    void executionStates() {
        for (String state : new String[]{"pending", "running", "succeeded", "failed",
                "unknown", "retry_wait"}) {
            assertTrue(ToolLedgerState.isExecutionState(state), state);
        }
        assertFalse(ToolLedgerState.isExecutionState("cancelled"));
        assertFalse(ToolLedgerState.isExecutionState(null));

        assertTrue(ToolLedgerState.isIrreversible("succeeded"));
        assertTrue(ToolLedgerState.isIrreversible("unknown"));
        assertFalse(ToolLedgerState.isIrreversible("failed"), "failed 允许被重试推进");
        assertFalse(ToolLedgerState.isIrreversible("running"));
    }

    @Test
    @DisplayName("finish 目标/锁定集合：只接受 succeeded/failed/unknown，retry_wait 只能内部写")
    void finishTargets() {
        assertTrue(ToolLedgerState.isFinishTarget("succeeded"));
        assertTrue(ToolLedgerState.isFinishTarget("failed"));
        assertTrue(ToolLedgerState.isFinishTarget("unknown"));
        assertFalse(ToolLedgerState.isFinishTarget("retry_wait"));
        assertFalse(ToolLedgerState.isFinishTarget("running"));
        assertFalse(ToolLedgerState.isFinishTarget("pending"));

        for (String state : new String[]{"succeeded", "failed", "unknown"}) {
            assertTrue(ToolLedgerState.isFinishLocked(state), "已落库终态不可改写：" + state);
        }
        assertFalse(ToolLedgerState.isFinishLocked("running"));
        assertFalse(ToolLedgerState.isFinishLocked("retry_wait"));
    }

    @Test
    @DisplayName("开始 attempt 只允许 pending/retry_wait/failed → running")
    void startable() {
        assertTrue(ToolLedgerState.isStartable("pending"));
        assertTrue(ToolLedgerState.isStartable("retry_wait"));
        assertTrue(ToolLedgerState.isStartable("failed"));
        assertFalse(ToolLedgerState.isStartable("running"));
        assertFalse(ToolLedgerState.isStartable("succeeded"));
        assertFalse(ToolLedgerState.isStartable("unknown"));
    }

    @Test
    @DisplayName("attempt 终态集合（不含 retry_wait）")
    void attemptStates() {
        assertTrue(ToolLedgerState.isAttemptTerminal("succeeded"));
        assertTrue(ToolLedgerState.isAttemptTerminal("failed"));
        assertTrue(ToolLedgerState.isAttemptTerminal("unknown"));
        assertFalse(ToolLedgerState.isAttemptTerminal("running"));
        assertFalse(ToolLedgerState.isAttemptTerminal("retry_wait"));
        assertTrue(ToolLedgerState.ATTEMPT_ALL.contains("running"));
        assertFalse(ToolLedgerState.ATTEMPT_ALL.contains("retry_wait"));
    }

    @Test
    @DisplayName("重试可用性：never/达上限不给 retry_wait；transient/idempotent 未达上限可重试")
    void retryAvailability() {
        assertFalse(ToolLedgerState.retryAvailable("never", 1, 3));
        assertTrue(ToolLedgerState.retryAvailable("transient", 1, 3));
        assertTrue(ToolLedgerState.retryAvailable("idempotent", 2, 3));
        assertFalse(ToolLedgerState.retryAvailable("transient", 3, 3), "已达 max_attempts");
        assertFalse(ToolLedgerState.retryAvailable(null, 1, 3));
        assertFalse(ToolLedgerState.retryAvailable("transient", 1, 1));
    }

    @Test
    @DisplayName("枚举校验：retry_mode / error_class")
    void enums() {
        assertTrue(ToolLedgerState.isRetryMode("never"));
        assertTrue(ToolLedgerState.isRetryMode("transient"));
        assertTrue(ToolLedgerState.isRetryMode("idempotent"));
        assertFalse(ToolLedgerState.isRetryMode("always"));

        for (String errorClass : new String[]{"RetryableTransient", "NonRetryable",
                "OutcomeUnknown", "SideEffectCommitted"}) {
            assertTrue(ToolLedgerState.isErrorClass(errorClass), errorClass);
        }
        assertFalse(ToolLedgerState.isErrorClass("Timeout"));
    }
}