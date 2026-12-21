package com.verbot.autonomy.inbox.service;

import com.verbot.autonomy.event.AgentEventStore;
import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.inbox.dto.AutonomyInboxDecisionRequest;
import com.verbot.autonomy.inbox.entity.AgentInbox;
import com.verbot.autonomy.inbox.mapper.AgentInboxMapper;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class AutonomyInboxExpiryTest {

    @Mock
    private AgentInboxMapper mapper;
    @Mock
    private AgentEventStore agentEventStore;

    private AutonomyInboxService service;

    @BeforeEach
    void setUp() {
        AutonomyProperties properties = new AutonomyProperties();
        service = new AutonomyInboxService(mapper, agentEventStore, properties, new ObjectMapper());
    }

    private static AgentInbox proposal(LocalDateTime now, String expiresAt) {
        AgentInbox row = new AgentInbox();
        row.setId(1L);
        row.setUserId(7L);
        row.setEventType("proposal");
        row.setSource("reflect");
        row.setSourceId("reflect:10:run-1:0");
        row.setPayloadJson("{\"risk\":\"high\",\"summary\":\"补充下周计划\",\"expires_at\":\""
                + expiresAt + "\"}");
        row.setStatus("pending");
        row.setAvailableAt(now.minusHours(1));
        row.setCreatedAt(now.minusHours(2));
        row.setUpdatedAt(now.minusHours(2));
        return row;
    }

    @Test
    @DisplayName("定时清理：expires_at 已过的 pending 提案 → dropped + decision=reject/approval_timeout")
    void expireTimedOutProposals_dropsExpired() {
        LocalDateTime now = LocalDateTime.of(2026, 12, 21, 10, 0);
        AgentInbox row = proposal(now, "2026-12-20T10:00:00");
        when(mapper.selectPendingProposals(100)).thenReturn(List.of(row));
        when(mapper.applyDecision(eq(1L), eq(7L), eq("pending"), eq("dropped"),
                eq(row.getAvailableAt()), anyString(), eq(now))).thenReturn(1);

        int expired = service.expireTimedOutProposals(now);

        assertEquals(1, expired);
        verify(agentEventStore).append(eq(7L), eq("inbox_decided"), anyString(),
                eq("inbox:1:decided:reject"), isNull(), eq(1L), isNull());
    }

    @Test
    @DisplayName("用户决策：超时提案按拒绝关闭并返回 409 AUTONOMY_INBOX_EXPIRED")
    void decide_expiredProposal_rejected() {
        LocalDateTime now = LocalDateTime.now();
        AgentInbox row = proposal(now, now.minusMinutes(1).toString());
        when(mapper.selectOwnedForUpdate(1L, 7L)).thenReturn(row);
        when(mapper.applyDecision(eq(1L), eq(7L), eq("pending"), eq("dropped"),
                any(), anyString(), any())).thenReturn(1);
        AutonomyInboxDecisionRequest request = new AutonomyInboxDecisionRequest();
        request.setDecision("approve");

        AutonomyInboxException ex = assertThrows(AutonomyInboxException.class,
                () -> service.decide(7L, "1", request));

        assertEquals("AUTONOMY_INBOX_EXPIRED", ex.getReasonCode());
        verify(agentEventStore).append(eq(7L), eq("inbox_decided"), anyString(),
                eq("inbox:1:decided:reject"), isNull(), eq(1L), isNull());
    }
}
