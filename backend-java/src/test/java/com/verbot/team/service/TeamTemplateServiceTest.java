package com.verbot.team.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.TeamPlanMember;
import com.verbot.task.dto.TeamPlanSnapshot;
import com.verbot.task.dto.TeamPlanV1;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.service.TeamPlanService;
import com.verbot.team.dto.request.TeamTemplateCreateRequest;
import com.verbot.team.dto.request.TeamTemplateUpdateRequest;
import com.verbot.team.dto.response.TeamTemplateDeleteData;
import com.verbot.team.dto.response.TeamTemplateDetail;
import com.verbot.team.dto.response.TeamTemplateItem;
import com.verbot.team.dto.response.TeamTemplateUseData;
import com.verbot.team.entity.TeamTemplate;
import com.verbot.team.mapper.TeamTemplateMapper;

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
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * WB-19 Stage C3 · 团队模板服务单测（纯 Mockito，不连 MySQL）。
 *
 * <p>覆盖卡验收 V-2/V-3：从已确认 work_reports 快照保存（不信任客户端 plan）、
 * 未确认 400/越权 404、列表 owner 过滤 + 分页、详情/更新/软删/use 的 owner-only 与
 * 软删后 404、use_count+1、plan 形态校验结果透传。</p>
 */
@ExtendWith(MockitoExtension.class)
class TeamTemplateServiceTest {

    @Mock
    private TeamTemplateMapper teamTemplateMapper;
    @Mock
    private TaskMapper taskMapper;
    @Mock
    private TeamPlanService teamPlanService;
    @Mock
    private JdbcTemplate jdbcTemplate;

    private final ObjectMapper objectMapper = new ObjectMapper();

