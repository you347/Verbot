package com.verbot.harness.service;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Job 状态机纯单元测试（H3A-J）：不依赖 DB，钉住终态/取消/结果目标/事件映射。
 */
class HarnessJobStateMachineTest {

    @Test
    @DisplayName("终态集合：succeeded/failed/timed_out/cancelled/cancel_failed；unknown 非终态")
    void terminalSet() {
        assertTrue(HarnessJobState.isTerminal(HarnessJobState.SUCCEEDED));
        assertTrue(HarnessJobState.isTerminal(HarnessJobState.FAILED));
        assertTrue(HarnessJobState.isTerminal(HarnessJobState.TIMED_OUT));
        assertTrue(HarnessJobState.isTerminal(HarnessJobState.CANCELLED));
        assertTrue(HarnessJobState.isTerminal(HarnessJobState.CANCEL_FAILED));
        assertFalse(HarnessJobState.isTerminal(HarnessJobState.UNKNOWN));
        assertFalse(HarnessJobState.isTerminal(HarnessJobState.QUEUED));
        assertFalse(HarnessJobState.isTerminal(HarnessJobState.RUNNING));
        assertFalse(HarnessJobState.isTerminal(HarnessJobState.CANCEL_REQUESTED));
    }

    @Test
    @DisplayName("用户取消决策：queued 直接取消；running 请求；unknown 拒绝；终态仅 cancelled 确认")
    void userCancelMatrix() {
        assertEquals(HarnessJobState.CancelAction.CANCEL_NOW,
                HarnessJobState.userCancelAction(HarnessJobState.QUEUED));
        assertEquals(HarnessJobState.CancelAction.REQUEST_CANCEL,
                HarnessJobState.userCancelAction(HarnessJobState.RUNNING));
        assertEquals(HarnessJobState.CancelAction.ALREADY_REQUESTED,
                HarnessJobState.userCancelAction(HarnessJobState.CANCEL_REQUESTED));
        assertEquals(HarnessJobState.CancelAction.ALREADY_CANCELLED,
                HarnessJobState.userCancelAction(HarnessJobState.CANCELLED));
        assertEquals(HarnessJobState.CancelAction.REJECT_UNKNOWN,
                HarnessJobState.userCancelAction(HarnessJobState.UNKNOWN));
        for (String terminal : List.of(HarnessJobState.SUCCEEDED, HarnessJobState.FAILED,
                HarnessJobState.TIMED_OUT, HarnessJobState.CANCEL_FAILED)) {
            assertEquals(HarnessJobState.CancelAction.REJECT_FINISHED,
                    HarnessJobState.userCancelAction(terminal), terminal);
        }
    }

    @Test
    @DisplayName("人工重试矩阵：仅 failed/timed_out 可重试，unknown/其它终态/非终态一律拒绝")
    void retryMatrix() {
        assertTrue(HarnessJobState.isRetryable(HarnessJobState.FAILED));
        assertTrue(HarnessJobState.isRetryable(HarnessJobState.TIMED_OUT));
        for (String state : List.of(HarnessJobState.UNKNOWN, HarnessJobState.CANCELLED,
                HarnessJobState.CANCEL_FAILED, HarnessJobState.SUCCEEDED,
                HarnessJobState.QUEUED, HarnessJobState.RUNNING,
                HarnessJobState.CANCEL_REQUESTED, "bogus")) {
            assertFalse(HarnessJobState.isRetryable(state), String.valueOf(state));
        }
        assertFalse(HarnessJobState.isRetryable(null));
    }

    @Test
    @DisplayName("内部取消：confirmed=true → cancelled；false → cancel_failed（不假成功）")
    void internalCancelTarget() {
        assertEquals(HarnessJobState.CANCELLED, HarnessJobState.internalCancelTarget(true));
        assertEquals(HarnessJobState.CANCEL_FAILED, HarnessJobState.internalCancelTarget(false));
    }

    @Test
    @DisplayName("结果目标：只允许 succeeded/failed/timed_out/cancelled/cancel_failed/unknown")
    void resultTargets() {
        for (String target : List.of(HarnessJobState.SUCCEEDED, HarnessJobState.FAILED,
                HarnessJobState.TIMED_OUT, HarnessJobState.CANCELLED,
                HarnessJobState.CANCEL_FAILED, HarnessJobState.UNKNOWN)) {
            assertTrue(HarnessJobState.isResultTarget(target), target);
        }
        assertFalse(HarnessJobState.isResultTarget(HarnessJobState.RUNNING));
        assertFalse(HarnessJobState.isResultTarget(HarnessJobState.QUEUED));
        assertFalse(HarnessJobState.isResultTarget(HarnessJobState.CANCEL_REQUESTED));
        assertFalse(HarnessJobState.isResultTarget("bogus"));
        assertFalse(HarnessJobState.isResultTarget(null));
    }

    @Test
    @DisplayName("事件映射：9 个 job 事件；job_unknown semantic_key=null，其余 job:{id}:{state}")
    void eventMapping() {
        assertEquals(9, HarnessJobState.eventIndex().size());
        assertEquals("job_queued", HarnessJobState.eventName(HarnessJobState.QUEUED));
        assertEquals("job_started", HarnessJobState.eventName(HarnessJobState.RUNNING));
        assertEquals("job_cancel_requested",
                HarnessJobState.eventName(HarnessJobState.CANCEL_REQUESTED));
        assertEquals("job_unknown", HarnessJobState.eventName(HarnessJobState.UNKNOWN));
        assertNull(HarnessJobState.eventName("bogus"));

        String jobId = "6f0b7c9e-2a41-4d0b-9d3b-1b7a2c4e5f60";
        assertEquals("job:" + jobId + ":succeeded",
                HarnessJobState.semanticKey(jobId, HarnessJobState.SUCCEEDED));
        assertNull(HarnessJobState.semanticKey(jobId, HarnessJobState.UNKNOWN),
                "job_unknown 可重复发生，不分配 event_id");
    }

    @Test
    @DisplayName("终态幂等：同状态重复上报幂等，异状态不可逆")
    void terminalIdempotency() {
        assertTrue(HarnessJobState.isIdempotentResult(HarnessJobState.SUCCEEDED,
                HarnessJobState.SUCCEEDED));
        assertFalse(HarnessJobState.isIdempotentResult(HarnessJobState.SUCCEEDED,
                HarnessJobState.FAILED));
        assertFalse(HarnessJobState.isIdempotentResult(HarnessJobState.RUNNING,
                HarnessJobState.RUNNING));
    }
}