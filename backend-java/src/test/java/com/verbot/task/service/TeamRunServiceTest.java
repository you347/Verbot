package com.verbot.task.service;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.TaskExecutePayload;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.entity.ApiKey;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.mapper.ApiKeyMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.common.util.AesUtils;
import com.verbot.task.dto.TeamPlanMember;
import com.verbot.task.dto.TeamPlanSnapshot;
import com.verbot.task.dto.TeamPlanV1;
import com.verbot.task.dto.TeamRunPayload;
import com.verbot.task.dto.request.InternalRunExecuteRequest;
import com.verbot.task.dto.response.InternalRunExecuteData;
import com.verbot.task.dto.response.TeamPlanConfirmData;
import com.verbot.task.dto.response.TeamRunData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;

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

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * WB-15 Stage C1 · 团队执行服务单测（纯 Mockito，不连 MySQL / Python）。
 *
 * <p>覆盖卡 V-1/V-3/V-4：flag 关闭、无确认方案、成员/run 与快照不一致、worktree 隔离
 * 明确拒绝、幂等 running/ended、启动下发既有成员 run（断言不建新 run）；
 * 既有 run 执行通道：run 归属校验、ended/running 不重复派发、pending 派发携带原 run_id、
 * 派发失败收口 run+任务 error。</p>
 */
@ExtendWith(MockitoExtension.class)
class TeamRunServiceTest {

    @Mock
    private TaskMapper taskMapper;
    @Mock
    private JdbcTemplate jdbcTemplate;
    @Mock
    private TaskRunService taskRunService;
    @Mock
    private TaskMandateService taskMandateService;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private ApiKeyMapper apiKeyMapper;
    @Mock
    private AesUtils aesUtils;
    @Mock
    private AgentConfigAssembler agentConfigAssembler;
    @Mock
    private PythonInternalClient pythonInternalClient;
    @Mock
    private TeamRunPythonClient teamRunPythonClient;

    private final ObjectMapper objectMapper = new ObjectMapper();

