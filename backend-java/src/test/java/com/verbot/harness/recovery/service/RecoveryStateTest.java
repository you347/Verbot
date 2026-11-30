package com.verbot.harness.recovery.service;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 恢复状态机纯单元测试（H3-01）：不依赖 DB，钉住迁移矩阵/终态/claim 口径。
 */
class RecoveryStateTest {

    @Test
    @DisplayName("主链合法：pending→claimed 只能 claim；claimed→dispatching→running→succeeded")
    void happyPathTransitions() {
        assertTrue(RecoveryState.isClaimable(RecoveryState.PENDING));
        assertTrue(RecoveryState.canTransition(RecoveryState.CLAIMED, RecoveryState.DISPATCHING));
        assertTrue(RecoveryState.canTransition(RecoveryState.DISPATCHING, RecoveryState.RUNNING));
        assertTrue(RecoveryState.canTransition(RecoveryState.RUNNING, RecoveryState.SUCCEEDED));
        // pending → claimed 不在普通迁移矩阵内（必须走 CAS claim）
        assertFalse(RecoveryState.canTransition(RecoveryState.PENDING, RecoveryState.CLAIMED));
        assertFalse(RecoveryState.canTransition(RecoveryState.PENDING, RecoveryState.RUNNING));
        assertFalse(RecoveryState.canTransition(RecoveryState.CLAIMED, RecoveryState.SUCCEEDED));
        assertFalse(RecoveryState.canTransition(RecoveryState.DISPATCHING, RecoveryState.SUCCEEDED));
    }

    @Test
    @DisplayName("旁路：非终态均可 failed/cancelled；pending 也可在 claim 前失败/取消")
    void bypassTransitions() {
        for (String from : List.of(RecoveryState.PENDING, RecoveryState.CLAIMED,
                RecoveryState.DISPATCHING, RecoveryState.RUNNING)) {
            assertTrue(RecoveryState.canTransition(from, RecoveryState.FAILED), from);
            assertTrue(RecoveryState.canTransition(from, RecoveryState.CANCELLED), from);
        }
    }

    @Test
    @DisplayName("终态不可回退：succeeded/failed/cancelled 没有任何出边")
    void terminalNoOutgoing() {
        assertTrue(RecoveryState.isTerminal(RecoveryState.SUCCEEDED));
        assertTrue(RecoveryState.isTerminal(RecoveryState.FAILED));
        assertTrue(RecoveryState.isTerminal(RecoveryState.CANCELLED));
        for (String terminal : RecoveryState.TERMINAL) {
            for (String target : RecoveryState.ALL) {
                if (!terminal.equals(target)) {
                    assertFalse(RecoveryState.canTransition(terminal, target),
                            terminal + " -> " + target);
                }
            }
        }
        assertFalse(RecoveryState.canTransition(RecoveryState.PENDING, RecoveryState.SUCCEEDED));
        assertFalse(RecoveryState.canTransition("bogus", RecoveryState.RUNNING));
        assertFalse(RecoveryState.canTransition(null, RecoveryState.RUNNING));
    }

    @Test
    @DisplayName("状态集合：7 个合法状态；非终态=ACTIVE；未知/null 不算活跃")
    void stateSets() {
        assertEquals(Set.of("pending", "claimed", "dispatching", "running", "succeeded", "failed",
                "cancelled"), RecoveryState.ALL);
        assertEquals(7, RecoveryState.all().size());
        for (String active : List.of(RecoveryState.PENDING, RecoveryState.CLAIMED,
                RecoveryState.DISPATCHING, RecoveryState.RUNNING)) {
            assertTrue(RecoveryState.isActive(active), active);
            assertFalse(RecoveryState.isTerminal(active), active);
        }
        for (String terminal : RecoveryState.TERMINAL) {
            assertFalse(RecoveryState.isActive(terminal), terminal);
        }
        assertFalse(RecoveryState.isKnown(null));
        assertFalse(RecoveryState.isKnown("unknown"));
    }
}