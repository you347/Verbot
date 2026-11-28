package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.Wrapper;
import com.baomidou.mybatisplus.core.conditions.update.LambdaUpdateWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.TaskInputPayload;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.AesUtils;
import com.verbot.task.dto.TaskPlanStep;
import com.verbot.task.dto.request.PlanDecisionPayload;
import com.verbot.task.dto.request.TaskConfirmRequest;
import com.verbot.task.dto.response.TaskActionData;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;
import com.verbot.user.mapper.UserSettingMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * R-02 计划决策（confirm decision）单测（纯 Mockito）。
 *
 * <p>钉住：</p>
 * <ul>
 *   <li>approve/edit：先校验 expected_plan_hash，再调 Python plan-decision，成功后推进 executing；</li>
 *   <li>陈旧 hash / 缺失 hash → {@link PlanStaleException}（409 plan_stale），不调 Python、不写状态；</li>
 *   <li>reject：调 plan-decision(reject) → cancelled + error_message=user_rejected_plan，**不调 stop**；</li>
 *   <li>edit：先带 plan_version 校验覆盖计划（hash/version 同源 +1），再决策；</li>
 *   <li>旧请求（无 decision）保留旧路径：文本 confirm（V-6）。</li>
 * </ul>
 */
@ExtendWith(MockitoExtension.class)
class TaskPlanDecisionTest {

    private static final String SESSION_ID = "session-r02";

    private static final String OLD_HASH =
            "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa";

    private static final String NEW_JSON =
            "[{\"order\":1,\"description\":\"只读搜索\",\"tool\":\"file_search\"},"
                    + "{\"order\":2,\"description\":\"汇总\",\"tool\":\"none\"}]";

    @Mock
    private TaskMapper taskMapper;
    @Mock
    private TaskStepMapper taskStepMapper;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private ApiKeyMapper apiKeyMapper;
    @Mock
    private PythonInternalClient pythonInternalClient;
    @Mock
    private AesUtils aesUtils;
    @Mock
    private AgentConfigAssembler agentConfigAssembler;
    @Mock
    private ObjectMapper objectMapper;
    @Mock
    private UserSettingMapper userSettingMapper;
    @Mock
    private JdbcTemplate jdbcTemplate;
    @Mock
    private TaskRunService taskRunService;
    @Mock
    private TaskMandateService taskMandateService;
    @Mock
    private TaskDispatchLimiter taskDispatchLimiter;
    @Mock
    private TaskStageService taskStageService;
    @Mock
    private PlanDecisionPythonClient planDecisionPythonClient;

    private TaskWriteTxService taskWriteTxService;

