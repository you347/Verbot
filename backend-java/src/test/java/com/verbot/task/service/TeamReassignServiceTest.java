package com.verbot.task.service;

import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.TeamPlanMember;
import com.verbot.task.dto.TeamPlanSnapshot;
import com.verbot.task.dto.TeamPlanV1;
import com.verbot.task.dto.request.TeamReassignRequest;
import com.verbot.task.dto.response.TeamPlanConfirmData;
import com.verbot.task.dto.response.TeamReassignData;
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

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * WB-17 · 团队改派服务单测（纯 Mockito，不连 MySQL/Python）。
 *
 * <p>覆盖卡 V-3/V-5 拒绝矩阵：flag 关闭、父/成员/run 归属（404）、仅顶层、
 * 快照缺失、父/成员/run 状态、Agent 归属、工具交集、预算、幂等重放与委托事务。
 * 不冒充真 E2E（真库见 TeamReassignRealDbTest；真 HTTP/Python 由主控验收）。</p>
 */
@ExtendWith(MockitoExtension.class)
class TeamReassignServiceTest {

    @Mock
    private TaskMapper taskMapper;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private TaskRunService taskRunService;
    @Mock
    private TaskMandateService taskMandateService;
    @Mock
    private TeamReassignTxService teamReassignTxService;
    @Mock
    private JdbcTemplate jdbcTemplate;

    private final ObjectMapper objectMapper = new ObjectMapper();

