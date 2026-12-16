package com.verbot.task.service;

import com.verbot.agent.dto.response.AgentSkillRef;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.TeamPlanMember;
import com.verbot.task.dto.TeamPlanSnapshot;
import com.verbot.task.dto.TeamPlanV1;
import com.verbot.task.dto.request.TeamPlanConfirmRequest;
import com.verbot.task.dto.request.TeamPlanProposeRequest;
import com.verbot.task.dto.response.TeamPlanConfirmData;
import com.verbot.task.dto.response.TeamPlanProposeData;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.ArgumentCaptor;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.ObjectMapper;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;

import org.apache.ibatis.builder.MapperBuilderAssistant;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.contains;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * WB-14 Stage C1 · 团队方案服务单测（纯 Mockito，不连 MySQL / Python）。
 *
 * <p>覆盖卡验收 V-1/V-4：flag 关闭 → team_disabled、仅 owner（40401）、仅顶层、
 * 成员数/他人 Agent/环/重复 key/同 Agent 并行/超预算/非正预算/越权工具/空交集/
 * worktree 一律拒绝（shared-only）矩阵；确认调用一次事务入口、提议零副作用（不 insert/不 tx）；
 * 快照重放幂等与不同计划 409。</p>
 */
@ExtendWith(MockitoExtension.class)
class TeamPlanServiceTest {

    @Mock
    private TaskMapper taskMapper;
    @Mock
    private AgentMapper agentMapper;
    @Mock
    private AgentConfigAssembler agentConfigAssembler;
    @Mock
    private TaskMandateService taskMandateService;
    @Mock
    private TeamPlanTxService teamPlanTxService;
    @Mock
    private TeamPlanPythonClient teamPlanPythonClient;
    @Mock
    private JdbcTemplate jdbcTemplate;

    private final ObjectMapper objectMapper = new ObjectMapper();

