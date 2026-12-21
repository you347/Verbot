package com.verbot.learning.service;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventData;
import com.verbot.autonomy.inbox.dto.InternalAutonomyInboxEventRequest;
import com.verbot.autonomy.inbox.service.AutonomyInboxService;
import com.verbot.autonomy.policy.dto.AutonomyPolicyView;
import com.verbot.autonomy.policy.service.AutonomyPolicyService;
import com.verbot.learning.dto.CallbackReflectProposalAction;
import com.verbot.learning.dto.CallbackReflectProposalsRequest;
import com.verbot.learning.dto.ReflectProposalsData;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.test.util.ReflectionTestUtils;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

@ExtendWith(MockitoExtension.class)
class LearningAutonomyProposalServiceTest {

    @Mock
    private TaskMapper taskMapper;
    @Mock
    private AutonomyPolicyService policyService;
    @Mock
    private AutonomyInboxService inboxService;

    private AutonomyProperties properties;
    private LearningAutonomyProposalService service;

    @BeforeEach
    void setUp() {
        properties = new AutonomyProperties();
        properties.setEnabled(true);
        service = new LearningAutonomyProposalService(taskMapper, policyService, inboxService, properties);
        ReflectionTestUtils.setField(service, "proposalsEnabled", true);
        ReflectionTestUtils.setField(service, "proposalTimeoutHours", 24);
    }

    private static Task task(long id, long userId, long agentId) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(userId);
        task.setAgentId(agentId);
        task.setIsDeleted(0);
        return task;
    }

    private static CallbackReflectProposalAction action(String title, String description) {
        CallbackReflectProposalAction action = new CallbackReflectProposalAction();
        action.setTitle(title);
        action.setDescription(description);
        return action;
    }

    private static CallbackReflectProposalsRequest request(String title) {
        CallbackReflectProposalsRequest request = new CallbackReflectProposalsRequest();
        request.setTaskId(10L);
        request.setRunId("run-1");
        request.setUserId(7L);
        request.setAgentId(3L);
        request.setActions(List.of(action(title, "说明")));
        return request;
    }

    private static AutonomyPolicyView policy(String level, boolean enabled) {
        return new AutonomyPolicyView(null, "user", null, level, null, null, null,
                enabled, 0, null, null);
    }

    @Test
    @DisplayName("默认关闭：返回 disabled，零 DB/inbox 写入")
    void disabled_by_default() {
        ReflectionTestUtils.setField(service, "proposalsEnabled", false);

        ReflectProposalsData data = service.handleProposals(request("补充下周计划"));

        assertTrue(data.isDisabled());
        assertEquals(0, data.getCreated());
        assertEquals("proposals_disabled", data.getReason());
        verifyNoInteractions(taskMapper, policyService, inboxService);
    }

    @Test
    @DisplayName("autonomy 总开关关闭：返回 autonomy_disabled")
    void autonomy_disabled() {
        properties.setEnabled(false);
        ReflectProposalsData data = service.handleProposals(request("补充下周计划"));
        assertTrue(data.isDisabled());
        assertEquals("autonomy_disabled", data.getReason());
        verifyNoInteractions(taskMapper, policyService, inboxService);
    }

    @Test
    @DisplayName("受 agent_policies 约束：策略暂停/L0 不生成提案")
    void policy_gates_proposals() {
        when(taskMapper.selectById(10L)).thenReturn(task(10L, 7L, 3L));
        when(policyService.get(7L)).thenReturn(policy("L2", false));
        ReflectProposalsData paused = service.handleProposals(request("补充下周计划"));
        assertEquals(0, paused.getCreated());
        assertEquals(1, paused.getSkipped());
        assertEquals("policy_disabled", paused.getReason());

        when(policyService.get(7L)).thenReturn(policy("L0", true));
        ReflectProposalsData blocked = service.handleProposals(request("补充下周计划"));
        assertEquals(0, blocked.getCreated());
        assertEquals("autonomy_level_blocked", blocked.getReason());
        verifyNoInteractions(inboxService);
    }

    @Test
    @DisplayName("开启且策略允许：生成 proposal 事件（risk=high、带 expires_at、source=reflect）")
    void creates_pending_proposal_with_expiry() {
        when(taskMapper.selectById(10L)).thenReturn(task(10L, 7L, 3L));
        when(policyService.get(7L)).thenReturn(policy("L2", true));
        when(inboxService.createEvent(any())).thenReturn(new InternalAutonomyInboxEventData(false, null));

        ReflectProposalsData data = service.handleProposals(request("补充下周计划"));

        assertFalse(data.isDisabled());
        assertEquals(1, data.getCreated());
        assertEquals(0, data.getSkipped());
        ArgumentCaptor<InternalAutonomyInboxEventRequest> captor =
                ArgumentCaptor.forClass(InternalAutonomyInboxEventRequest.class);
        verify(inboxService).createEvent(captor.capture());
        InternalAutonomyInboxEventRequest event = captor.getValue();
        assertEquals(7L, event.getUserId());
        assertEquals("proposal", event.getEventType());
        assertEquals("reflect", event.getSource());
        assertEquals("reflect:10:run-1:0", event.getSourceId());
        Map<String, Object> payload = event.getPayloadJson();
        assertEquals("high", payload.get("risk"));
        assertEquals("补充下周计划", payload.get("summary"));
        assertEquals(10L, payload.get("task_id"));
        assertNotNull(payload.get("expires_at"));
        @SuppressWarnings("unchecked")
        Map<String, Object> actionPayload = (Map<String, Object>) payload.get("action");
        assertEquals("说明", actionPayload.get("description"));
    }

    @Test
    @DisplayName("幂等/空标题：去重计入 skipped，不抛异常")
    void dedup_and_invalid_title() {
        when(taskMapper.selectById(10L)).thenReturn(task(10L, 7L, 3L));
        when(policyService.get(7L)).thenReturn(policy("L1", true));
        when(inboxService.createEvent(any())).thenReturn(new InternalAutonomyInboxEventData(true, null));
        CallbackReflectProposalsRequest request = request("补充下周计划");

        ReflectProposalsData data = service.handleProposals(request);
        assertEquals(0, data.getCreated());
        assertEquals(1, data.getSkipped());

        CallbackReflectProposalsRequest emptyTitle = request(" ");
        ReflectProposalsData skipped = service.handleProposals(emptyTitle);
        assertEquals(0, skipped.getCreated());
        assertEquals(1, skipped.getSkipped());
        verify(inboxService, times(1)).createEvent(any());
    }
}
