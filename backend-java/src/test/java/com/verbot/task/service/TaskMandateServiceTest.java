package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.agent.entity.AgentSkill;
import com.verbot.agent.entity.Skill;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.event.service.EventStore;
import com.verbot.testsupport.RealDbTestSupport;
import com.verbot.task.entity.Task;

import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.jdbc.support.GeneratedKeyHolder;
import org.springframework.jdbc.support.KeyHolder;

import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.sql.PreparedStatement;
import java.sql.Statement;
import java.time.LocalDateTime;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.argThat;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * P5/V3 {@link TaskMandateService} 测试。
 *
 * <p>两层覆盖：</p>
 * <ul>
 *   <li>Mockito：scope 工具集 = 绑定技能 ∩ active、{@code inferred} 禁止通配、
 *       撤销幂等、{@code assertActive} 撤销后 403；</li>
 *   <li>真实 MySQL（dev 3307）：issue → 1 行授权 + tasks.mandate_id 回填 + created 事件；
 *       revoke → revoked_at/事件；重复 revoke 幂等；backfill 工具集优先 task_steps、
 *       空则回退绑定技能，重复补发仍 1 行。临时行 finally 清理。</li>
 * </ul>
 *
 * <p>连不上 MySQL 时以 JUnit Assumption 跳过（报告如实写「未实测」），不用 H2/SQLite 冒充。</p>
 */
@ExtendWith(MockitoExtension.class)
class TaskMandateServiceTest {

    @Mock
    private JdbcTemplate jdbcTemplate;

    @Mock
    private AgentSkillMapper agentSkillMapper;

    @Mock
    private SkillMapper skillMapper;

    @Mock
    private EventStore eventStore;

    private TaskMandateService service;

    /** V2-A2：mandate scope 必须是真实 canonical 目录（Windows 上 /tmp 不是绝对路径）。 */
    @TempDir
    Path tempWorkspace;

    @BeforeEach
    void setUp() {
        service = new TaskMandateService(jdbcTemplate, agentSkillMapper, skillMapper,
                new ObjectMapper(), eventStore);
    }

    // ---------------------- Mockito 单测 ----------------------

    private static Task task(long id, long userId, long agentId, String workspace, String inputType) {
        Task task = new Task();
        task.setId(id);
        task.setUserId(userId);
        task.setAgentId(agentId);
        task.setWorkspacePath(workspace);
        task.setInputType(inputType);
        return task;
    }

    private static AgentSkill link(long skillId) {
        AgentSkill link = new AgentSkill();
        link.setSkillId(skillId);
        return link;
    }

    private static Skill skill(long id, String code, boolean active) {
        Skill skill = new Skill();
        skill.setId(id);
        skill.setSkillCode(code);
        skill.setIsActive(active);
        return skill;
    }