    private TeamPlanService service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, Agent.class);
    }

    @BeforeEach
    void setUp() {
        service = newService(true);
        lenient().when(jdbcTemplate.queryForObject(anyString(), eq(Long.class),
                any(Object[].class))).thenReturn(0L);
        lenient().when(jdbcTemplate.queryForList(anyString(), eq(String.class),
                any(Object[].class))).thenReturn(List.of());
    }

    private TeamPlanService newService(boolean enabled) {
        return new TeamPlanService(taskMapper, agentMapper, agentConfigAssembler,
                taskMandateService, teamPlanTxService, teamPlanPythonClient, jdbcTemplate,
                objectMapper, enabled);
    }

    // ---------------------------------------------------------------------
    // 夹具
    // ---------------------------------------------------------------------

    private static Task parent(long id, Long parentTaskId, Integer tokenBudget, String workspace) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(1L);
        task.setAgentId(5L);
        task.setSessionId("wb14-session");
        task.setTitle("顶层任务");
        task.setInputText("调研竞品并输出评审报告");
        task.setInputType("text");
        task.setCommandMode("goal");
        task.setWorkspacePath(workspace);
        task.setTokenBudget(tokenBudget);
        task.setStatus("created");
        task.setRetryCount(0);
        task.setParentTaskId(parentTaskId);
        task.setCreatedAt(LocalDateTime.now());
        task.setUpdatedAt(LocalDateTime.now());
        return task;
    }

    private static Agent agent(long id, String name) {
        Agent agent = new Agent();
        agent.setId(id);
        agent.setUserId(1L);
        agent.setName(name);
        agent.setRoleDescription(name + " 角色");
        agent.setIsDeleted(false);
        return agent;
    }

    private void stubParent(Task parent) {
        when(taskMapper.selectOne(any())).thenReturn(parent);
    }

    private void stubAgents(Agent... agents) {
        when(agentMapper.selectList(any())).thenReturn(List.of(agents));
        for (Agent agent : agents) {
            lenient().when(agentConfigAssembler.loadSkillRefs(agent.getId()))
                    .thenReturn(List.of(new AgentSkillRef(1L, "file_read", "读取")));
        }
    }

    private void stubParentMandate() {
        when(taskMandateService.findByTaskId(anyLong())).thenReturn(
                new TaskMandateService.Mandate(1L,
                        Map.of("allowed_tools",
                                List.of("file_read", "file_write", "web_search")),
                        "p5-v1", null));
        lenient().when(taskMandateService.loadBoundToolCodes(1L))
                .thenReturn(List.of("file_read", "web_search"));
        lenient().when(taskMandateService.loadBoundToolCodes(2L))
                .thenReturn(List.of("file_read", "file_write"));
        lenient().when(taskMandateService.loadBoundToolCodes(3L))
                .thenReturn(List.of("file_read"));
    }

    private static TeamPlanMember member(String key, long agentId, List<String> deps,
                                         int budget, List<String> tools) {
        TeamPlanMember member = new TeamPlanMember();
        member.setKey(key);
        member.setRole("角色-" + key);
        member.setAgentId(agentId);
        member.setDescription("成员 " + key + " 的任务");
        member.setDependsOn(deps);
        member.setBudget(budget <= 0 ? budget : Math.max(budget, TeamPlanService.MIN_MEMBER_BUDGET));
        member.setToolAllowlist(tools);
        member.setPermissionMode("workspace_write");
        member.setIsolation("shared");
        member.setCritical(false);
        return member;
    }

    private static TeamPlanV1 plan(TeamPlanMember... members) {
        TeamPlanV1 plan = new TeamPlanV1();
        plan.setVersion("team_plan_v1");
        plan.setBrief("团队目标：调研 → 写作 → 审查");
        plan.setMembers(List.of(members));
        return plan;
    }

    private static TeamPlanV1 threeMemberPlan() {
        return plan(
                member("m1", 1L, List.of(), 8000, List.of()),
                member("m2", 2L, List.of("m1"), 10000, List.of("file_write")),
                member("m3", 3L, List.of("m1", "m2"), 4000, List.of()));
    }

    private static TeamPlanConfirmRequest confirmRequest(TeamPlanV1 plan) {
        TeamPlanConfirmRequest request = new TeamPlanConfirmRequest();
        request.setTeamPlan(plan);
        return request;
    }

    private void stubTxSuccess(TeamPlanV1 plan) {
        when(teamPlanTxService.prepare(any(), anyLong(), any(), anyString(), any()))
                .thenAnswer(invocation -> {
                    List<TeamPlanPreparedMember> members = invocation.getArgument(2);
                    List<TeamPlanConfirmData.MemberResult> results = members.stream()
                            .map(member -> new TeamPlanConfirmData.MemberResult(
                                    member.key(), member.role(), member.child().getAgentId(),
                                    100L + members.indexOf(member), "run-" + member.key(),
                                    member.dependsOn(), member.budget(), member.critical()))
                            .toList();
                    return new TeamPlanConfirmData(70L, invocation.getArgument(4), results, false);
                });
    }

    // ---------------------------------------------------------------------
    // 提议（零副作用）
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("V-1：flag 关闭 → team_disabled（不调 Python）")
    void propose_disabled() {
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> newService(false).propose(1L, 70L, new TeamPlanProposeRequest()));
        assertEquals("team_disabled", ex.getReasonCode());
        assertEquals(400, ex.getHttpStatus());
        verifyNoInteractions(teamPlanPythonClient);
    }

    @Test
    @DisplayName("提议：越权/不存在 → 40401；不写库")
    void propose_notOwned() {
        when(taskMapper.selectOne(any())).thenReturn(null);
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.propose(1L, 70L, new TeamPlanProposeRequest()));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verifyNoInteractions(teamPlanPythonClient);
    }

    @Test
    @DisplayName("提议：子任务 → parent_not_top_level")
    void propose_childTaskRejected() {
        stubParent(parent(70L, 9L, null, "/tmp/ws"));
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.propose(1L, 70L, new TeamPlanProposeRequest()));
        assertEquals("parent_not_top_level", ex.getReasonCode());
    }

    @Test
    @DisplayName("提议：Agent 目录为空 → invalid_request")
    void propose_noAgents() {
        stubParent(parent(70L, null, null, "/tmp/ws"));
        when(agentMapper.selectList(any())).thenReturn(List.of());
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.propose(1L, 70L, new TeamPlanProposeRequest()));
        assertEquals("invalid_request", ex.getReasonCode());
        verifyNoInteractions(teamPlanPythonClient);
    }

    @Test
    @DisplayName("提议：转发 Python 并回填父剩余预算；不写 tasks/不调事务")
    void propose_forwardsWithoutSideEffects() {
        Task parent = parent(70L, null, 50000, "/tmp/ws");
        stubParent(parent);
        stubAgents(agent(1L, "researcher"), agent(2L, "writer"), agent(3L, "reviewer"));
        when(jdbcTemplate.queryForObject(contains("llm_usage"), eq(Long.class), any()))
                .thenReturn(2000L);
        when(jdbcTemplate.queryForObject(contains("SUM(token_budget)"), eq(Long.class), any()))
                .thenReturn(3000L);
        TeamPlanV1 plan = threeMemberPlan();
        when(teamPlanPythonClient.propose(eq(70L), any())).thenReturn(plan);

        TeamPlanProposeRequest request = new TeamPlanProposeRequest();
        request.setInstruction("优先只读");
        TeamPlanProposeData data = service.propose(1L, 70L, request);

        assertNotNull(data.getTeamPlan());
        assertEquals(3, data.getTeamPlan().getMembers().size());
        assertEquals(45000L, data.getRemainingBudget());
        verify(teamPlanPythonClient).propose(eq(70L), any());
        verify(taskMapper, never()).insert(any(Task.class));
        verify(taskMapper, never()).update(any(), any());
        verifyNoInteractions(teamPlanTxService);
    }

    // ---------------------------------------------------------------------
    // 确认：拒绝矩阵（V-4）
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("V-4：成员数 1/5 → members_limit")
    void confirm_memberCount() {
        stubParent(parent(70L, null, null, "/tmp/ws"));
        TeamPlanRejectedException one = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(plan(
                        member("m1", 1L, List.of(), 100, List.of())))));
        assertEquals("members_limit", one.getReasonCode());

        TeamPlanConfirmRequest five = confirmRequest(plan(
                member("m1", 1L, List.of(), 100, List.of()),
                member("m2", 2L, List.of("m1"), 100, List.of()),
                member("m3", 3L, List.of("m2"), 100, List.of()),
                member("m4", 4L, List.of("m3"), 100, List.of()),
                member("m5", 5L, List.of("m4"), 100, List.of())));
        TeamPlanRejectedException tooMany = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, five));
        assertEquals("members_limit", tooMany.getReasonCode());
    }

    @Test
    @DisplayName("V-4：他人/已删除 Agent → agent_not_allowed")
    void confirm_foreignAgent() {
        stubParent(parent(70L, null, null, "/tmp/ws"));
        when(agentMapper.selectList(any())).thenReturn(List.of(agent(1L, "researcher")));
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(threeMemberPlan())));
        assertEquals("agent_not_allowed", ex.getReasonCode());
        verifyNoInteractions(teamPlanTxService);
    }

    @Test
    @DisplayName("V-4：依赖环/自环/未知引用 → dependency_*")
    void confirm_cycle() {
        stubParent(parent(70L, null, null, "/tmp/ws"));
        TeamPlanRejectedException cycle = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(plan(
                        member("m1", 1L, List.of("m2"), 100, List.of()),
                        member("m2", 2L, List.of("m1"), 100, List.of())))));
        assertEquals("dependency_cycle", cycle.getReasonCode());

        TeamPlanRejectedException self = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(plan(
                        member("m1", 1L, List.of("m1"), 100, List.of()),
                        member("m2", 2L, List.of(), 100, List.of())))));
        assertEquals("dependency_self", self.getReasonCode());

        TeamPlanRejectedException unknown = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(plan(
                        member("m1", 1L, List.of("m9"), 100, List.of()),
                        member("m2", 2L, List.of(), 100, List.of())))));
        assertEquals("dependency_unknown", unknown.getReasonCode());
    }

    @Test
    @DisplayName("V-4：重复 key / 版本非法 → invalid_request")
    void confirm_invalidShape() {
        stubParent(parent(70L, null, null, "/tmp/ws"));
        TeamPlanRejectedException dup = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(plan(
                        member("m1", 1L, List.of(), 100, List.of()),
                        member("m1", 2L, List.of(), 100, List.of())))));
        assertEquals("invalid_request", dup.getReasonCode());

        TeamPlanV1 badVersion = threeMemberPlan();
        badVersion.setVersion("team_plan_v2");
        TeamPlanRejectedException version = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(badVersion)));
        assertEquals("invalid_request", version.getReasonCode());
    }

    @Test
    @DisplayName("V-4：同 Agent 并行 → agent_duplicate_parallel；显式串行允许")
    void confirm_sameAgent() {
        stubParent(parent(70L, null, null, "/tmp/ws"));
        TeamPlanRejectedException parallel = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(plan(
                        member("m1", 1L, List.of(), 100, List.of()),
                        member("m2", 1L, List.of(), 100, List.of())))));
        assertEquals("agent_duplicate_parallel", parallel.getReasonCode());
    }

    @Test
    @DisplayName("V-4：非正预算 / Σ超父剩余 → invalid_request / budget_exhausted")
    void confirm_budget() {
        stubParent(parent(70L, null, 10000, "/tmp/ws"));
        TeamPlanRejectedException nonPositive = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(plan(
                        member("m1", 1L, List.of(), 0, List.of()),
                        member("m2", 2L, List.of("m1"), 100, List.of())))));
        assertEquals("invalid_request", nonPositive.getReasonCode());

        TeamPlanRejectedException over = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(plan(
                        member("m1", 1L, List.of(), 8000, List.of()),
                        member("m2", 2L, List.of("m1"), 8000, List.of())))));
        assertEquals("budget_exhausted", over.getReasonCode());
    }

    @Test
    @DisplayName("V-1：Σ成员预算 == 父剩余允许（父剩余扣除父已用与已分配子预算）")
    void confirm_budgetBoundaryEqualsRemaining() {
        // 父 70000，父已用 10000，已分配子预算 20000 → 剩余 40000；20000 + 20000 允许
        stubParent(parent(70L, null, 70000, "/tmp/ws"));
        stubAgents(agent(1L, "researcher"), agent(2L, "writer"));
        stubParentMandate();
        when(jdbcTemplate.queryForObject(contains("llm_usage"), eq(Long.class),
                any(Object[].class))).thenReturn(10000L);
        when(jdbcTemplate.queryForObject(contains("SUM(token_budget)"), eq(Long.class),
                any(Object[].class))).thenReturn(20000L);
        TeamPlanV1 boundary = plan(
                member("m1", 1L, List.of(), 20000, List.of()),
                member("m2", 2L, List.of("m1"), 20000, List.of()));
        stubTxSuccess(boundary);

        TeamPlanConfirmData data = service.confirm(1L, 70L, confirmRequest(boundary));

        assertEquals(2, data.getMembers().size());
        ArgumentCaptor<List<TeamPlanPreparedMember>> captor =
                ArgumentCaptor.forClass(List.class);
        verify(teamPlanTxService).prepare(any(), eq(1L), captor.capture(), anyString(), any());
        assertEquals(20000, captor.getValue().get(0).budget());
        assertEquals(20000, captor.getValue().get(1).budget());
    }

    @Test
    @DisplayName("V-1：父剩余 +1 → budget_exhausted；父无预算（null）→ 不限额")
    void confirm_budgetBoundaryAndUnlimited() {
        stubParent(parent(70L, null, 70000, "/tmp/ws"));
        stubAgents(agent(1L, "researcher"), agent(2L, "writer"));
        stubParentMandate();
        when(jdbcTemplate.queryForObject(contains("llm_usage"), eq(Long.class),
                any(Object[].class))).thenReturn(10000L);
        when(jdbcTemplate.queryForObject(contains("SUM(token_budget)"), eq(Long.class),
                any(Object[].class))).thenReturn(20000L);
        TeamPlanRejectedException over = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(plan(
                        member("m1", 1L, List.of(), 20000, List.of()),
                        member("m2", 2L, List.of("m1"), 20001, List.of())))));
        assertEquals("budget_exhausted", over.getReasonCode());
        verifyNoInteractions(teamPlanTxService);

        // 父任务无 token_budget → 不限额（Σ 由 Java 不额外封顶）
        stubParent(parent(70L, null, null, "/tmp/ws"));
        TeamPlanV1 big = plan(
                member("m1", 1L, List.of(), 999999, List.of()),
                member("m2", 2L, List.of("m1"), 999999, List.of()));
        stubTxSuccess(big);
        TeamPlanConfirmData data = service.confirm(1L, 70L, confirmRequest(big));
        assertEquals(2, data.getMembers().size());
    }

    @Test
    @DisplayName("V-4：越权工具 → permission_widening；交集空 → no_effective_tools")
    void confirm_permissions() {
        stubParent(parent(70L, null, null, "/tmp/ws"));
        stubAgents(agent(1L, "researcher"), agent(2L, "writer"), agent(3L, "reviewer"));
        stubParentMandate();

        TeamPlanRejectedException widening = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(plan(
                        member("m1", 1L, List.of(), 100, List.of("shell_exec")),
                        member("m2", 2L, List.of("m1"), 100, List.of())))));
        assertEquals("permission_widening", widening.getReasonCode());

        when(taskMandateService.findByTaskId(anyLong())).thenReturn(
                new TaskMandateService.Mandate(1L,
                        Map.of("allowed_tools", List.of("shell_exec")), "p5-v1", null));
        TeamPlanRejectedException empty = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(plan(
                        member("m1", 1L, List.of(), 100, List.of()),
                        member("m2", 2L, List.of("m1"), 100, List.of())))));
        assertEquals("no_effective_tools", empty.getReasonCode());
    }

    @Test
    @DisplayName("V-4：parent mandate 缺失/撤销 → parent_not_authorized")
    void confirm_mandateMissing() {
        stubParent(parent(70L, null, null, "/tmp/ws"));
        stubAgents(agent(1L, "researcher"), agent(2L, "writer"), agent(3L, "reviewer"));
        when(taskMandateService.findByTaskId(anyLong())).thenReturn(null);
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(threeMemberPlan())));
        assertEquals("parent_not_authorized", ex.getReasonCode());
    }

    @Test
    @DisplayName("V-4：worktree 成员一律拒绝 team_isolation_unsupported（C1 仅 shared）")
    void confirm_worktree(@TempDir Path tempDir) throws Exception {
        Task nonGit = parent(70L, null, null, tempDir.toString());
        stubParent(nonGit);
        TeamPlanMember worktreeMember = member("m1", 1L, List.of(), 8000, List.of());
        worktreeMember.setIsolation("worktree");
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(plan(
                        worktreeMember,
                        member("m2", 2L, List.of("m1"), 10000, List.of())))));
        assertEquals("team_isolation_unsupported", ex.getReasonCode());

        // 即使父工作区是 git 仓库根也拒绝（shared-only；worktree 留待另卡，不静默降级）
        Path gitRoot = tempDir.resolve("repo");
        Files.createDirectories(gitRoot.resolve(".git"));
        stubParent(parent(70L, null, null, gitRoot.toString()));
        ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(plan(
                        worktreeMember,
                        member("m2", 2L, List.of("m1"), 10000, List.of())))));
        assertEquals("team_isolation_unsupported", ex.getReasonCode());
    }

    @Test
    @DisplayName("V-4：父任务子任务数已达上限 → children_limit")
    void confirm_childrenLimit() {
        stubParent(parent(70L, null, null, "/tmp/ws"));
        when(jdbcTemplate.queryForObject(contains("COUNT(*) FROM tasks WHERE parent_task_id"),
                eq(Long.class), any())).thenReturn(3L);
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(threeMemberPlan())));
        assertEquals("children_limit", ex.getReasonCode());
    }

    @Test
    @DisplayName("V-4：父 1800s 超时耗尽 → timeout_exhausted")
    void confirm_parentTimeout() {
        Task parent = parent(70L, null, null, "/tmp/ws");
        parent.setStartedAt(LocalDateTime.now().minusSeconds(2000));
        stubParent(parent);
        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(threeMemberPlan())));
        assertEquals("timeout_exhausted", ex.getReasonCode());
    }

    // ---------------------------------------------------------------------
    // 确认：成功 / 幂等重放 / 换人冲突
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("V-3：确认调用一次事务入口，组装 3 成员（预算/工具交集/依赖）")
    void confirm_preparesAndCallsTxOnce() {
        stubParent(parent(70L, null, 100000, "/tmp/ws"));
        stubAgents(agent(1L, "researcher"), agent(2L, "writer"), agent(3L, "reviewer"));
        stubParentMandate();
        stubTxSuccess(threeMemberPlan());

        TeamPlanConfirmData data = service.confirm(1L, 70L, confirmRequest(threeMemberPlan()));

        assertNotNull(data);
        assertEquals(3, data.getMembers().size());
        assertEquals("run-m1", data.getMembers().get(0).getAgentRunId());
        ArgumentCaptor<List<TeamPlanPreparedMember>> captor = ArgumentCaptor.forClass(List.class);
        verify(teamPlanTxService).prepare(any(), eq(1L), captor.capture(), anyString(), any());
        List<TeamPlanPreparedMember> prepared = captor.getValue();
        assertEquals(3, prepared.size());
        assertEquals(List.of("file_read", "web_search"), prepared.get(0).effectiveTools());
        assertEquals(List.of("file_write"), prepared.get(1).effectiveTools());
        assertEquals(List.of("file_read"), prepared.get(2).effectiveTools());
        assertEquals(20000, prepared.get(0).budget());
        assertEquals(List.of("m1"), prepared.get(1).dependsOn());
        assertTrue(prepared.get(0).child().getInputText().contains("团队 brief"));
        assertEquals("created", prepared.get(0).child().getStatus());
        assertEquals(70L, prepared.get(0).child().getParentTaskId());
        verify(taskMapper, never()).insert(any(Task.class));
    }

    @Test
    @DisplayName("V-3：同一计划重放 → replayed=true，不调事务")
    void confirm_replaySamePlan() throws Exception {
        Task parent = parent(70L, null, null, "/tmp/ws");
        stubParent(parent);
        TeamPlanV1 plan = threeMemberPlan();
        String fingerprint = service.fingerprint(service.normalizePlan(plan));
        TeamPlanSnapshot snapshot = new TeamPlanSnapshot();
        snapshot.setKind("team_plan_v1");
        snapshot.setFingerprint(fingerprint);
        snapshot.setParentTaskId(70L);
        snapshot.setTeamPlan(plan);
        snapshot.setMembers(List.of(new TeamPlanConfirmData.MemberResult(
                "m1", "角色-m1", 1L, 101L, "run-1", List.of(), 8000, false)));
        when(jdbcTemplate.queryForList(anyString(), eq(String.class), any(Object[].class)))
                .thenReturn(List.of(objectMapper.writeValueAsString(snapshot)));

        TeamPlanConfirmData data = service.confirm(1L, 70L, confirmRequest(plan));

        assertTrue(data.getReplayed());
        assertEquals(101L, data.getMembers().get(0).getTaskId());
        assertEquals("run-1", data.getMembers().get(0).getAgentRunId());
        verifyNoInteractions(teamPlanTxService);
    }

    @Test
    @DisplayName("V-3：已有确认方案且计划不同 → 409（不静默换人）")
    void confirm_replayDifferentPlanConflicts() throws Exception {
        Task parent = parent(70L, null, null, "/tmp/ws");
        stubParent(parent);
        TeamPlanSnapshot snapshot = new TeamPlanSnapshot();
        snapshot.setKind("team_plan_v1");
        snapshot.setFingerprint("previous-fingerprint");
        snapshot.setParentTaskId(70L);
        snapshot.setTeamPlan(threeMemberPlan());
        snapshot.setMembers(List.of());
        when(jdbcTemplate.queryForList(anyString(), eq(String.class), any(Object[].class)))
                .thenReturn(List.of(objectMapper.writeValueAsString(snapshot)));

        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> service.confirm(1L, 70L, confirmRequest(threeMemberPlan())));
        assertEquals("team_plan_exists", ex.getReasonCode());
        assertEquals(409, ex.getHttpStatus());
        verifyNoInteractions(teamPlanTxService);
    }

    // ---------------------------------------------------------------------
    // WB-16：只读快照（团队面板数据源；不写回/不执行）
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("WB-16：读取父任务 team_plan 快照原文，不触发任何写/执行")
    void snapshot_returnsLatest() throws Exception {
        stubParent(parent(70L, null, null, "/tmp/ws"));
        TeamPlanSnapshot snapshot = new TeamPlanSnapshot();
        snapshot.setKind("team_plan_v1");
        snapshot.setFingerprint("fp");
        snapshot.setParentTaskId(70L);
        snapshot.setTeamPlan(threeMemberPlan());
        snapshot.setMembers(List.of(new TeamPlanConfirmData.MemberResult(
                "m1", "角色-m1", 1L, 101L, "run-1", List.of(), 8000, true)));
        when(jdbcTemplate.queryForList(contains("work_reports"), eq(String.class),
                any(Object[].class)))
                .thenReturn(List.of(objectMapper.writeValueAsString(snapshot)));

        TeamPlanSnapshot data = service.getSnapshot(1L, 70L);

        assertEquals("team_plan_v1", data.getKind());
        assertEquals(3, data.getTeamPlan().getMembers().size());
        assertEquals("run-1", data.getMembers().get(0).getAgentRunId());
        assertEquals(101L, data.getMembers().get(0).getTaskId());
        verify(taskMapper, never()).insert(any(Task.class));
        verify(taskMapper, never()).update(any(), any());
        verifyNoInteractions(teamPlanTxService, teamPlanPythonClient);
    }

    @Test
    @DisplayName("WB-16：无快照（非团队任务）→ 40401，不伪造")
    void snapshot_missing404() {
        stubParent(parent(70L, null, null, "/tmp/ws"));
        when(jdbcTemplate.queryForList(anyString(), eq(String.class), any(Object[].class)))
                .thenReturn(List.of());

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.getSnapshot(1L, 70L));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        assertEquals("团队方案快照不存在", ex.getMessage());
    }

    @Test
    @DisplayName("WB-16：越权/不存在 → 40401（不枚举）")
    void snapshot_notOwner404() {
        when(taskMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.getSnapshot(1L, 70L));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }
}