package com.verbot.skill.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.dto.response.AgentToolRef;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.AgentWorkflowSkill;
import com.verbot.agent.entity.WorkflowSkill;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.AgentWorkflowSkillMapper;
import com.verbot.agent.mapper.WorkflowSkillMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.callback.dedup.CallbackDedupStore;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.service.EventStore;
import com.verbot.skill.dto.request.CallbackSkillDraftRequest;
import com.verbot.skill.dto.response.SkillDraftItem;
import com.verbot.skill.entity.SkillDraft;
import com.verbot.skill.mapper.SkillDraftMapper;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import cn.dev33.satoken.stp.StpUtil;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.MockedStatic;
import org.mockito.Mockito;
import org.mockito.junit.jupiter.MockitoExtension;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.doAnswer;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * LA-3 / LA-12 技能草案审核流单元测试（纯 Mockito）。
 */
@ExtendWith(MockitoExtension.class)
class SkillDraftServiceTest {

    private static final long USER_ID = 7L;
    private static final long AGENT_ID = 3L;
    private static final long TASK_ID = 3001L;

    @Mock private SkillDraftMapper skillDraftMapper;
    @Mock private AgentMapper agentMapper;
    @Mock private TaskMapper taskMapper;
    @Mock private WorkflowSkillMapper workflowSkillMapper;
    @Mock private AgentWorkflowSkillMapper agentWorkflowSkillMapper;
    @Mock private AgentConfigAssembler agentConfigAssembler;
    @Mock private CallbackDedupStore callbackDedupStore;
    @Mock private EventStore eventStore;