    @Test
    @DisplayName("issue：scope 工具集 = 绑定技能 ∩ active（去重排序），scope/policy 稳定可复算")
    void issue_scopeUsesActiveBoundSkills() {
        when(agentSkillMapper.selectList(any())).thenReturn(List.of(link(1L), link(2L), link(3L), link(4L)));
        when(skillMapper.selectBatchIds(any())).thenReturn(List.of(
                skill(1L, "file_write", true),
                skill(2L, "file_read", true),
                skill(3L, "shell_exec", false),
                skill(4L, "  ", true)));
        when(jdbcTemplate.update(anyString(), any(Object[].class))).thenReturn(1);
        when(jdbcTemplate.queryForObject(anyString(), eq(Long.class), eq(42L))).thenReturn(99L);

        String workspace = tempWorkspace.toString();
        TaskMandateService.Mandate mandate = service.issue(
                task(42L, 1L, 5L, workspace, "text"));

        assertEquals(99L, mandate.id());
        assertTrue(mandate.active());
        assertEquals(workspace, mandate.scope().get("workspace_path"));
        assertEquals(List.of("file_read", "file_write"), mandate.scope().get("allowed_tools"));
        assertEquals(Boolean.TRUE, mandate.scope().get("write_outputs"));
        assertFalse(String.valueOf(mandate.scope().get("allowed_tools")).contains("*"),
                "explicit 授权也不应出现通配工具");

        String expected = sha256("{\"workspace_path\":\"" + workspace.replace("\\", "\\\\")
                + "\",\"allowed_tools\":[\"file_read\",\"file_write\"],"
                + "\"write_outputs\":true}|file_read,file_write|p5-v1");
        assertEquals(expected, mandate.policyVersion());

        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("INSERT INTO task_mandates")),
                eq(42L), eq(1L), eq(5L), eq("explicit"), eq("user"), anyString(), anyString());
        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("UPDATE tasks SET mandate_id")), eq(99L), eq(42L));
        verify(eventStore).appendBusinessEvent(argThat(e ->
                "created".equals(e.eventType()) && Long.valueOf(42L).equals(e.taskId())
                        && "task:42:created".equals(e.semanticKey())));
    }

    @Test
    @DisplayName("issue：input_type=voice 时 origin=voice")
    void issue_voiceOrigin() {
        when(agentSkillMapper.selectList(any())).thenReturn(List.of());
        when(jdbcTemplate.update(anyString(), any(Object[].class))).thenReturn(1);
        when(jdbcTemplate.queryForObject(anyString(), eq(Long.class), eq(7L))).thenReturn(70L);

        service.issue(task(7L, 1L, 5L, tempWorkspace.toString(), "voice"));

        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("INSERT INTO task_mandates")),
                eq(7L), eq(1L), eq(5L), eq("explicit"), eq("voice"), anyString(), anyString());
    }

    @Test
    @DisplayName("V2-A2：非法 workspace → 40001，且不 INSERT mandate/不回填 tasks")
    void issue_invalidWorkspaceRejectedBeforeInsert() {
        for (String workspace : new String[]{"", "   ", "relative/ws",
                tempWorkspace.resolve("missing").toString()}) {
            BusinessException ex = assertThrows(BusinessException.class,
                    () -> service.issue(task(42L, 1L, 5L, workspace, "text")));
            assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        }
        verify(jdbcTemplate, never()).update(anyString(), any(Object[].class));
        verify(eventStore, never()).appendBusinessEvent(any());
    }

    @Test
    @DisplayName("inferred 授权不得出现 [\"*\"]（本次默认 explicit，规则落为校验）")
    void inferredWildcardRejected() {
        BusinessException ex = assertThrows(BusinessException.class,
                () -> TaskMandateService.ensureNoWildcardForInferred("inferred", List.of("*")));
        assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
        assertDoesNotThrow(() -> TaskMandateService.ensureNoWildcardForInferred("explicit", List.of("*")));
        assertDoesNotThrow(() -> TaskMandateService.ensureNoWildcardForInferred("inferred",
                List.of("file_read")));
    }

    @Test
    @DisplayName("assertActive：已撤销 → 403（40301）")
    void assertActive_revokedRejected() {
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("id", 99L);
        row.put("scope_json", "{}");
        row.put("policy_version", "pv");
        row.put("revoked_at", LocalDateTime.of(2026, 1, 1, 0, 0));
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of(row));

        BusinessException ex = assertThrows(BusinessException.class, () -> service.assertActive(42L));

        assertEquals(ResultCode.FORBIDDEN.getCode(), ex.getCode());
        assertTrue(ex.getMessage().contains("任务未授权或授权已撤销"));
    }

    @Test
    @DisplayName("assertActive：无授权 → 403")
    void assertActive_missingRejected() {
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of());

        BusinessException ex = assertThrows(BusinessException.class, () -> service.assertActive(42L));

        assertEquals(ResultCode.FORBIDDEN.getCode(), ex.getCode());
    }

    @Test
    @DisplayName("revoke：已撤销 → 幂等返回原 revoked_at，不再 UPDATE / 写事件")
    void revoke_idempotentWhenAlreadyRevoked() {
        LocalDateTime revokedAt = LocalDateTime.of(2026, 1, 2, 3, 4);
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("id", 99L);
        row.put("scope_json", "{}");
        row.put("policy_version", "pv");
        row.put("revoked_at", revokedAt);
        when(jdbcTemplate.queryForObject(anyString(), eq(Long.class), eq(42L), eq(1L))).thenReturn(1L);
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of(row));

        LocalDateTime result = service.revoke(1L, 42L, "再次撤销");

        assertSame(revokedAt, result);
        verify(jdbcTemplate, never()).update(anyString(), any(Object[].class));
    }

    @Test
    @DisplayName("revoke：首次撤销写 revoked_at/revoked_by/revoke_reason + task_events")
    void revoke_writesFieldsAndEvent() {
        LocalDateTime revokedAt = LocalDateTime.of(2026, 1, 3, 4, 5);
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("id", 99L);
        row.put("scope_json", "{}");
        row.put("policy_version", "pv");
        row.put("revoked_at", null);
        when(jdbcTemplate.queryForObject(anyString(), eq(Long.class), eq(42L), eq(1L))).thenReturn(1L);
        when(jdbcTemplate.queryForList(anyString(), any(Object[].class))).thenReturn(List.of(row));
        when(jdbcTemplate.update(anyString(), any(Object[].class))).thenReturn(1);
        when(jdbcTemplate.queryForObject(anyString(), eq(LocalDateTime.class), eq(42L)))
                .thenReturn(revokedAt);

        LocalDateTime result = service.revoke(1L, 42L, "  用户撤销  ");

        assertEquals(revokedAt, result);
        verify(jdbcTemplate).update(
                argThat(sql -> sql.contains("UPDATE task_mandates SET revoked_at")),
                eq(1L), eq("用户撤销"), eq(42L));
        verify(eventStore).appendBusinessEvent(argThat(e ->
                "mandate_revoked".equals(e.eventType()) && Long.valueOf(42L).equals(e.taskId())
                        && e.payloadJson().contains("用户撤销")));
    }

    @Test
    @DisplayName("revoke：非本人任务 → 404")
    void revoke_notOwner() {
        when(jdbcTemplate.queryForObject(anyString(), eq(Long.class), eq(42L), eq(1L))).thenReturn(0L);

        BusinessException ex = assertThrows(BusinessException.class, () -> service.revoke(1L, 42L, null));

        assertEquals(ResultCode.NOT_FOUND.getCode(), ex.getCode());
    }

    // ---------------------- 真实 MySQL 集成测 ----------------------

    private static JdbcTemplate realJdbc;
    private static TaskMandateService realService;
    private static TaskMandateBackfillRunner realRunner;
    private static volatile boolean dbAvailable;
    private static String dbUnavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
        if (!RealDbTestSupport.isAvailable()) {
            dbUnavailableReason = RealDbTestSupport.unavailableReason();
            dbAvailable = false;
            return;
        }
        try {
            DriverManagerDataSource dataSource =
                    (DriverManagerDataSource) RealDbTestSupport.dataSource();
            JdbcTemplate jdbc = RealDbTestSupport.jdbcTemplate();

            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(AgentSkillMapper.class);
            configuration.addMapper(SkillMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            SqlSessionTemplate template = new SqlSessionTemplate(factory);
            AgentSkillMapper agentSkillMapper = template.getMapper(AgentSkillMapper.class);
            SkillMapper skillMapper = template.getMapper(SkillMapper.class);

            realJdbc = jdbc;
            realService = new TaskMandateService(jdbc, agentSkillMapper, skillMapper,
                    new ObjectMapper(), new EventStore(jdbc));
            realRunner = new TaskMandateBackfillRunner(realService, jdbc);
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @Test
    @DisplayName("真实 MySQL：issue → 1 行授权 + tasks.mandate_id 回填 + created 事件；revoke/幂等/403")
    void realDb_issueThenRevoke() throws IOException {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        Path workspace = Files.createDirectories(tempWorkspace.resolve("mandate-real"));
        long taskId = insertTask(workspace.toString(), "text");
        try {
            Task task = task(taskId, 1L, 1L, workspace.toString(), "text");
            TaskMandateService.Mandate mandate = realService.issue(task);

            Integer mandateRows = realJdbc.queryForObject(
                    "SELECT COUNT(*) FROM task_mandates WHERE task_id = ?", Integer.class, taskId);
            assertEquals(1, mandateRows, "一任务一授权");

            Long mandateIdInTask = realJdbc.queryForObject(
                    "SELECT mandate_id FROM tasks WHERE id = ?", Long.class, taskId);
            assertEquals(mandate.id(), mandateIdInTask, "tasks.mandate_id 必须回填");

            Integer createdEvents = realJdbc.queryForObject(
                    "SELECT COUNT(*) FROM task_events WHERE task_id = ? AND event_type = 'created'",
                    Integer.class, taskId);
            assertEquals(1, createdEvents, "签发必须写 1 条 created 事件");
            String createdPayload = realJdbc.queryForObject(
                    "SELECT payload FROM task_events WHERE task_id = ? AND event_type = 'created'",
                    String.class, taskId);
            assertNotNull(createdPayload);
            assertTrue(createdPayload.contains(String.valueOf(mandate.id())),
                    "created 事件 payload 应含 mandate_id，实际=" + createdPayload);

            List<String> expectedTools = realService.loadBoundToolCodes(1L);
            assertFalse(expectedTools.isEmpty(), "种子数据应给 Agent 1 绑定技能");
            assertEquals(expectedTools, mandate.scope().get("allowed_tools"));

            LocalDateTime firstRevoke = realService.revoke(1L, taskId, "test revoke");
            assertNotNull(firstRevoke);
            Map<String, Object> revoked = realJdbc.queryForMap(
                    "SELECT revoked_at, revoked_by, revoke_reason FROM task_mandates WHERE task_id = ?",
                    taskId);
            assertNotNull(revoked.get("revoked_at"));
            assertEquals(1L, ((Number) revoked.get("revoked_by")).longValue());
            assertEquals("test revoke", revoked.get("revoke_reason"));

            Integer revokedEvents = realJdbc.queryForObject(
                    "SELECT COUNT(*) FROM task_events WHERE task_id = ? AND event_type = 'mandate_revoked'",
                    Integer.class, taskId);
            assertEquals(1, revokedEvents, "首次撤销写 1 条 mandate_revoked");

            LocalDateTime secondRevoke = realService.revoke(1L, taskId, "again");
            assertEquals(firstRevoke, secondRevoke, "重复撤销必须幂等返回首次 revoked_at");
            Integer revokedEventsAfter = realJdbc.queryForObject(
                    "SELECT COUNT(*) FROM task_events WHERE task_id = ? AND event_type = 'mandate_revoked'",
                    Integer.class, taskId);
            assertEquals(1, revokedEventsAfter, "重复撤销不得再写事件");

            BusinessException ex = assertThrows(BusinessException.class, () -> realService.assertActive(taskId));
            assertEquals(ResultCode.FORBIDDEN.getCode(), ex.getCode());
        } finally {
            cleanup(taskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：backfill 优先 task_steps、空则回退绑定技能，重复补发仍 1 行")
    void realDb_backfillIdempotentAndToolFallback() throws IOException {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        Path fallbackWorkspace = Files.createDirectories(tempWorkspace.resolve("backfill-fallback"));
        Path stepWorkspace = Files.createDirectories(tempWorkspace.resolve("backfill-steps"));
        long fallbackTaskId = insertTask(fallbackWorkspace.toString(), "text");
        long stepTaskId = insertTask(stepWorkspace.toString(), "text");
        try {
            assertTrue(realRunner.backfillTask(fallbackTaskId), "无 task_steps 的任务应补发成功");
            Map<String, Object> fallbackScope = scopeOf(fallbackTaskId);
            assertEquals(realService.loadBoundToolCodes(1L), fallbackScope.get("allowed_tools"),
                    "工具集为空时应回退 Agent 绑定技能");

            // 把 tasks.mandate_id 还原为 NULL 再跑一次：唯一键幂等，不得产生第二行
            realJdbc.update("UPDATE tasks SET mandate_id = NULL WHERE id = ?", fallbackTaskId);
            assertTrue(realRunner.backfillTask(fallbackTaskId), "已有授权时应只回填 tasks.mandate_id");
            assertEquals(1, countMandates(fallbackTaskId), "重复补发仍应只有 1 行");
            assertNotNull(realJdbc.queryForObject(
                    "SELECT mandate_id FROM tasks WHERE id = ?", Long.class, fallbackTaskId));

            realJdbc.update("INSERT INTO task_steps (task_id, step_order, description, tool_used)"
                    + " VALUES (?, 1, 'read', 'file_read')", stepTaskId);
            realJdbc.update("INSERT INTO task_steps (task_id, step_order, description, tool_used)"
                    + " VALUES (?, 2, 'write', 'file_write')", stepTaskId);
            realJdbc.update("INSERT INTO task_steps (task_id, step_order, description, tool_used)"
                    + " VALUES (?, 3, 'read again', 'file_read')", stepTaskId);

            assertTrue(realRunner.backfillTask(stepTaskId), "有 task_steps 的任务应补发成功");
            assertEquals(List.of("file_read", "file_write"), scopeOf(stepTaskId).get("allowed_tools"),
                    "有 task_steps 时必须优先生效已用工具（去重排序）");
            assertEquals(1, countMandates(stepTaskId));
        } finally {
            cleanup(fallbackTaskId);
            cleanup(stepTaskId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：findStatus active→revoked；跨任务/不存在统一 404（不枚举）")
    void realDb_findStatusActiveRevokedAndCrossTask() throws IOException {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        Path workspaceA = Files.createDirectories(tempWorkspace.resolve("status-a"));
        Path workspaceB = Files.createDirectories(tempWorkspace.resolve("status-b"));
        long taskA = insertTask(workspaceA.toString(), "text");
        long taskB = insertTask(workspaceB.toString(), "text");
        try {
            TaskMandateService.Mandate mandate = realService.issue(
                    task(taskA, 1L, 1L, workspaceA.toString(), "text"));

            TaskMandateService.MandateStatusView active =
                    realService.findStatus(taskA, mandate.id());
            assertTrue(active.active(), "revoked_at IS NULL 必须 active");
            assertFalse(active.revoked());
            assertNull(active.revokedAt());
            assertEquals(mandate.policyVersion(), active.policyVersion());
            assertEquals(scopeOf(taskA).get("workspace_path"), active.workspacePath());
            assertEquals(scopeOf(taskA).get("allowed_tools"), active.allowedTools());

            // 跨任务：mandate 存在但不属于 taskB → 404
            BusinessException cross = assertThrows(BusinessException.class,
                    () -> realService.findStatus(taskB, mandate.id()));
            assertEquals(ResultCode.NOT_FOUND.getCode(), cross.getCode());

            // 不存在：同一任务下不存在的 mandate → 404
            BusinessException missing = assertThrows(BusinessException.class,
                    () -> realService.findStatus(taskA, mandate.id() + 999_999L));
            assertEquals(ResultCode.NOT_FOUND.getCode(), missing.getCode());

            realService.revoke(1L, taskA, "r12j status");
            TaskMandateService.MandateStatusView revoked =
                    realService.findStatus(taskA, mandate.id());
            assertFalse(revoked.active());
            assertTrue(revoked.revoked());
            assertNotNull(revoked.revokedAt());
        } finally {
            cleanup(taskA);
            cleanup(taskB);
        }
    }

    // ---------------------- 工具 ----------------------

    private static Map<String, Object> scopeOf(long taskId) {
        String json = realJdbc.queryForObject(
                "SELECT scope_json FROM task_mandates WHERE task_id = ?", String.class, taskId);
        try {
            @SuppressWarnings("unchecked")
            Map<String, Object> scope = new ObjectMapper().readValue(json, Map.class);
            return scope;
        } catch (RuntimeException e) {
            throw new IllegalStateException("scope_json 解析失败：" + json, e);
        }
    }

    private static int countMandates(long taskId) {
        Integer count = realJdbc.queryForObject(
                "SELECT COUNT(*) FROM task_mandates WHERE task_id = ?", Integer.class, taskId);
        return count == null ? 0 : count;
    }

    /** 用现有 user_id=1 / agent_id=1 插一条临时任务，返回自增 ID。 */
    private static long insertTask(String workspace, String inputType) {
        KeyHolder keyHolder = new GeneratedKeyHolder();
        realJdbc.update(connection -> {
            PreparedStatement ps = connection.prepareStatement(
                    "INSERT INTO tasks (user_id, agent_id, title, input_text, input_type,"
                            + " command_mode, workspace_path, status, retry_count)"
                            + " VALUES (1, 1, 'v3-mandate-test', 'test', ?, 'goal', ?, 'created', 0)",
                    Statement.RETURN_GENERATED_KEYS);
            ps.setString(1, inputType);
            ps.setString(2, workspace);
            return ps;
        }, keyHolder);
        Number key = keyHolder.getKey();
        if (key == null) {
            throw new IllegalStateException("临时 task 插入未返回自增 ID");
        }
        return key.longValue();
    }

    private static void cleanup(long taskId) {
        realJdbc.update("DELETE FROM task_events WHERE task_id = ?", taskId);
        realJdbc.update("DELETE FROM task_mandates WHERE task_id = ?", taskId);
        realJdbc.update("DELETE FROM task_steps WHERE task_id = ?", taskId);
        realJdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }

    private static String sha256(String message) {
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(digest.digest(message.getBytes(StandardCharsets.UTF_8)));
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
    }
}