    private TeamReassignService service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, Agent.class);
    }

    @BeforeEach
    void setUp() {
        service = new TeamReassignService(taskMapper, agentMapper, taskRunService,
                taskMandateService, teamReassignTxService, jdbcTemplate, objectMapper, true);
        lenient().when(jdbcTemplate.queryForObject(anyString(), eq(Long.class),
                any(Object[].class))).thenReturn(0L);
        lenient().when(jdbcTemplate.queryForObject(anyString(), eq(Integer.class),
                any(Object[].class))).thenReturn(1);
    }

    // ---------------------------------------------------------------------
    // 夹具
    // ---------------------------------------------------------------------

    private static Task task(long id, Long parentId, long agentId, String status) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(1L);
        task.setAgentId(agentId);
        task.setSessionId("wb17-session");
        task.setTitle("任务 " + id);
        task.setInputText("成员任务输入");
        task.setInputType("text");
        task.setCommandMode("goal");
        task.setWorkspacePath("/tmp");
        task.setTokenBudget(1000);
        task.setStatus(status);
        task.setRetryCount(0);
        task.setParentTaskId(parentId);
        task.setCreatedAt(LocalDateTime.now());
        task.setUpdatedAt(LocalDateTime.now());
        return task;
    }

    private static Agent agent(long id) {
        Agent agent = new Agent();
        agent.setId(id);
        agent.setUserId(1L);
        agent.setName("Agent-" + id);
        agent.setIsDeleted(false);
        return agent;
    }

    private static TaskRun run(String runId, long taskId, int attempt, String state) {
        TaskRun run = new TaskRun();
        run.setRunId(runId);
        run.setTaskId(taskId);
        run.setAttemptNo(attempt);
        run.setState(state);
        return run;
    }

    private static TeamPlanSnapshot snapshot(long parentId, long childId) {
        TeamPlanMember member = new TeamPlanMember();
        member.setKey("m1");
        member.setRole("调研");
        member.setAgentId(5L);
        member.setDescription("原成员描述");
        member.setBudget(1000);
        member.setPermissionMode("workspace_write");
        member.setCritical(true);
        TeamPlanV1 plan = new TeamPlanV1();
        plan.setVersion("team_plan_v1");
        plan.setBrief("团队 brief");
        plan.setMembers(List.of(member));
        TeamPlanSnapshot snapshot = new TeamPlanSnapshot();
        snapshot.setKind("team_plan_v1");
        snapshot.setFingerprint("fp-team");
        snapshot.setParentTaskId(parentId);
        snapshot.setTeamPlan(plan);
        snapshot.setMembers(List.of(new TeamPlanConfirmData.MemberResult(
                "m1", "调研", 5L, childId, "run-original", List.of(), 1000, true)));
        return snapshot;
    }

    private String snapshotJson(long parentId, long childId) {
        return objectMapper.writeValueAsString(snapshot(parentId, childId));
    }

    private void stubHappyPath(Task parent, Task child, TaskRun run) {
        when(taskMapper.selectOne(any())).thenReturn(parent, child);
        when(jdbcTemplate.queryForList(anyString(), eq(String.class), any(Object[].class)))
                .thenReturn(List.of(snapshotJson(parent.getId(), child.getId())));
        when(taskRunService.findByRunIdAndTaskId("run-original", child.getId())).thenReturn(run);
        when(agentMapper.selectOne(any())).thenReturn(agent(5L));
        when(taskMandateService.findByTaskId(parent.getId())).thenReturn(
                new TaskMandateService.Mandate(1L,
                        Map.of("allowed_tools", List.of("file_read", "file_write")), "pv", null));
        when(taskMandateService.findByTaskId(child.getId())).thenReturn(
                new TaskMandateService.Mandate(2L,
                        Map.of("allowed_tools", List.of("file_read", "file_write")), "pv", null));
        when(taskMandateService.loadBoundToolCodes(5L)).thenReturn(List.of("file_read", "file_write"));
        lenient().when(teamReassignTxService.prepare(any())).thenAnswer(invocation -> {
            TeamReassignPrepared prepared = invocation.getArgument(0);
            return new TeamReassignData(parent.getId(), 7001L, "run-new", child.getId(),
                    "run-original", prepared.agentId(), prepared.budget(), prepared.critical(),
                    prepared.permissionMode(), prepared.allowedTools(), false);
        });
    }

    private static TeamReassignRequest request(long replacedTaskId, String replacedRunId) {
        TeamReassignRequest request = new TeamReassignRequest();
        request.setReplacedTaskId(replacedTaskId);
        request.setReplacedRunId(replacedRunId);
        return request;
    }

    // ---------------------------------------------------------------------
    // 用例
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("V-5：flag 关闭 → team_disabled，零依赖调用")
    void disabled() {
        TeamReassignService disabled = new TeamReassignService(taskMapper, agentMapper,
                taskRunService, taskMandateService, teamReassignTxService, jdbcTemplate,
                objectMapper, false);
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> disabled.reassign(1L, 10L, request(11L, "run-original")));
        assertEquals("team_disabled", ex.getReasonCode());
        verify(taskMapper, never()).selectOne(any());
    }

    @Test
    @DisplayName("V-5：请求缺必填 → invalid_request")
    void missingRequired() {
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.reassign(1L, 10L, new TeamReassignRequest()));
        assertEquals("invalid_request", ex.getReasonCode());
    }

    @Test
    @DisplayName("V-5：父任务不存在/越权 → 404（40401），不枚举")
    void parentNotFound() {
        when(taskMapper.selectOne(any())).thenReturn(null);
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.reassign(1L, 10L, request(11L, "run-original")));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("仅顶层任务：子任务父 → parent_not_top_level")
    void parentNotTopLevel() {
        when(taskMapper.selectOne(any())).thenReturn(task(10L, 9L, 5L, "executing"));
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.reassign(1L, 10L, request(11L, "run-original")));
        assertEquals("parent_not_top_level", ex.getReasonCode());
    }

    @Test
    @DisplayName("无团队快照 → team_plan_missing")
    void snapshotMissing() {
        when(taskMapper.selectOne(any())).thenReturn(task(10L, null, 5L, "executing"));
        when(jdbcTemplate.queryForList(anyString(), eq(String.class), any(Object[].class)))
                .thenReturn(List.of());
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.reassign(1L, 10L, request(11L, "run-original")));
        assertEquals("team_plan_missing", ex.getReasonCode());
    }

    @Test
    @DisplayName("被替换成员不属于该父 → 404（40401）")
    void replacedMemberNotChild() {
        when(taskMapper.selectOne(any())).thenReturn(task(10L, null, 5L, "executing"), null);
        when(jdbcTemplate.queryForList(anyString(), eq(String.class), any(Object[].class)))
                .thenReturn(List.of(snapshotJson(10L, 11L)));
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.reassign(1L, 10L, request(11L, "run-original")));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("被替换 run 不属于成员 → 404（40401）")
    void runNotFound() {
        Task parent = task(10L, null, 5L, "executing");
        Task child = task(11L, 10L, 5L, "error");
        when(taskMapper.selectOne(any())).thenReturn(parent, child);
        when(jdbcTemplate.queryForList(anyString(), eq(String.class), any(Object[].class)))
                .thenReturn(List.of(snapshotJson(10L, 11L)));
        when(taskRunService.findByRunIdAndTaskId("run-original", 11L)).thenReturn(null);
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.reassign(1L, 10L, request(11L, "run-original")));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("V-3：新 Agent 不属于当前用户 → agent_not_allowed")
    void agentNotAllowed() {
        Task parent = task(10L, null, 5L, "executing");
        Task child = task(11L, 10L, 5L, "error");
        when(taskMapper.selectOne(any())).thenReturn(parent, child);
        when(jdbcTemplate.queryForList(anyString(), eq(String.class), any(Object[].class)))
                .thenReturn(List.of(snapshotJson(10L, 11L)));
        when(taskRunService.findByRunIdAndTaskId("run-original", 11L))
                .thenReturn(run("run-original", 11L, 1, "ended"));
        when(agentMapper.selectOne(any())).thenReturn(null);
        TeamReassignRequest req = request(11L, "run-original");
        req.setAgentId(99L);
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.reassign(1L, 10L, req));
        assertEquals("agent_not_allowed", ex.getReasonCode());
    }

    @Test
    @DisplayName("V-3：父任务终态 → parent_state_invalid（409）")
    void parentTerminal() {
        Task parent = task(10L, null, 5L, "done");
        Task child = task(11L, 10L, 5L, "error");
        stubHappyPath(parent, child, run("run-original", 11L, 1, "ended"));
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.reassign(1L, 10L, request(11L, "run-original")));
        assertEquals("parent_state_invalid", ex.getReasonCode());
        assertEquals(409, ex.getHttpStatus());
    }

    @Test
    @DisplayName("V-3：被替换成员 done → member_state_invalid（409）")
    void memberDone() {
        Task parent = task(10L, null, 5L, "executing");
        Task child = task(11L, 10L, 5L, "done");
        stubHappyPath(parent, child, run("run-original", 11L, 1, "ended"));
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.reassign(1L, 10L, request(11L, "run-original")));
        assertEquals("member_state_invalid", ex.getReasonCode());
        assertEquals(409, ex.getHttpStatus());
    }

    @Test
    @DisplayName("V-3：旧 run 仍在运行 → member_run_active（不自动停止/重试）")
    void runActive() {
        Task parent = task(10L, null, 5L, "executing");
        Task child = task(11L, 10L, 5L, "executing");
        stubHappyPath(parent, child, run("run-original", 11L, 1, "running"));
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.reassign(1L, 10L, request(11L, "run-original")));
        assertEquals("member_run_active", ex.getReasonCode());
        verify(teamReassignTxService, never()).prepare(any());
    }

    @Test
    @DisplayName("V-3：旧 run 非最新 attempt → run_not_current（409）")
    void runNotCurrent() {
        Task parent = task(10L, null, 5L, "executing");
        Task child = task(11L, 10L, 5L, "error");
        stubHappyPath(parent, child, run("run-original", 11L, 1, "ended"));
        when(jdbcTemplate.queryForObject(anyString(), eq(Integer.class), any(Object[].class)))
                .thenReturn(2);
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.reassign(1L, 10L, request(11L, "run-original")));
        assertEquals("run_not_current", ex.getReasonCode());
    }

    @Test
    @DisplayName("V-3：预算超父剩余 → budget_exhausted（409），零事务调用")
    void budgetExceeded() {
        Task parent = task(10L, null, 5L, "executing");
        parent.setTokenBudget(1000);
        Task child = task(11L, 10L, 5L, "error");
        stubHappyPath(parent, child, run("run-original", 11L, 1, "ended"));
        // 已分配子预算 900（含原成员），剩余 100 < 请求 500
        when(jdbcTemplate.queryForObject(anyString(), eq(Long.class), any(Object[].class)))
                .thenReturn(900L);
        TeamReassignRequest req = request(11L, "run-original");
        req.setBudget(500);
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.reassign(1L, 10L, req));
        assertEquals("budget_exhausted", ex.getReasonCode());
        verify(teamReassignTxService, never()).prepare(any());
    }

    @Test
    @DisplayName("V-1：改派预算 == 父剩余（边界）→ 允许（父已用/已分配计入剩余）")
    void budgetBoundaryEqualsRemaining() {
        Task parent = task(10L, null, 5L, "executing");
        parent.setTokenBudget(1000);
        Task child = task(11L, 10L, 5L, "error");
        stubHappyPath(parent, child, run("run-original", 11L, 1, "ended"));
        // 父已用 100 + 已分配 400（含原成员预算）→ 剩余 500；请求 500 允许
        when(jdbcTemplate.queryForObject(contains("llm_usage"), eq(Long.class),
                any(Object[].class))).thenReturn(100L);
        when(jdbcTemplate.queryForObject(contains("SUM(token_budget)"), eq(Long.class),
                any(Object[].class))).thenReturn(400L);
        TeamReassignRequest req = request(11L, "run-original");
        req.setBudget(500);

        TeamReassignData data = service.reassign(1L, 10L, req);

        assertNotNull(data);
        ArgumentCaptor<TeamReassignPrepared> captor =
                ArgumentCaptor.forClass(TeamReassignPrepared.class);
        verify(teamReassignTxService).prepare(captor.capture());
        assertEquals(500, captor.getValue().budget());
    }

    @Test
    @DisplayName("V-1：缺省沿用原成员预算（快照 1000）> 父剩余 500 → budget_exhausted（不回收）")
    void defaultBudgetNotReclaimed() {
        Task parent = task(10L, null, 5L, "executing");
        parent.setTokenBudget(1000);
        Task child = task(11L, 10L, 5L, "error");
        stubHappyPath(parent, child, run("run-original", 11L, 1, "ended"));
        when(jdbcTemplate.queryForObject(contains("llm_usage"), eq(Long.class),
                any(Object[].class))).thenReturn(100L);
        when(jdbcTemplate.queryForObject(contains("SUM(token_budget)"), eq(Long.class),
                any(Object[].class))).thenReturn(400L);

        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.reassign(1L, 10L, request(11L, "run-original")));

        assertEquals("budget_exhausted", ex.getReasonCode());
        verify(teamReassignTxService, never()).prepare(any());
    }

    @Test
    @DisplayName("V-3：工具交集为空 → no_effective_tools")
    void noEffectiveTools() {
        Task parent = task(10L, null, 5L, "executing");
        parent.setTokenBudget(5000);
        Task child = task(11L, 10L, 5L, "error");
        stubHappyPath(parent, child, run("run-original", 11L, 1, "ended"));
        when(taskMandateService.loadBoundToolCodes(5L)).thenReturn(List.of("shell_exec"));
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.reassign(1L, 10L, request(11L, "run-original")));
        assertEquals("no_effective_tools", ex.getReasonCode());
    }

    @Test
    @DisplayName("V-3：成功 → 委托事务；工具/模式沿用原成员并取交集")
    void successDelegates() {
        Task parent = task(10L, null, 5L, "executing");
        parent.setTokenBudget(5000);
        Task child = task(11L, 10L, 5L, "error");
        TaskRun run = run("run-original", 11L, 1, "ended");
        stubHappyPath(parent, child, run);
        TeamReassignRequest req = request(11L, "run-original");
        req.setBudget(800);

        TeamReassignData data = service.reassign(1L, 10L, req);

        assertNotNull(data);
        assertEquals(7001L, data.getNewTaskId());
        assertEquals("run-new", data.getNewAgentRunId());
        assertEquals("run-original", data.getReplacedRunId());
        assertFalse(data.getReplayed());
        ArgumentCaptor<TeamReassignPrepared> captor =
                ArgumentCaptor.forClass(TeamReassignPrepared.class);
        verify(teamReassignTxService).prepare(captor.capture());
        TeamReassignPrepared prepared = captor.getValue();
        assertEquals(5L, prepared.agentId());
        assertEquals(800, prepared.budget());
        assertTrue(prepared.critical());
        assertEquals("workspace_write", prepared.permissionMode());
        assertEquals(List.of("file_read", "file_write"), prepared.allowedTools());
        assertTrue(prepared.childInput().contains("原成员描述"));
        assertTrue(prepared.childInput().contains("团队 brief"));
        assertTrue(prepared.fingerprint().length() == 64);
    }

    @Test
    @DisplayName("V-5：同一请求重放 → replayed=true，零事务调用")
    void replayIdempotent() {
        Task parent = task(10L, null, 5L, "executing");
        Task child = task(11L, 10L, 5L, "error");
        stubHappyPath(parent, child, run("run-original", 11L, 1, "ended"));
        // 父任务之后进入终态也不影响重放（重放查询先于可变状态校验）
        parent.setStatus("done");
        lenient().when(teamReassignTxService.findReplay(eq(10L), eq("run-original"), anyString()))
                .thenReturn(new TeamReassignData(10L, 7001L, "run-new", 11L,
                        "run-original", 5L, 1000, true, "workspace_write",
                        List.of("file_read"), true));

        TeamReassignData data = service.reassign(1L, 10L, request(11L, "run-original"));

        assertTrue(data.getReplayed());
        assertEquals(7001L, data.getNewTaskId());
        assertEquals("run-new", data.getNewAgentRunId());
        verify(teamReassignTxService, never()).prepare(any());
    }
}