    private TeamRunService service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
    }

    @BeforeEach
    void setUp() {
        service = newService(true);
        lenient().when(jdbcTemplate.queryForList(anyString(), eq(String.class),
                any(Object[].class))).thenReturn(List.of());
        lenient().when(jdbcTemplate.update(anyString(), any(Object[].class))).thenReturn(1);
        // R-10J：启动团队执行会确保父任务有 run（心跳承载）；默认给一条可复用的 active run。
        lenient().when(taskRunService.ensureTeamParentRun(any()))
                .thenReturn(run("run-parent-100", 100L, "pending"));
    }

    private TeamRunService newService(boolean enabled) {
        return new TeamRunService(taskMapper, jdbcTemplate, objectMapper, taskRunService,
                taskMandateService, agentMapper, apiKeyMapper, aesUtils,
                agentConfigAssembler, pythonInternalClient, teamRunPythonClient, enabled);
    }

    // ---------------------------------------------------------------------
    // 夹具
    // ---------------------------------------------------------------------

    private static Task task(long id, Long parentTaskId, String status) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(1L);
        task.setAgentId(5L);
        task.setParentTaskId(parentTaskId);
        task.setSessionId("wb15-session");
        task.setInputText("调研并写报告");
        task.setCommandMode("goal");
        task.setWorkspacePath("/tmp/ws");
        task.setStatus(status);
        task.setIsDeleted(0);
        return task;
    }

    private static TaskRun run(String runId, long taskId, String state) {
        TaskRun run = new TaskRun();
        run.setRunId(runId);
        run.setTaskId(taskId);
        run.setState(state);
        return run;
    }

    private void givenSnapshot(String isolation) throws Exception {
        TeamPlanMember m1 = new TeamPlanMember();
        m1.setKey("m1");
        m1.setRole("研究者");
        m1.setAgentId(11L);
        m1.setDescription("调研");
        m1.setIsolation(isolation);
        TeamPlanMember m2 = new TeamPlanMember();
        m2.setKey("m2");
        m2.setRole("撰写者");
        m2.setAgentId(12L);
        m2.setDescription("撰写");
        m2.setDependsOn(List.of("m1"));
        m2.setIsolation(isolation);
        TeamPlanV1 plan = new TeamPlanV1();
        plan.setVersion("team_plan_v1");
        plan.setMembers(List.of(m1, m2));
        TeamPlanSnapshot snapshot = new TeamPlanSnapshot();
        snapshot.setKind("team_plan_v1");
        snapshot.setParentTaskId(100L);
        snapshot.setTeamPlan(plan);
        snapshot.setMembers(List.of(
                new TeamPlanConfirmData.MemberResult("m1", "研究者", 11L, 201L, "run-201",
                        List.of(), 1000, false),
                new TeamPlanConfirmData.MemberResult("m2", "撰写者", 12L, 202L, "run-202",
                        List.of("m1"), 1000, true)
        ));
        when(jdbcTemplate.queryForList(contains("FROM work_reports"), eq(String.class),
                any(Object[].class)))
                .thenReturn(List.of(objectMapper.writeValueAsString(snapshot)));
    }

    /** 按快照建两个成员子任务（Agent 与快照一致）。 */
    private void givenChildren(String status1, String status2) {
        Task child1 = task(201L, 100L, status1);
        child1.setAgentId(11L);
        Task child2 = task(202L, 100L, status2);
        child2.setAgentId(12L);
        lenient().when(taskMapper.selectById(201L)).thenReturn(child1);
        lenient().when(taskMapper.selectById(202L)).thenReturn(child2);
        lenient().when(taskRunService.findByRunIdAndTaskId("run-201", 201L))
                .thenReturn(run("run-201", 201L, "pending"));
        lenient().when(taskRunService.findByRunIdAndTaskId("run-202", 202L))
                .thenReturn(run("run-202", 202L, "pending"));
    }

    /** R-10J：成员子任务的父任务（顶层、同用户、未删除）。 */
    private void givenTopLevelParent(long parentId) {
        lenient().when(taskMapper.selectById(parentId)).thenReturn(task(parentId, null, "executing"));
    }

    /** 成员派发所需的既有 run + 授权 + Agent/Key 配置（不包含父任务桩）。 */
    private void givenDispatchFixtures(long childTaskId, String runId) {
        TaskMandateService.Mandate mandate = new TaskMandateService.Mandate(
                9L, Map.of(), "v1", null);
        lenient().when(taskMandateService.assertActive(childTaskId)).thenReturn(mandate);
        Agent agent = new Agent();
        agent.setId(5L);
        agent.setUserId(1L);
        agent.setApiKeyId(7L);
        lenient().when(agentMapper.selectOne(any())).thenReturn(agent);
        ApiKey apiKey = new ApiKey();
        apiKey.setId(7L);
        apiKey.setUserId(1L);
        apiKey.setAlias("default");
        lenient().when(apiKeyMapper.selectOne(any())).thenReturn(apiKey);
        lenient().when(aesUtils.decrypt(any())).thenReturn("sk-test");
        lenient().when(agentConfigAssembler.assemble(any(), any(), any()))
                .thenReturn(new com.verbot.agent.client.dto.AgentConfigPayload());
        lenient().when(taskRunService.findByRunIdAndTaskId(runId, childTaskId))
                .thenReturn(run(runId, childTaskId, "pending"));
    }

    // ---------------------------------------------------------------------
    // start 拒绝矩阵
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("flag 关闭 → team_disabled，不建任何 run/不调 Python")
    void start_flagDisabled() {
        TeamRunService disabled = newService(false);
        TeamRunRejectedException ex = assertThrows(TeamRunRejectedException.class,
                () -> disabled.start(1L, 100L));
        assertEquals("team_disabled", ex.getReasonCode());
        verifyNoInteractions(teamRunPythonClient, taskRunService);
    }

    @Test
    @DisplayName("越权/不存在 → 404")
    void start_notOwned() {
        when(taskMapper.selectOne(any())).thenReturn(null);
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.start(1L, 100L));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verifyNoInteractions(teamRunPythonClient);
    }

    @Test
    @DisplayName("未确认团队方案 → team_plan_missing")
    void start_withoutPlan() {
        when(taskMapper.selectOne(any())).thenReturn(task(100L, null, "created"));
        TeamRunRejectedException ex = assertThrows(TeamRunRejectedException.class,
                () -> service.start(1L, 100L));
        assertEquals("team_plan_missing", ex.getReasonCode());
        verifyNoInteractions(teamRunPythonClient);
    }

    @Test
    @DisplayName("成员子任务与快照不一致 → team_members_mismatch")
    void start_membersMismatch() throws Exception {
        when(taskMapper.selectOne(any())).thenReturn(task(100L, null, "created"));
        givenSnapshot("shared");
        when(taskMapper.selectById(201L)).thenReturn(null);
        TeamRunRejectedException ex = assertThrows(TeamRunRejectedException.class,
                () -> service.start(1L, 100L));
        assertEquals("team_members_mismatch", ex.getReasonCode());
        verifyNoInteractions(teamRunPythonClient);
    }

    @Test
    @DisplayName("worktree 隔离成员 → team_isolation_unsupported（不静默降级）")
    void start_worktreeUnsupported() throws Exception {
        when(taskMapper.selectOne(any())).thenReturn(task(100L, null, "created"));
        givenSnapshot("worktree");
        givenChildren("created", "created");
        TeamRunRejectedException ex = assertThrows(TeamRunRejectedException.class,
                () -> service.start(1L, 100L));
        assertEquals("team_isolation_unsupported", ex.getReasonCode());
        verifyNoInteractions(teamRunPythonClient);
    }

    @Test
    @DisplayName("启动：复用成员既有 run_id，不新建成员 run/task/mandate；父 run_id 下发用于心跳")
    void start_dispatchesExistingRuns() throws Exception {
        when(taskMapper.selectOne(any())).thenReturn(task(100L, null, "created"));
        givenSnapshot("shared");
        givenChildren("created", "created");

        TeamRunData data = service.start(1L, 100L);

        assertEquals("running", data.getTeamRunState());
        assertFalse(data.getIdempotent());
        assertEquals(2, data.getMembers().size());
        ArgumentCaptor<TeamRunPayload> captor = ArgumentCaptor.forClass(TeamRunPayload.class);
        verify(teamRunPythonClient).startTeamRun(eq(100L), captor.capture());
        TeamRunPayload payload = captor.getValue();
        assertEquals("run-201", payload.getMembers().get(0).getRunId());
        assertEquals("run-202", payload.getMembers().get(1).getRunId());
        assertEquals(List.of(201L), payload.getMembers().get(1).getDependsOn());
        assertTrue(payload.getMembers().get(1).getCritical());
        // R-10J：父任务 run_id 必须下发，Python 才能把父 run 心跳上报到 task_runs
        assertEquals("run-parent-100", payload.getRunId(),
                "团队父任务必须携带 run_id，否则父心跳空转、汇总期被看门狗误杀");
        verify(taskRunService, never()).startRun(any());
    }

    @Test
    @DisplayName("R-10J：重复启动复用同一父 run（幂等，不新增 attempt）")
    void start_reusesExistingParentRun() throws Exception {
        when(taskMapper.selectOne(any())).thenReturn(task(100L, null, "created"));
        givenSnapshot("shared");
        givenChildren("created", "created");

        service.start(1L, 100L);

        verify(taskRunService).ensureTeamParentRun(any());
        // 父 run 由 ensureTeamParentRun 负责创建/复用；这里不得直接 startRun（避免重复 attempt）
        verify(taskRunService, never()).startRun(any());
    }

    @Test
    @DisplayName("幂等：父 executing 且有成员 executing → running 且不再下发")
    void start_idempotentRunning() throws Exception {
        when(taskMapper.selectOne(any())).thenReturn(task(100L, null, "executing"));
        givenSnapshot("shared");
        givenChildren("executing", "created");

        TeamRunData data = service.start(1L, 100L);

        assertEquals("running", data.getTeamRunState());
        assertTrue(data.getIdempotent());
        verifyNoInteractions(teamRunPythonClient);
    }

    @Test
    @DisplayName("幂等：父已终态 → ended")
    void start_idempotentEnded() throws Exception {
        when(taskMapper.selectOne(any())).thenReturn(task(100L, null, "done"));
        givenSnapshot("shared");
        givenChildren("done", "error");

        TeamRunData data = service.start(1L, 100L);

        assertEquals("ended", data.getTeamRunState());
        verifyNoInteractions(teamRunPythonClient);
    }

    @Test
    @DisplayName("恢复：父 executing 但无运行中成员 → 重新下发（Python 端幂等）")
    void start_recoversWhenNoActiveMembers() throws Exception {
        when(taskMapper.selectOne(any())).thenReturn(task(100L, null, "executing"));
        givenSnapshot("shared");
        givenChildren("created", "created");

        TeamRunData data = service.start(1L, 100L);

        assertEquals("running", data.getTeamRunState());
        assertFalse(data.getIdempotent());
        verify(teamRunPythonClient).startTeamRun(eq(100L), any());
    }

    @Test
    @DisplayName("下发失败 → 父任务状态回滚，不伪造 executing")
    void start_pythonFailureRollsBack() throws Exception {
        when(taskMapper.selectOne(any())).thenReturn(task(100L, null, "created"));
        givenSnapshot("shared");
        givenChildren("created", "created");
        org.mockito.Mockito.doThrow(new TeamPlanUpstreamException(502, 50001, "down"))
                .when(teamRunPythonClient).startTeamRun(eq(100L), any());

        assertThrows(TeamPlanUpstreamException.class, () -> service.start(1L, 100L));
        // 下发失败：父 run 收口 error，不留下永久 pending 的心跳源
        verify(taskRunService).markEnded(eq("run-parent-100"), eq("error"), eq("error"), anyString());
        verify(jdbcTemplate, org.mockito.Mockito.times(2))
                .update(contains("UPDATE tasks SET status"), any(Object[].class));
    }

    // ---------------------------------------------------------------------
    // 既有 run 执行通道
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("run 与任务不匹配 → 404 run_not_found")
    void execute_runNotFound() {
        when(taskRunService.findByRunIdAndTaskId("run-x", 201L)).thenReturn(null);
        TeamRunRejectedException ex = assertThrows(TeamRunRejectedException.class,
                () -> service.executeRun(201L, "run-x"));
        assertEquals("run_not_found", ex.getReasonCode());
        assertEquals(404, ex.getHttpStatus());
        verifyNoInteractions(pythonInternalClient);
    }

    @Test
    @DisplayName("run 已 ended → 返回终态，不再派发")
    void execute_runEnded() {
        Task child = task(201L, 100L, "done");
        child.setResultSummary("完成了");
        when(taskRunService.findByRunIdAndTaskId("run-201", 201L))
                .thenReturn(run("run-201", 201L, "ended"));
        when(taskMapper.selectById(201L)).thenReturn(child);

        InternalRunExecuteData data = service.executeRun(201L, "run-201");

        assertEquals("ended", data.getRunState());
        assertEquals("done", data.getTaskStatus());
        assertFalse(data.getDispatched());
        assertEquals("完成了", data.getResultSummary());
        verifyNoInteractions(pythonInternalClient);
    }

    @Test
    @DisplayName("V-2：run ended + 任务 error → 返回失败原因（预算耗尽/失败不得回报 done）")
    void execute_runEndedErrorSurfacesFailure() {
        Task child = task(201L, 100L, "error");
        child.setErrorMessage("子 run token 预算已用尽（budget_exceeded）");
        child.setBudgetExceeded(true);
        when(taskRunService.findByRunIdAndTaskId("run-201", 201L))
                .thenReturn(run("run-201", 201L, "ended"));
        when(taskMapper.selectById(201L)).thenReturn(child);

        InternalRunExecuteData data = service.executeRun(201L, "run-201");

        assertEquals("ended", data.getRunState());
        assertEquals("error", data.getTaskStatus());
        assertFalse(data.getDispatched());
        assertEquals("子 run token 预算已用尽（budget_exceeded）", data.getErrorMessage());
        verifyNoInteractions(pythonInternalClient);
    }

    @Test
    @DisplayName("run running → 幂等返回 running，不再派发")
    void execute_runRunning() {
        when(taskRunService.findByRunIdAndTaskId("run-201", 201L))
                .thenReturn(run("run-201", 201L, "running"));
        when(taskMapper.selectById(201L)).thenReturn(task(201L, 100L, "executing"));

        InternalRunExecuteData data = service.executeRun(201L, "run-201");

        assertEquals("running", data.getRunState());
        assertFalse(data.getDispatched());
        verifyNoInteractions(pythonInternalClient);
    }

    @Test
    @DisplayName("pending → 用既有 run 调 /tasks/execute；不新建 run；下发 parent_task_id")
    void execute_pendingDispatchesExistingRun() {
        Task child = task(201L, 100L, "created");
        // V-1：成员 token_budget 写入既有子任务；下发时必须原样带给 Python 预算护栏
        child.setTokenBudget(1234);
        when(taskMapper.selectById(201L)).thenReturn(child);
        givenTopLevelParent(100L);
        givenDispatchFixtures(201L, "run-201");

        InternalRunExecuteData data = service.executeRun(201L, "run-201");

        assertTrue(data.getDispatched());
        assertEquals("running", data.getRunState());
        ArgumentCaptor<TaskExecutePayload> captor = ArgumentCaptor.forClass(TaskExecutePayload.class);
        verify(pythonInternalClient).executeTask(captor.capture());
        assertEquals("run-201", captor.getValue().getRunId());
        assertEquals(201L, captor.getValue().getTaskId());
        // R-10J：parent_task_id 取 tasks.parent_task_id，不伪造
        assertEquals(100L, captor.getValue().getParentTaskId());
        assertEquals(1234, captor.getValue().getTokenBudget());
        assertEquals(9L, captor.getValue().getMandate().getMandateId());
        // 旧调用（无请求体）：不携带成员权限/审批归属，行为不变
        assertNull(captor.getValue().getPermissionMode());
        assertNull(captor.getValue().getApprovalTaskId());
        // 成员执行会话按 task 隔离（worker 风格 {session}:{task}，≤64），避免多成员共用
        // 父 session 覆盖 checkpoint / 短期记忆。
        assertEquals("wb15-session:201", captor.getValue().getSessionId());
        assertTrue(captor.getValue().getSessionId().length() <= 64);
        assertEquals("", TeamRunService.memberSessionId(null, 201L));
        String longSession = "s".repeat(70);
        String capped = TeamRunService.memberSessionId(longSession, 201L);
        assertEquals(64, capped.length());
        assertTrue(capped.endsWith(":201"));
        verify(taskRunService, never()).startRun(any());
    }

    @Test
    @DisplayName("R-10J：父任务不存在 → parent_task_invalid，不派发（不伪造父 ID）")
    void execute_parentTaskMissingRejected() {
        Task child = task(201L, 100L, "created");
        when(taskRunService.findByRunIdAndTaskId("run-201", 201L))
                .thenReturn(run("run-201", 201L, "pending"));
        when(taskMapper.selectById(201L)).thenReturn(child);
        // 父 100 未打桩（selectById → null）

        TeamRunRejectedException ex = assertThrows(TeamRunRejectedException.class,
                () -> service.executeRun(201L, "run-201"));

        assertEquals("parent_task_invalid", ex.getReasonCode());
        verifyNoInteractions(pythonInternalClient);
    }

    @Test
    @DisplayName("R-10J：父任务本身是子任务（深度>2）→ parent_task_invalid，不派发")
    void execute_parentDepthExceededRejected() {
        Task child = task(201L, 100L, "created");
        when(taskRunService.findByRunIdAndTaskId("run-201", 201L))
                .thenReturn(run("run-201", 201L, "pending"));
        when(taskMapper.selectById(201L)).thenReturn(child);
        lenient().when(taskMapper.selectById(100L)).thenReturn(task(100L, 99L, "executing"));

        TeamRunRejectedException ex = assertThrows(TeamRunRejectedException.class,
                () -> service.executeRun(201L, "run-201"));

        assertEquals("parent_task_invalid", ex.getReasonCode());
        verifyNoInteractions(pythonInternalClient);
    }

    @Test
    @DisplayName("pending + 可选请求体 → execute payload 带 permissionMode/approvalTaskId")
    void execute_pendingCarriesPermissionAndApproval() {
        Task child = task(201L, 100L, "created");
        when(taskMapper.selectById(201L)).thenReturn(child);
        givenTopLevelParent(100L);
        givenDispatchFixtures(201L, "run-201");

        InternalRunExecuteRequest request = new InternalRunExecuteRequest();
        request.setPermissionMode(" read_only ");
        request.setApprovalTaskId(100L);
        InternalRunExecuteData data = service.executeRun(201L, "run-201", request);

        assertTrue(data.getDispatched());
        ArgumentCaptor<TaskExecutePayload> captor = ArgumentCaptor.forClass(TaskExecutePayload.class);
        verify(pythonInternalClient).executeTask(captor.capture());
        assertEquals("read_only", captor.getValue().getPermissionMode());
        assertEquals(100L, captor.getValue().getApprovalTaskId());
        assertEquals(100L, captor.getValue().getParentTaskId());
    }

    @Test
    @DisplayName("派发失败 → 既有 run 收口 error + 任务 error（不伪造 done）")
    void execute_dispatchFailureConverges() {
        when(taskMapper.selectById(201L)).thenReturn(task(201L, 100L, "created"));
        givenTopLevelParent(100L);
        givenDispatchFixtures(201L, "run-201");
        org.mockito.Mockito.doThrow(new RuntimeException("python down"))
                .when(pythonInternalClient).executeTask(any());

        InternalRunExecuteData data = service.executeRun(201L, "run-201");

        assertEquals("ended", data.getRunState());
        assertEquals("dispatch_failed", data.getReasonCode());
        verify(taskRunService).markEnded(eq("run-201"), eq("error"), eq("error"), anyString());
        verify(jdbcTemplate).update(contains("error_message"), any(Object[].class));
    }
}