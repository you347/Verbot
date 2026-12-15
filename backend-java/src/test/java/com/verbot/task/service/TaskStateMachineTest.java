package com.verbot.task.service;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

/**
 * 任务状态机单测：覆盖终态收敛、幂等、人工重试例外与旧协议回调迁移白名单。
 */
class TaskStateMachineTest {

    @Test
    void knownTerminalAndActiveStatuses() {
        assertTrue(TaskStateMachine.isKnownStatus("created"));
        assertTrue(TaskStateMachine.isKnownStatus("cancelled"));
        assertFalse(TaskStateMachine.isKnownStatus("unknown"));
        assertFalse(TaskStateMachine.isKnownStatus(null));

        assertTrue(TaskStateMachine.isTerminal("done"));
        assertTrue(TaskStateMachine.isTerminal("error"));
        assertTrue(TaskStateMachine.isTerminal("cancelled"));
        assertFalse(TaskStateMachine.isTerminal("executing"));

        assertTrue(TaskStateMachine.isActive("executing"));
        assertFalse(TaskStateMachine.isActive("done"));
        assertFalse(TaskStateMachine.ACTIVE_STATUSES.contains("cancelled"));
        assertFalse(TaskStateMachine.CALLBACK_STATUSES.contains("created"));
    }

    @Test
    void terminalStatusesAbsorbNonTerminalConvergence() {
        for (String from : TaskStateMachine.ACTIVE_STATUSES) {
            assertTrue(TaskStateMachine.canTransition(from, "cancelled"), from);
            assertTrue(TaskStateMachine.canTransition(from, "done"), from);
            assertTrue(TaskStateMachine.canTransition(from, "error"), from);
        }
    }

    @Test
    void terminalStatusesNeverReturnToNonTerminalExceptRetryFromError() {
        for (String from : new String[] {"done", "error", "cancelled"}) {
            assertTrue(TaskStateMachine.canTransition(from, from));
            assertFalse(TaskStateMachine.canTransition(from, "planning"), from);
        }
        assertFalse(TaskStateMachine.canTransition("done", "executing"));
        assertFalse(TaskStateMachine.canTransition("cancelled", "executing"));
        // 人工重试例外：仅 error 可回到 retrying/executing
        assertTrue(TaskStateMachine.canTransition("error", "retrying"));
        assertTrue(TaskStateMachine.canTransition("error", "executing"));
        assertFalse(TaskStateMachine.canTransition("done", "retrying"));
        assertFalse(TaskStateMachine.canTransition("cancelled", "retrying"));
    }

    @Test
    void nonTerminalTransitionsFollowLegacyWhitelist() {
        assertTrue(TaskStateMachine.canTransition("created", "executing"));
        assertTrue(TaskStateMachine.canTransition("planning", "executing"));
        assertTrue(TaskStateMachine.canTransition("executing", "waiting_input"));
        assertTrue(TaskStateMachine.canTransition("waiting_input", "executing"));
        assertFalse(TaskStateMachine.canTransition("executing", "planning"));
        assertFalse(TaskStateMachine.canTransition("paused", "planning"));
        assertFalse(TaskStateMachine.canTransition("waiting_input", "paused"));
    }

    @Test
    void legacyCallbackGuardMatchesWhitelist() {
        assertTrue(TaskStateMachine.isLegacyTransitionAllowed("executing", "done"));
        // 终态同状态幂等由 CallbackServiceImpl 单独处理，本白名单不放行终态间迁移
        assertFalse(TaskStateMachine.isLegacyTransitionAllowed("cancelled", "cancelled"));
        assertFalse(TaskStateMachine.isLegacyTransitionAllowed("done", "error"));
        assertFalse(TaskStateMachine.isLegacyTransitionAllowed("executing", "planning"));
        assertFalse(TaskStateMachine.isLegacyTransitionAllowed(null, "executing"));
    }
}
