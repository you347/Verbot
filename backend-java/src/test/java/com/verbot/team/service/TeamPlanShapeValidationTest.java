package com.verbot.team.service;

import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.task.dto.TeamPlanMember;
import com.verbot.task.dto.TeamPlanV1;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.service.TaskMandateService;
import com.verbot.task.service.TeamPlanPythonClient;
import com.verbot.task.service.TeamPlanRejectedException;
import com.verbot.task.service.TeamPlanService;
import com.verbot.task.service.TeamPlanTxService;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.ObjectMapper;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.mock;

/**
 * WB-19 · 模板 plan 形态校验（复用 confirm 的 normalizePlan，additive 公共入口）。
 *
 * <p>证明 PUT/保存模板时的 {@code team_plan_v1} 形态校验与 confirm 同口径：
 * 版本/成员数/key/依赖环/预算正数。只校验形状，不触达任务/Agent/预算/mandate。</p>
 */
@ExtendWith(MockitoExtension.class)
class TeamPlanShapeValidationTest {

    @Mock
    private TaskMapper taskMapper;

    private TeamPlanService teamPlanService;

    @BeforeEach
    void setUp() {
        teamPlanService = new TeamPlanService(
                taskMapper,
                mock(AgentMapper.class),
                mock(AgentConfigAssembler.class),
                mock(TaskMandateService.class),
                mock(TeamPlanTxService.class),
                mock(TeamPlanPythonClient.class),
                mock(JdbcTemplate.class),
                new ObjectMapper(),
                true);
    }

    private static TeamPlanMember member(String key, long agentId, List<String> dependsOn) {
        TeamPlanMember member = new TeamPlanMember();
        member.setKey(key);
        member.setRole("研究者");
        member.setAgentId(agentId);
        member.setDescription("调研 " + key);
        member.setBudget(TeamPlanService.MIN_MEMBER_BUDGET);
        member.setDependsOn(dependsOn);
        return member;
    }

    @Test
    @DisplayName("合法 2 成员：归一化成功（isolation 缺省 shared）")
    void acceptsValidPlan() {
        TeamPlanV1 plan = new TeamPlanV1();
        plan.setVersion(TeamPlanService.TEAM_PLAN_VERSION);
        plan.setBrief("目标");
        plan.setMembers(List.of(
                member("m1", 5L, List.of()),
                member("m2", 6L, List.of("m1"))));

        TeamPlanV1 normalized = teamPlanService.validatePlanShape(plan);

        assertEquals(TeamPlanService.TEAM_PLAN_VERSION, normalized.getVersion());
        assertEquals(2, normalized.getMembers().size());
        assertEquals("shared", normalized.getMembers().get(0).getIsolation());
        assertEquals(List.of("m1"), normalized.getMembers().get(1).getDependsOn());
    }

    @Test
    @DisplayName("版本非法：invalid_request")
    void rejectsWrongVersion() {
        TeamPlanV1 plan = new TeamPlanV1();
        plan.setVersion("team_plan_v2");
        plan.setMembers(List.of(member("m1", 5L, List.of()), member("m2", 6L, List.of())));

        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> teamPlanService.validatePlanShape(plan));
        assertEquals("invalid_request", ex.getReasonCode());
    }

    @Test
    @DisplayName("成员数 1：members_limit")
    void rejectsMemberCount() {
        TeamPlanV1 plan = new TeamPlanV1();
        plan.setVersion(TeamPlanService.TEAM_PLAN_VERSION);
        plan.setMembers(List.of(member("m1", 5L, List.of())));

        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> teamPlanService.validatePlanShape(plan));
        assertEquals("members_limit", ex.getReasonCode());
    }

    @Test
    @DisplayName("依赖环：dependency_cycle")
    void rejectsCycle() {
        TeamPlanV1 plan = new TeamPlanV1();
        plan.setVersion(TeamPlanService.TEAM_PLAN_VERSION);
        plan.setMembers(List.of(
                member("m1", 5L, List.of("m2")),
                member("m2", 6L, List.of("m1"))));

        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> teamPlanService.validatePlanShape(plan));
        assertEquals("dependency_cycle", ex.getReasonCode());
    }

    @Test
    @DisplayName("预算非正：invalid_request")
    void rejectsNonPositiveBudget() {
        TeamPlanV1 plan = new TeamPlanV1();
        plan.setVersion(TeamPlanService.TEAM_PLAN_VERSION);
        TeamPlanMember first = member("m1", 5L, List.of());
        first.setBudget(0);
        plan.setMembers(List.of(first, member("m2", 6L, List.of())));

        TeamPlanRejectedException ex = assertThrows(TeamPlanRejectedException.class,
                () -> teamPlanService.validatePlanShape(plan));
        assertEquals("invalid_request", ex.getReasonCode());
    }
}