    private TaskServiceImpl service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
    }

    @BeforeEach
    void setUp() {
        taskWriteTxService = new TaskWriteTxService(taskMapper, taskRunService, taskMandateService,
                taskDispatchLimiter, jdbcTemplate);
        service = new TaskServiceImpl(taskMapper, taskStepMapper, agentMapper, apiKeyMapper,
                pythonInternalClient, aesUtils, agentConfigAssembler, objectMapper,
                userSettingMapper, jdbcTemplate, taskRunService, taskMandateService,
                taskDispatchLimiter, taskStageService, taskWriteTxService,
                WorkspacePathGuard.defaults());
        service.setPlanDecisionPythonClient(planDecisionPythonClient);
        lenient().when(taskMandateService.assertActive(anyLong())).thenReturn(
                new TaskMandateService.Mandate(900L, Map.of(), "pv", null));
    }

    private Task task(long id, String status, String planJson, String planHash, Integer planVersion) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(1L);
        task.setAgentId(5L);
        task.setSessionId(SESSION_ID);
        task.setStatus(status);
        task.setCommandMode("plan");
        task.setInputText("帮我梳理目录");
        task.setPlanSteps(planJson);
        task.setPlanHash(planHash);
        task.setPlanVersion(planVersion);
        task.setCreatedAt(LocalDateTime.now());
        return task;
    }

    private Task planTask() {
        return task(70L, "waiting_input",
                "[{\"order\":1,\"description\":\"旧计划\",\"tool\":\"file_read\"}]", OLD_HASH, 1);
    }

    private TaskConfirmRequest request(String decision, String expectedHash, Boolean confirmed) {
        TaskConfirmRequest request = new TaskConfirmRequest();
        request.setConfirmed(confirmed);
        request.setDecision(decision);
        request.setExpectedPlanHash(expectedHash);
        return request;
    }

    @Test
    @DisplayName("approve：hash 匹配 → 调 plan-decision(approve) 并推进 executing")
    void approve_matchingHash_advancesExecuting() {
        when(taskMapper.selectOne(any())).thenReturn(planTask());
        when(taskMapper.update(isNull(), any())).thenReturn(1);

        TaskActionData data = service.confirm(1L, 70L, request("approve", OLD_HASH, true));

        assertEquals("executing", data.getStatus());
        ArgumentCaptor<PlanDecisionPayload> payload = ArgumentCaptor.forClass(PlanDecisionPayload.class);
        verify(planDecisionPythonClient).submitPlanDecision(eq(70L), payload.capture());
        assertEquals("approve", payload.getValue().getDecision());
        assertEquals(OLD_HASH, payload.getValue().getExpectedPlanHash());
        assertEquals(SESSION_ID, payload.getValue().getSessionId());
        verify(pythonInternalClient, never()).submitTaskInput(anyLong(), any());
    }

    @Test
    @DisplayName("approve：陈旧 hash → PlanStaleException（409 plan_stale），不调 Python、不写库")
    void approve_staleHash_rejected() {
        when(taskMapper.selectOne(any())).thenReturn(planTask());

        PlanStaleException ex = assertThrows(PlanStaleException.class,
                () -> service.confirm(1L, 70L, request("approve", "deadbeef", true)));

        assertTrue(ex.getMessage().contains("计划已更新"));
        verify(planDecisionPythonClient, never()).submitPlanDecision(anyLong(), any());
        verify(taskMapper, never()).update(isNull(), any());
    }

    @Test
    @DisplayName("approve：任务有 hash 但请求缺 expected_plan_hash → 按陈旧拒绝（不能绕过确认）")
    void approve_missingHash_rejected() {
        when(taskMapper.selectOne(any())).thenReturn(planTask());

        assertThrows(PlanStaleException.class,
                () -> service.confirm(1L, 70L, request("approve", null, true)));
        verify(planDecisionPythonClient, never()).submitPlanDecision(anyLong(), any());
    }

    @Test
    @DisplayName("approve：旧任务无 plan_hash → 跳过校验（不回填假 hash）")
    void approve_legacyTaskWithoutHashSkipsCheck() {
        when(taskMapper.selectOne(any())).thenReturn(task(71L, "planning", null, null, null));
        when(taskMapper.update(isNull(), any())).thenReturn(1);

        TaskActionData data = service.confirm(1L, 71L, request("approve", null, true));

        assertEquals("executing", data.getStatus());
        verify(planDecisionPythonClient).submitPlanDecision(eq(71L), any());
    }

    @Test
    @DisplayName("reject：调 plan-decision(reject) → cancelled + user_rejected_plan，不调 stop")
    void reject_cancelsWithoutStop() {
        when(taskMapper.selectOne(any())).thenReturn(planTask());
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskConfirmRequest request = request("reject", OLD_HASH, false);
        request.setInstruction("不需要执行");

        TaskActionData data = service.confirm(1L, 70L, request);

        assertEquals("cancelled", data.getStatus());
        ArgumentCaptor<PlanDecisionPayload> payload = ArgumentCaptor.forClass(PlanDecisionPayload.class);
        verify(planDecisionPythonClient).submitPlanDecision(eq(70L), payload.capture());
        assertEquals("reject", payload.getValue().getDecision());
        assertEquals("不需要执行", payload.getValue().getInstruction());
        verify(pythonInternalClient, never()).stopTask(anyLong(), any());

        @SuppressWarnings("unchecked")
        ArgumentCaptor<Wrapper<Task>> wrapper = ArgumentCaptor.forClass(Wrapper.class);
        verify(taskMapper).update(isNull(), wrapper.capture());
        LambdaUpdateWrapper<Task> update = (LambdaUpdateWrapper<Task>) wrapper.getValue();
        assertTrue(update.getParamNameValuePairs().containsValue(TaskServiceImpl.USER_REJECTED_PLAN),
                "拒绝计划必须写 error_message=user_rejected_plan");
    }

    @Test
    @DisplayName("edit：先带版本覆盖计划（hash 用同一 JSON 重算）再调 plan-decision(edit)")
    void edit_updatesPlanThenDecides() {
        when(taskMapper.selectOne(any())).thenReturn(planTask());
        when(objectMapper.writeValueAsString(any())).thenReturn(NEW_JSON);
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskConfirmRequest request = request("edit", OLD_HASH, true);
        request.setModifiedSteps(List.of(
                new TaskPlanStep(1, "只读搜索", "file_search"),
                new TaskPlanStep(2, "汇总", "none")));

        TaskActionData data = service.confirm(1L, 70L, request);

        assertEquals("executing", data.getStatus());
        ArgumentCaptor<PlanDecisionPayload> payload = ArgumentCaptor.forClass(PlanDecisionPayload.class);
        verify(planDecisionPythonClient).submitPlanDecision(eq(70L), payload.capture());
        assertEquals("edit", payload.getValue().getDecision());
        assertEquals(2, payload.getValue().getPlanSteps().size());
        String expectedNewHash = PlanHashSupport.sha256Hex(NEW_JSON);
        assertNotNull(expectedNewHash);
        assertEquals(expectedNewHash, payload.getValue().getExpectedPlanHash(),
                "编辑后必须以新计划的 hash 作为 plan-decision 的 expected_plan_hash");
        verify(pythonInternalClient, never()).submitTaskInput(anyLong(), any());
    }

    @Test
    @DisplayName("approve + modified_steps：等价先改后批（仍以 approve 下发）")
    void approve_withModifiedStepsEditsThenApproves() {
        when(taskMapper.selectOne(any())).thenReturn(planTask());
        when(objectMapper.writeValueAsString(any())).thenReturn(NEW_JSON);
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskConfirmRequest request = request("approve", OLD_HASH, true);
        request.setModifiedSteps(List.of(new TaskPlanStep(1, "只读搜索", "file_search")));

        service.confirm(1L, 70L, request);

        ArgumentCaptor<PlanDecisionPayload> payload = ArgumentCaptor.forClass(PlanDecisionPayload.class);
        verify(planDecisionPythonClient).submitPlanDecision(eq(70L), payload.capture());
        assertEquals("approve", payload.getValue().getDecision());
        assertEquals(1, payload.getValue().getPlanSteps().size());
    }

    @Test
    @DisplayName("edit：未带 modified_steps → 40001，不调 Python")
    void edit_withoutStepsRejected() {
        when(taskMapper.selectOne(any())).thenReturn(planTask());

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.confirm(1L, 70L, request("edit", OLD_HASH, true)));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(planDecisionPythonClient, never()).submitPlanDecision(anyLong(), any());
    }

    @Test
    @DisplayName("reject + modified_steps → 40001（拒绝时不能改计划）")
    void reject_withModifiedStepsRejected() {
        when(taskMapper.selectOne(any())).thenReturn(planTask());
        TaskConfirmRequest request = request("reject", OLD_HASH, false);
        request.setModifiedSteps(List.of(new TaskPlanStep(1, "一步", "none")));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.confirm(1L, 70L, request));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("decision 非法 → 40001")
    void invalidDecisionRejected() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.confirm(1L, 70L, request("revise", OLD_HASH, true)));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("旧请求（无 decision）：保留文本确认路径（V-6）")
    void legacyConfirmWithoutDecision_usesTextPath() {
        when(taskMapper.selectOne(any())).thenReturn(planTask());
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskConfirmRequest request = new TaskConfirmRequest();
        request.setConfirmed(true);

        TaskActionData data = service.confirm(1L, 70L, request);

        assertEquals("executing", data.getStatus());
        ArgumentCaptor<TaskInputPayload> payload = ArgumentCaptor.forClass(TaskInputPayload.class);
        verify(pythonInternalClient).submitTaskInput(eq(70L), payload.capture());
        assertEquals("确认执行计划", payload.getValue().getContent());
        verify(planDecisionPythonClient, never()).submitPlanDecision(anyLong(), any());
    }

    @Test
    @DisplayName("旧请求（confirmed=false）：保留 stop 取消路径（V-6）")
    void legacyCancelWithoutDecision_usesStop() {
        when(taskMapper.selectOne(any())).thenReturn(planTask());
        when(taskMapper.update(isNull(), any())).thenReturn(1);
        TaskConfirmRequest request = new TaskConfirmRequest();
        request.setConfirmed(false);

        TaskActionData data = service.confirm(1L, 70L, request);

        assertEquals("cancelled", data.getStatus());
        verify(pythonInternalClient).stopTask(eq(70L), any());
        verify(planDecisionPythonClient, never()).submitPlanDecision(anyLong(), any());
    }

    @Test
    @DisplayName("executing 状态不可做计划决策（不调 Python、不写库）")
    void decisionOnExecutingRejected() {
        when(taskMapper.selectOne(any())).thenReturn(task(72L, "executing", null, null, 0));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.confirm(1L, 72L, request("approve", null, true)));

        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        verify(planDecisionPythonClient, never()).submitPlanDecision(anyLong(), any());
    }

    @Test
    @DisplayName("详情：返回 plan_hash/plan_version；无对账行时 plan_progress=null（不伪造）")
    void detail_returnsPlanHashVersionAndNullProgress() {
        Task task = planTask();
        when(taskMapper.selectOne(any())).thenReturn(task);
        when(taskStepMapper.selectList(any())).thenReturn(List.of());
        when(taskRunService.findActiveRun(70L)).thenReturn(null);

        var detail = service.getDetail(1L, 70L);

        assertEquals(OLD_HASH, detail.getPlanHash());
        assertEquals(1, detail.getPlanVersion());
        assertNull(detail.getPlanProgress());
    }
}