    private final ObjectMapper objectMapper = new ObjectMapper();
    private SkillDraftService service;
    private MockedStatic<StpUtil> stpUtilMock;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, SkillDraft.class);
        TableInfoHelper.initTableInfo(assistant, WorkflowSkill.class);
        TableInfoHelper.initTableInfo(assistant, AgentWorkflowSkill.class);
    }

    @BeforeEach
    void setUp() {
        service = new SkillDraftService(skillDraftMapper, agentMapper, taskMapper,
                workflowSkillMapper, agentWorkflowSkillMapper, agentConfigAssembler,
                callbackDedupStore, eventStore, objectMapper);
        stpUtilMock = Mockito.mockStatic(StpUtil.class);
        lenient().when(StpUtil.getLoginIdAsLong()).thenReturn(USER_ID);
    }

    @AfterEach
    void tearDown() {
        if (stpUtilMock != null) {
            stpUtilMock.close();
        }
    }

    private static Agent agent() {
        Agent agent = new Agent();
        agent.setId(AGENT_ID);
        agent.setUserId(USER_ID);
        agent.setName("反思Agent");
        agent.setIsDeleted(false);
        return agent;
    }

    private static Task task(long id, long userId, long agentId) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(userId);
        task.setAgentId(agentId);
        task.setIsDeleted(0);
        return task;
    }

    private static CallbackSkillDraftRequest callbackRequest() {
        CallbackSkillDraftRequest request = new CallbackSkillDraftRequest();
        request.setTaskId(TASK_ID);
        request.setRunId("run-1");
        request.setUserId(USER_ID);
        request.setAgentId(AGENT_ID);
        request.setName("Weekly Report");
        request.setDescription("按周整理工作记录并输出报告");
        request.setTriggerText("生成本周周报");
        request.setWorkflow("1. 读取记录\n2. 汇总\n3. 输出");
        request.setConstraints("不得编造数据");
        request.setRequiredTools(List.of("file_read"));
        request.setEvidenceTaskIds(List.of(TASK_ID));
        request.setRequestId("req-skill-1");
        return request;
    }

    private static SkillDraft draft(long id, String status) {
        SkillDraft draft = new SkillDraft();
        draft.setId(id);
        draft.setUserId(USER_ID);
        draft.setAgentId(AGENT_ID);
        draft.setName("Weekly Report");
        draft.setDescription("按周整理工作记录并输出报告");
        draft.setTriggerText("生成本周周报");
        draft.setWorkflow("1. 读取记录\n2. 汇总\n3. 输出");
        draft.setConstraints("不得编造数据");
        draft.setRequiredTools("[\"file_read\"]");
        draft.setEvidenceTaskIds("[" + TASK_ID + "]");
        draft.setStatus(status);
        draft.setCreatedAt(LocalDateTime.of(2026, 12, 20, 10, 0));
        draft.setUpdatedAt(LocalDateTime.of(2026, 12, 20, 10, 0));
        return draft;
    }

    // ------------------------------------------------------------------
    // 回调创建
    // ------------------------------------------------------------------

    @Test
    @DisplayName("回调创建：落库 pending，写 skill_draft_created 事件（只含 ID/计数）")
    void createFromCallback_persistsPendingAndEmitsEvent() {
        when(agentMapper.selectById(AGENT_ID)).thenReturn(agent());
        when(taskMapper.selectById(TASK_ID)).thenReturn(task(TASK_ID, USER_ID, AGENT_ID));
        when(agentConfigAssembler.loadToolRefs(AGENT_ID))
                .thenReturn(List.of(new AgentToolRef(1L, "file_read", "读文件", "low")));
        when(callbackDedupStore.claim("skill_draft", "req-skill-1", TASK_ID)).thenReturn(true);
        doAnswer(invocation -> {
            SkillDraft inserted = invocation.getArgument(0);
            inserted.setId(88L);
            return 1;
        }).when(skillDraftMapper).insert(any(SkillDraft.class));

        Long id = service.createFromCallback(callbackRequest());

        assertEquals(88L, id);
        ArgumentCaptor<SkillDraft> draftCaptor = ArgumentCaptor.forClass(SkillDraft.class);
        verify(skillDraftMapper).insert(draftCaptor.capture());
        SkillDraft saved = draftCaptor.getValue();
        assertEquals(USER_ID, saved.getUserId());
        assertEquals(AGENT_ID, saved.getAgentId());
        assertEquals("pending", saved.getStatus());
        assertNull(saved.getApprovedSkillId());
        assertEquals("[\"file_read\"]", saved.getRequiredTools());
        assertEquals("[" + TASK_ID + "]", saved.getEvidenceTaskIds());
        assertNotNull(saved.getCreatedAt());

        ArgumentCaptor<EventStore.BusinessEvent> eventCaptor = ArgumentCaptor.forClass(EventStore.BusinessEvent.class);
        verify(eventStore).appendBusinessEvent(eventCaptor.capture());
        EventStore.BusinessEvent event = eventCaptor.getValue();
        assertEquals(TASK_ID, event.taskId());
        assertEquals("skill_draft_created", event.eventType());
        assertEquals("skill_draft:88:created", event.semanticKey());
        assertTrue(event.payloadJson().contains("\"draft_id\":88"));
        assertTrue(event.payloadJson().contains("\"required_tools_count\":1"));
        assertFalse(event.payloadJson().contains("Weekly Report"), "事件不得含草案正文");
        verify(workflowSkillMapper, never()).insert(any(WorkflowSkill.class));
    }

    @Test
    @DisplayName("required_tools 越界（不在 Agent 可用工具内）被拒，不落库不 claim")
    void createFromCallback_rejectsOutOfScopeTools() {
        when(agentMapper.selectById(AGENT_ID)).thenReturn(agent());
        when(taskMapper.selectById(TASK_ID)).thenReturn(task(TASK_ID, USER_ID, AGENT_ID));
        when(agentConfigAssembler.loadToolRefs(AGENT_ID))
                .thenReturn(List.of(new AgentToolRef(1L, "file_read", "读文件", "low")));
        CallbackSkillDraftRequest request = callbackRequest();
        request.setRequiredTools(List.of("file_read", "shell_exec"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.createFromCallback(request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(skillDraftMapper, never()).insert(any(SkillDraft.class));
        verify(callbackDedupStore, never()).claim(any(), any(), any());
    }

    @Test
    @DisplayName("归属校验：user_id/任务/来源任务不属于 Agent 所有者被拒")
    void createFromCallback_rejectsOwnershipMismatch() {
        when(agentMapper.selectById(AGENT_ID)).thenReturn(agent());
        CallbackSkillDraftRequest wrongUser = callbackRequest();
        wrongUser.setUserId(999L);
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.createFromCallback(wrongUser));
        assertEquals(ResultCode.FORBIDDEN.getCode(), ex.getCode());

        CallbackSkillDraftRequest wrongTask = callbackRequest();
        when(taskMapper.selectById(TASK_ID)).thenReturn(task(TASK_ID, 999L, AGENT_ID));
        BusinessException taskEx = assertThrows(BusinessException.class,
                () -> service.createFromCallback(wrongTask));
        assertEquals(ResultCode.FORBIDDEN.getCode(), taskEx.getCode());

        // 来源任务不属于当前用户
        CallbackSkillDraftRequest wrongEvidence = callbackRequest();
        wrongEvidence.setTaskId(null);
        wrongEvidence.setEvidenceTaskIds(List.of(TASK_ID));
        // 前面 stub 仍为 999L 用户
        BusinessException evidenceEx = assertThrows(BusinessException.class,
                () -> service.createFromCallback(wrongEvidence));
        assertEquals(ResultCode.FORBIDDEN.getCode(), evidenceEx.getCode());
        verify(skillDraftMapper, never()).insert(any(SkillDraft.class));
    }

    @Test
    @DisplayName("重复回调（callback_dedup 命中）幂等返回已有草案 id，不重复插入")
    void createFromCallback_duplicateIsIdempotent() {
        when(agentMapper.selectById(AGENT_ID)).thenReturn(agent());
        when(taskMapper.selectById(TASK_ID)).thenReturn(task(TASK_ID, USER_ID, AGENT_ID));
        when(agentConfigAssembler.loadToolRefs(AGENT_ID))
                .thenReturn(List.of(new AgentToolRef(1L, "file_read", "读文件", "low")));
        when(callbackDedupStore.claim("skill_draft", "req-skill-1", TASK_ID)).thenReturn(false);
        when(skillDraftMapper.selectOne(any())).thenReturn(draft(88L, "pending"));

        Long id = service.createFromCallback(callbackRequest());

        assertEquals(88L, id);
        verify(skillDraftMapper, never()).insert(any(SkillDraft.class));
        verify(eventStore, never()).appendBusinessEvent(any());
    }

    // ------------------------------------------------------------------
    // 审核：approve / reject
    // ------------------------------------------------------------------

    @Test
    @DisplayName("approve：同一事务生成 skills + agent_skills 并回写草案 approved")
    @SuppressWarnings("unchecked")
    void approve_createsSkillAndBindsAgent() {
        SkillDraft pending = draft(88L, "pending");
        SkillDraft approved = draft(88L, "approved");
        approved.setApprovedSkillId(77L);
        approved.setReviewedBy(USER_ID);
        approved.setReviewedAt(LocalDateTime.now());
        when(skillDraftMapper.selectOne(any())).thenReturn(pending, approved);
        when(workflowSkillMapper.selectCount(any())).thenReturn(0L);
        doAnswer(invocation -> {
            WorkflowSkill skill = invocation.getArgument(0);
            skill.setId(77L);
            return 1;
        }).when(workflowSkillMapper).insert(any(WorkflowSkill.class));
        doAnswer(invocation -> 1).when(agentWorkflowSkillMapper).insert(any(AgentWorkflowSkill.class));
        when(skillDraftMapper.update(isNull(), any())).thenReturn(1);

        SkillDraftItem item = service.approve(88L);

        assertEquals("approved", item.getStatus());
        assertEquals(77L, item.getApprovedSkillId());
        assertEquals("[\"file_read\"]", objectMapper.writeValueAsString(item.getRequiredTools()));
        assertEquals(List.of(TASK_ID), item.getEvidenceTaskIds());

        ArgumentCaptor<WorkflowSkill> skillCaptor = ArgumentCaptor.forClass(WorkflowSkill.class);
        verify(workflowSkillMapper).insert(skillCaptor.capture());
        WorkflowSkill skill = skillCaptor.getValue();
        assertEquals("weekly_report", skill.getSkillCode());
        assertEquals("Weekly Report", skill.getName());
        assertEquals("P1", skill.getPhase());
        assertTrue(skill.getIsActive());
        assertEquals("[\"file_read\"]", skill.getRequiredTools());

        ArgumentCaptor<AgentWorkflowSkill> relCaptor = ArgumentCaptor.forClass(AgentWorkflowSkill.class);
        verify(agentWorkflowSkillMapper).insert(relCaptor.capture());
        assertEquals(AGENT_ID, relCaptor.getValue().getAgentId());
        assertEquals(77L, relCaptor.getValue().getSkillId());

        ArgumentCaptor<Wrapper<SkillDraft>> wrapperCaptor = ArgumentCaptor.forClass(Wrapper.class);
        verify(skillDraftMapper).update(isNull(), wrapperCaptor.capture());
        LambdaUpdateWrapper<SkillDraft> update = (LambdaUpdateWrapper<SkillDraft>) wrapperCaptor.getValue();
        assertTrue(update.getSqlSet().contains("status"));
        assertTrue(update.getSqlSet().contains("approved_skill_id"));
        assertTrue(update.getSqlSet().contains("reviewed_by"));
        assertTrue(update.getParamNameValuePairs().containsValue("approved"));
        assertTrue(update.getParamNameValuePairs().containsValue(77L));
        assertTrue(update.getParamNameValuePairs().containsValue(USER_ID));
    }

    @Test
    @DisplayName("approve 冲突：skill_code 已存在时自动追加 _v2 后缀")
    @SuppressWarnings("unchecked")
    void approve_skillCodeConflictGetsSuffix() {
        SkillDraft pending = draft(88L, "pending");
        SkillDraft approved = draft(88L, "approved");
        approved.setApprovedSkillId(77L);
        when(skillDraftMapper.selectOne(any())).thenReturn(pending, approved);
        when(workflowSkillMapper.selectCount(any())).thenReturn(1L, 0L);
        doAnswer(invocation -> {
            WorkflowSkill skill = invocation.getArgument(0);
            skill.setId(77L);
            return 1;
        }).when(workflowSkillMapper).insert(any(WorkflowSkill.class));
        when(agentWorkflowSkillMapper.insert(any(AgentWorkflowSkill.class))).thenReturn(1);
        when(skillDraftMapper.update(isNull(), any())).thenReturn(1);

        service.approve(88L);

        ArgumentCaptor<WorkflowSkill> skillCaptor = ArgumentCaptor.forClass(WorkflowSkill.class);
        verify(workflowSkillMapper).insert(skillCaptor.capture());
        assertEquals("weekly_report_v2", skillCaptor.getValue().getSkillCode());
    }

    @Test
    @DisplayName("approve 幂等：已 approved 直接返回，不重复建 skills；rejected 不能 approve")
    @SuppressWarnings("unchecked")
    void approve_isIdempotentAndRejectsNonPending() {
        SkillDraft approved = draft(88L, "approved");
        approved.setApprovedSkillId(77L);
        when(skillDraftMapper.selectOne(any())).thenReturn(approved);
        SkillDraftItem item = service.approve(88L);
        assertEquals("approved", item.getStatus());
        verify(workflowSkillMapper, never()).insert(any(WorkflowSkill.class));
        verify(skillDraftMapper, never()).update(isNull(), any());

        Mockito.reset(skillDraftMapper);
        when(skillDraftMapper.selectOne(any())).thenReturn(draft(89L, "rejected"));
        BusinessException ex = assertThrows(BusinessException.class, () -> service.approve(89L));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(workflowSkillMapper, never()).insert(any(WorkflowSkill.class));
    }

    @Test
    @DisplayName("reject：只改草案状态，不生成 skills/agent_skills；重复 reject 幂等")
    @SuppressWarnings("unchecked")
    void reject_updatesStatusWithoutCreatingSkill() {
        SkillDraft pending = draft(88L, "pending");
        SkillDraft rejected = draft(88L, "rejected");
        rejected.setReviewedBy(USER_ID);
        rejected.setReviewedAt(LocalDateTime.now());
        when(skillDraftMapper.selectOne(any())).thenReturn(pending, rejected);
        when(skillDraftMapper.update(isNull(), any())).thenReturn(1);

        SkillDraftItem item = service.reject(88L);

        assertEquals("rejected", item.getStatus());
        assertNull(item.getApprovedSkillId());
        verify(workflowSkillMapper, never()).insert(any(WorkflowSkill.class));
        verify(agentWorkflowSkillMapper, never()).insert(any(AgentWorkflowSkill.class));
        ArgumentCaptor<Wrapper<SkillDraft>> wrapperCaptor = ArgumentCaptor.forClass(Wrapper.class);
        verify(skillDraftMapper).update(isNull(), wrapperCaptor.capture());
        LambdaUpdateWrapper<SkillDraft> update = (LambdaUpdateWrapper<SkillDraft>) wrapperCaptor.getValue();
        assertTrue(update.getParamNameValuePairs().containsValue("rejected"));

        Mockito.reset(skillDraftMapper);
        when(skillDraftMapper.selectOne(any())).thenReturn(rejected);
        SkillDraftItem again = service.reject(88L);
        assertEquals("rejected", again.getStatus());
        verify(skillDraftMapper, never()).update(isNull(), any());
    }

    @Test
    @DisplayName("listDrafts：owner-only + 默认 pending 过滤")
    @SuppressWarnings("unchecked")
    void listDrafts_filtersOwnerAndStatus() {
        when(skillDraftMapper.selectList(any())).thenReturn(List.of(draft(88L, "pending")));
        List<SkillDraftItem> items = service.listDrafts("pending");
        assertEquals(1, items.size());
        ArgumentCaptor<Wrapper<SkillDraft>> captor = ArgumentCaptor.forClass(Wrapper.class);
        verify(skillDraftMapper).selectList(captor.capture());
        assertTrue(captor.getValue().getSqlSegment().contains("user_id"));
        assertTrue(captor.getValue().getSqlSegment().contains("status"));
        assertEquals(ResultCode.PARAM_INVALID.getCode(),
                assertThrows(BusinessException.class, () -> service.listDrafts("bogus")).getCode());
    }
}
