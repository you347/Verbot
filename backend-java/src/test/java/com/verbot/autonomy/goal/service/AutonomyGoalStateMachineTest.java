package com.verbot.autonomy.goal.service;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * 目标状态机单元测试（K-J1）：迁移白名单、终态、幂等与事件名/语义键。
 *
 * <p>纯内存，不需要 MySQL；契约迁移集合以 {@code java-api.yaml} PATCH 描述为准。</p>
 */
class AutonomyGoalStateMachineTest {

    @Test
    @DisplayName("parse：只接受 4 个枚举值（trim/大小写宽容），非法返回 null")
    void parseOnlyKnownStatuses() {
        assertEquals(AutonomyGoalStatus.ACTIVE, AutonomyGoalStatus.parse("active"));
        assertEquals(AutonomyGoalStatus.PAUSED, AutonomyGoalStatus.parse("  PAUSED "));
        assertEquals(AutonomyGoalStatus.ACHIEVED, AutonomyGoalStatus.parse("achieved"));
        assertEquals(AutonomyGoalStatus.ABANDONED, AutonomyGoalStatus.parse("abandoned"));
        assertNull(AutonomyGoalStatus.parse("done"));
        assertNull(AutonomyGoalStatus.parse(""));
        assertNull(AutonomyGoalStatus.parse(null));
    }

    @Test
    @DisplayName("终态：achieved/abandoned 不可离开；active/paused 可迁移")
    void terminalStates() {
        assertTrue(AutonomyGoalStatus.ACHIEVED.isTerminal());
        assertTrue(AutonomyGoalStatus.ABANDONED.isTerminal());
        assertFalse(AutonomyGoalStatus.ACTIVE.isTerminal());
        assertFalse(AutonomyGoalStatus.PAUSED.isTerminal());
    }

    @Test
    @DisplayName("允许的迁移：active→paused/achieved/abandoned；paused→active/abandoned；同状态幂等")
    void allowedTransitions() {
        assertTrue(AutonomyGoalStatus.canTransition(AutonomyGoalStatus.ACTIVE,
                AutonomyGoalStatus.PAUSED));
        assertTrue(AutonomyGoalStatus.canTransition(AutonomyGoalStatus.ACTIVE,
                AutonomyGoalStatus.ACHIEVED));
        assertTrue(AutonomyGoalStatus.canTransition(AutonomyGoalStatus.ACTIVE,
                AutonomyGoalStatus.ABANDONED));
        assertTrue(AutonomyGoalStatus.canTransition(AutonomyGoalStatus.PAUSED,
                AutonomyGoalStatus.ACTIVE));
        assertTrue(AutonomyGoalStatus.canTransition(AutonomyGoalStatus.PAUSED,
                AutonomyGoalStatus.ABANDONED));
        for (AutonomyGoalStatus status : AutonomyGoalStatus.values()) {
            assertTrue(AutonomyGoalStatus.canTransition(status, status), "相同状态必须幂等");
        }
    }

    @Test
    @DisplayName("非法迁移：paused→achieved、终态→任何其它状态")
    void rejectedTransitions() {
        assertFalse(AutonomyGoalStatus.canTransition(AutonomyGoalStatus.PAUSED,
                AutonomyGoalStatus.ACHIEVED));
        assertFalse(AutonomyGoalStatus.canTransition(AutonomyGoalStatus.ACHIEVED,
                AutonomyGoalStatus.ACTIVE));
        assertFalse(AutonomyGoalStatus.canTransition(AutonomyGoalStatus.ACHIEVED,
                AutonomyGoalStatus.PAUSED));
        assertFalse(AutonomyGoalStatus.canTransition(AutonomyGoalStatus.ABANDONED,
                AutonomyGoalStatus.ACTIVE));
        assertFalse(AutonomyGoalStatus.canTransition(AutonomyGoalStatus.ABANDONED,
                AutonomyGoalStatus.ACHIEVED));
        assertFalse(AutonomyGoalStatus.canTransition(null, AutonomyGoalStatus.ACTIVE));
    }

    @Test
    @DisplayName("事件名：状态迁移映射 4 个 goal_*，相同状态返回 null")
    void eventNames() {
        assertEquals("goal_paused", AutonomyGoalStatus.eventName(
                AutonomyGoalStatus.ACTIVE, AutonomyGoalStatus.PAUSED));
        assertEquals("goal_resumed", AutonomyGoalStatus.eventName(
                AutonomyGoalStatus.PAUSED, AutonomyGoalStatus.ACTIVE));
        assertEquals("goal_achieved", AutonomyGoalStatus.eventName(
                AutonomyGoalStatus.ACTIVE, AutonomyGoalStatus.ACHIEVED));
        assertEquals("goal_abandoned", AutonomyGoalStatus.eventName(
                AutonomyGoalStatus.PAUSED, AutonomyGoalStatus.ABANDONED));
        assertNull(AutonomyGoalStatus.eventName(
                AutonomyGoalStatus.PAUSED, AutonomyGoalStatus.PAUSED));
        assertThrows(IllegalArgumentException.class, () -> AutonomyGoalStatus.eventName(
                AutonomyGoalStatus.ACHIEVED, AutonomyGoalStatus.ACTIVE));
    }

    @Test
    @DisplayName("语义键：goal:{id}:paused/resumed/achieved/abandoned")
    void semanticKeys() {
        assertEquals("goal:42:paused",
                AutonomyGoalStatus.semanticKey(42L, AutonomyGoalStatus.PAUSED));
        assertEquals("goal:42:resumed",
                AutonomyGoalStatus.semanticKey(42L, AutonomyGoalStatus.ACTIVE));
        assertEquals("goal:42:achieved",
                AutonomyGoalStatus.semanticKey(42L, AutonomyGoalStatus.ACHIEVED));
        assertEquals("goal:42:abandoned",
                AutonomyGoalStatus.semanticKey(42L, AutonomyGoalStatus.ABANDONED));
    }
}