    private TeamTemplateService service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant =
                new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TeamTemplate.class);
    }

    @BeforeEach
    void setUp() {
        service = new TeamTemplateService(teamTemplateMapper, taskMapper, teamPlanService,
                jdbcTemplate, objectMapper);
    }

    // ---------------------------------------------------------------------
    // 夹具
    // ---------------------------------------------------------------------

    private static Task task(long id, long userId) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(userId);
        task.setIsDeleted(0);
        return task;
    }

    private static TeamPlanMember member(String key) {
        TeamPlanMember member = new TeamPlanMember();
        member.setKey(key);
        member.setRole("研究者");
        member.setAgentId(key.equals("m1") ? 5L : 6L);
        member.setDescription("调研 " + key);
        member.setBudget(1000);
        member.setDependsOn(List.of());
        return member;
    }

    private static TeamPlanV1 plan() {
        TeamPlanV1 plan = new TeamPlanV1();
        plan.setVersion(TeamPlanService.TEAM_PLAN_VERSION);
        plan.setBrief("团队目标");
        plan.setMembers(List.of(member("m1"), member("m2")));
        return plan;
    }

    private String snapshotJson() {
        TeamPlanSnapshot snapshot = new TeamPlanSnapshot();
        snapshot.setKind("team_plan_v1");
        snapshot.setParentTaskId(7L);
        snapshot.setTeamPlan(plan());
        try {
            return objectMapper.writeValueAsString(snapshot);
        } catch (RuntimeException ex) {
            throw new IllegalStateException(ex);
        }
    }

    private static TeamTemplate template(long id, long userId) {
        TeamTemplate entity = new TeamTemplate();
        entity.setId(id);
        entity.setUserId(userId);
        entity.setName("调研模板");
        entity.setDescription("两成员");
        entity.setBrief("团队目标");
        entity.setPlanJson("{}");
        entity.setSourceTaskId(7L);
        entity.setUseCount(2);
        entity.setIsDeleted(false);
        entity.setCreatedAt(LocalDateTime.of(2026, 11, 24, 10, 0));
        entity.setUpdatedAt(LocalDateTime.of(2026, 11, 24, 11, 0));
        return entity;
    }

    private TeamTemplateCreateRequest createRequest(Long taskId, String name) {
        TeamTemplateCreateRequest request = new TeamTemplateCreateRequest();
        request.setTaskId(taskId);
        request.setName(name);
        request.setDescription("  两成员模板  ");
        return request;
    }

    // ---------------------------------------------------------------------
    // create
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("保存模板：读已确认快照 + 形态校验，落库 plan_json 不采信客户端")
    void create_fromConfirmedSnapshot() {
        when(taskMapper.selectOne(any())).thenReturn(task(7L, 1L));
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class)))
                .thenReturn(List.of(Map.of("conclusions", snapshotJson())));
        when(teamPlanService.validatePlanShape(any())).thenReturn(plan());
        when(teamTemplateMapper.insert(any(TeamTemplate.class))).thenAnswer(invocation -> {
            TeamTemplate entity = invocation.getArgument(0);
            entity.setId(99L);
            return 1;
        });

        TeamTemplateDetail detail = service.create(1L, createRequest(7L, "  调研模板  "));

        assertEquals(99L, detail.getId());
        assertEquals("调研模板", detail.getName());
        assertEquals("两成员模板", detail.getDescription());
        assertEquals(7L, detail.getSourceTaskId());
        assertEquals(0, detail.getUseCount());
        assertNotNull(detail.getPlan());
        assertEquals(2, detail.getPlan().getMembers().size());

        ArgumentCaptor<TeamTemplate> captor = ArgumentCaptor.forClass(TeamTemplate.class);
        verify(teamTemplateMapper).insert(captor.capture());
        TeamTemplate saved = captor.getValue();
        assertEquals(1L, saved.getUserId());
        assertFalse(saved.getIsDeleted());
        assertTrue(saved.getPlanJson().contains("\"version\":\"team_plan_v1\""));
        assertTrue(saved.getPlanJson().contains("\"team_plan_v1\""));
        assertEquals("团队目标", saved.getBrief());
        verify(teamPlanService).validatePlanShape(any());
    }

    @Test
    @DisplayName("未确认团队方案：400 + team_plan_missing，不写模板")
    void create_rejectsUnconfirmed() {
        when(taskMapper.selectOne(any())).thenReturn(task(7L, 1L));
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of());

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.create(1L, createRequest(7L, "模板")));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertTrue(ex.getMessage().startsWith("team_plan_missing"));
        verifyNoInteractions(teamTemplateMapper);
    }

    @Test
    @DisplayName("来源任务不存在/越权：404，不读快照不写模板")
    void create_rejectsForeignTask() {
        when(taskMapper.selectOne(any())).thenReturn(null);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.create(1L, createRequest(7L, "模板")));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
        verifyNoInteractions(jdbcTemplate, teamTemplateMapper);
    }

    @Test
    @DisplayName("快照 plan 形态非法：透传 400 + reason_code")
    void create_rejectsInvalidPlanShape() {
        when(taskMapper.selectOne(any())).thenReturn(task(7L, 1L));
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class)))
                .thenReturn(List.of(Map.of("conclusions", snapshotJson())));
        when(teamPlanService.validatePlanShape(any())).thenThrow(
                new com.verbot.task.service.TeamPlanRejectedException("members_limit", "成员数非法"));

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.create(1L, createRequest(7L, "模板")));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertEquals("members_limit：成员数非法", ex.getMessage());
        verify(teamTemplateMapper, never()).insert(any(TeamTemplate.class));
    }

    @Test
    @DisplayName("名称为空/超长：400 invalid_request")
    void create_rejectsBadName() {
        BusinessException blank = assertThrows(BusinessException.class,
                () -> service.create(1L, createRequest(7L, "   ")));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), blank.getCode());
        assertTrue(blank.getMessage().startsWith("invalid_request"));

        String longName = "x".repeat(TeamTemplateService.MAX_NAME_CHARS + 1);
        BusinessException tooLong = assertThrows(BusinessException.class,
                () -> service.create(1L, createRequest(7L, longName)));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), tooLong.getCode());
        verifyNoInteractions(taskMapper, teamTemplateMapper);
    }

    // ---------------------------------------------------------------------
    // list / get
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("列表：owner + 未删除过滤、默认分页与字段映射")
    void list_ownerScoped() {
        when(teamTemplateMapper.selectCount(any())).thenReturn(2L);
        when(teamTemplateMapper.selectList(any())).thenReturn(List.of(template(1L, 1L), template(2L, 1L)));

        PageResult<TeamTemplateItem> page = service.list(1L, 1, 20);

        assertEquals(2, page.getRecords().size());
        assertEquals(2L, page.getTotal());
        assertEquals(1, page.getPage());
        assertEquals(20, page.getSize());
        TeamTemplateItem item = page.getRecords().get(0);
        assertEquals("调研模板", item.getName());
        assertEquals(7L, item.getSourceTaskId());
        assertEquals(2, item.getUseCount());

        ArgumentCaptor<LambdaQueryWrapper<TeamTemplate>> captor =
                ArgumentCaptor.forClass(LambdaQueryWrapper.class);
        verify(teamTemplateMapper).selectCount(captor.capture());
        String sql = captor.getValue().getSqlSegment();
        assertTrue(sql.contains("user_id"));
        assertTrue(sql.contains("is_deleted"));
        verify(teamTemplateMapper).selectList(captor.capture());
    }

    @Test
    @DisplayName("列表分页参数归一化：page<1→1，size>100→100")
    void list_normalizesPaging() {
        when(teamTemplateMapper.selectCount(any())).thenReturn(0L);
        when(teamTemplateMapper.selectList(any())).thenReturn(List.of());

        PageResult<TeamTemplateItem> page = service.list(1L, 0, 999);

        assertEquals(1, page.getPage());
        assertEquals(100, page.getSize());
    }

    @Test
    @DisplayName("详情：owner-only；不存在/越权/软删 404")
    void get_ownerOnly() {
        when(teamTemplateMapper.selectOne(any())).thenReturn(template(5L, 1L));
        TeamTemplateDetail detail = service.get(1L, 5L);
        assertEquals(5L, detail.getId());
        assertEquals(2, detail.getUseCount());

        when(teamTemplateMapper.selectOne(any())).thenReturn(null);
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.get(2L, 5L));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    // ---------------------------------------------------------------------
    // update / delete / use
    // ---------------------------------------------------------------------

    @Test
    @DisplayName("更新：空请求 400；owner 条件 update 0 行 → 404")
    void update_guards() {
        BusinessException empty = assertThrows(BusinessException.class,
                () -> service.update(1L, 5L, new TeamTemplateUpdateRequest()));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), empty.getCode());
        verifyNoInteractions(teamTemplateMapper);

        TeamTemplateUpdateRequest request = new TeamTemplateUpdateRequest();
        request.setName("新名字");
        when(teamTemplateMapper.update(isNull(), any())).thenReturn(0);
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.update(2L, 5L, request));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("更新 plan：校验形态并回读详情")
    void update_plan() {
        TeamTemplateUpdateRequest request = new TeamTemplateUpdateRequest();
        request.setPlan(plan());
        when(teamPlanService.validatePlanShape(any())).thenReturn(plan());
        when(teamTemplateMapper.update(isNull(), any())).thenReturn(1);
        TeamTemplate updated = template(5L, 1L);
        try {
            updated.setPlanJson(objectMapper.writeValueAsString(plan()));
        } catch (RuntimeException ex) {
            throw new IllegalStateException(ex);
        }
        when(teamTemplateMapper.selectOne(any())).thenReturn(updated);

        TeamTemplateDetail detail = service.update(1L, 5L, request);

        assertEquals(5L, detail.getId());
        assertEquals("团队目标", detail.getPlan().getBrief());
        verify(teamPlanService).validatePlanShape(any());
    }

    @Test
    @DisplayName("软删：只置 is_deleted；0 行 → 404")
    void delete_soft() {
        when(teamTemplateMapper.update(isNull(), any())).thenReturn(1);
        TeamTemplateDeleteData data = service.delete(1L, 5L);
        assertEquals(5L, data.getId());
        assertTrue(data.getDeleted());

        when(teamTemplateMapper.update(isNull(), any())).thenReturn(0);
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.delete(2L, 5L));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("use：原子 +1 后返回最新计数；0 行 → 404")
    void use_increments() {
        when(teamTemplateMapper.update(isNull(), any())).thenReturn(1);
        TeamTemplate used = template(5L, 1L);
        used.setUseCount(3);
        used.setLastUsedAt(LocalDateTime.of(2026, 11, 24, 12, 0));
        when(teamTemplateMapper.selectOne(any())).thenReturn(used);

        TeamTemplateUseData data = service.use(1L, 5L);

        assertEquals(3, data.getUseCount());
        assertNotNull(data.getLastUsedAt());

        when(teamTemplateMapper.update(isNull(), any())).thenReturn(0);
        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.use(2L, 5L));
        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("详情 plan_json 损坏：500，不伪造计划")
    void get_corruptPlan() {
        TeamTemplate corrupt = template(5L, 1L);
        corrupt.setPlanJson("not-json");
        when(teamTemplateMapper.selectOne(any())).thenReturn(corrupt);

        BusinessException ex = assertThrows(BusinessException.class,
                () -> service.get(1L, 5L));
        assertEquals(ResultCode.INTERNAL_ERROR.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("描述空白归一化为 null（列表/详情一致）")
    void create_blankDescription() {
        TeamTemplateCreateRequest request = createRequest(7L, "模板");
        request.setDescription("   ");
        when(taskMapper.selectOne(any())).thenReturn(task(7L, 1L));
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class)))
                .thenReturn(List.of(Map.of("conclusions", snapshotJson())));
        when(teamPlanService.validatePlanShape(any())).thenReturn(plan());
        when(teamTemplateMapper.insert(any(TeamTemplate.class))).thenAnswer(invocation -> {
            TeamTemplate entity = invocation.getArgument(0);
            entity.setId(99L);
            return 1;
        });

        TeamTemplateDetail detail = service.create(1L, request);
        assertNull(detail.getDescription());
    }
}