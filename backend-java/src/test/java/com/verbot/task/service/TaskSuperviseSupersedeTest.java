package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.agent.entity.AgentSkill;
import com.verbot.agent.entity.Skill;
import com.verbot.agent.mapper.AgentSkillMapper;
import com.verbot.agent.mapper.SkillMapper;
import com.verbot.event.service.EventStore;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskRun;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskRunMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

import tools.jackson.databind.ObjectMapper;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * P5/B8 重复 supervise 收口测试（真实 MySQL dev 库 3307，不 mock 数据库层）。
 *
 * <p>覆盖：同一父任务第二次编排时，上一批子任务 active run 以
 * {@code ended_reason='superseded'} 结束；旧子任务行保留且状态收敛 {@code cancelled}；
 * 只有新一批有 active run；父任务槽位不因收口子 run 被误释放或重复占用；
 * 父任务仍有 active run 时第二次编排先失败、不误伤正在执行的批次；
 * 已正常结束的旧子 run 不被改写原因。</p>
 */
class TaskSuperviseSupersedeTest {

    private static JdbcTemplate jdbc;
    private static TaskMapper taskMapper;
    private static TaskWriteTxService writeTx;
    private static TaskRunService runService;
    private static TaskDispatchLimiter limiter;
    private static volatile boolean dbAvailable;
    private static String dbUnavailableReason = "";

    /** 任务所属用户/Agent（复用 dev 库已有行满足外键）。 */
    private record Owner(long userId, long agentId) {
    }

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskRun.class);
        TableInfoHelper.initTableInfo(assistant, AgentSkill.class);
        TableInfoHelper.initTableInfo(assistant, Skill.class);

        String host = envOrDefault("MYSQL_HOST", "localhost");
        String port = envOrDefault("MYSQL_PORT", "3307");
        String user = envOrDefault("MYSQL_USERNAME", "root");
        String password = envOrDefault("MYSQL_PASSWORD", "verbot123");
        String url = "jdbc:mysql://" + host + ":" + port + "/verbot"
                + "?useUnicode=true&characterEncoding=UTF-8&useSSL=false"
                + "&allowPublicKeyRetrieval=true&serverTimezone=Asia/Shanghai";
        try {
            DriverManagerDataSource dataSource = new DriverManagerDataSource(url, user, password);
            dataSource.setDriverClassName("com.mysql.cj.jdbc.Driver");
            JdbcTemplate jdbcTemplate = new JdbcTemplate(dataSource);
            jdbcTemplate.queryForObject("SELECT 1", Integer.class);

            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(TaskMapper.class);
            configuration.addMapper(TaskRunMapper.class);
            configuration.addMapper(AgentSkillMapper.class);
            configuration.addMapper(SkillMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            SqlSessionTemplate template = new SqlSessionTemplate(factory);
            TaskMapper mapper = template.getMapper(TaskMapper.class);
            TaskRunMapper runMapper = template.getMapper(TaskRunMapper.class);
            TaskMandateService mandateService = new TaskMandateService(jdbcTemplate,
                    template.getMapper(AgentSkillMapper.class),
                    template.getMapper(SkillMapper.class),
                    new ObjectMapper(), new EventStore(jdbcTemplate));
            // 上限放大：本用例只断言「父任务恰好 1 行槽」，不依赖共享库的全局余量
            TaskDispatchLimiter dispatchLimiter = new TaskDispatchLimiter(jdbcTemplate, 100, 100);
            TaskRunService runServiceInstance =
                    new TaskRunService(runMapper, jdbcTemplate, dispatchLimiter, new EventStore(jdbcTemplate));

            jdbc = jdbcTemplate;
            taskMapper = mapper;
            runService = runServiceInstance;
            limiter = dispatchLimiter;
            writeTx = new TaskWriteTxService(mapper, runServiceInstance, mandateService,
                    dispatchLimiter, jdbcTemplate);
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @Test
    @DisplayName("真实 MySQL：第二次 supervise 收口旧批 run=superseded、旧子任务保留并收敛 cancelled")
    void realDb_repeatSupervise_supersedesOldBatch() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long parentId = uniqueTaskId();
        try {
            Owner owner = insertTask(parentId, "created");
            TaskWriteTxService.SupervisePreparation first = writeTx.prepareSupervise(
                    parentTask(parentId, owner), owner.userId(),
                    List.of(childTask(owner, parentId), childTask(owner, parentId)));

            assertEquals(2, activeChildRuns(parentId), "第一批应有 2 个 active 子 run");
            assertEquals(1, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", parentId));
            assertTrue(limiter.isHeld(parentId));

            // 模拟父 run 已由回调正常结束（旧子任务仍 pending），允许下一次编排
            runService.markEnded(first.parentRunId(), "completed", "done", null);
            assertFalse(limiter.isHeld(parentId), "父 run 结束应归还槽（B10）");

            TaskWriteTxService.SupervisePreparation second = writeTx.prepareSupervise(
                    parentTask(parentId, owner), owner.userId(),
                    List.of(childTask(owner, parentId)));

            // 旧 run 全部 superseded；新 run 仍 pending
            for (String oldRunId : first.childRunIds()) {
                Map<String, Object> run = jdbc.queryForMap(
                        "SELECT state, ended_reason FROM task_runs WHERE run_id = ?", oldRunId);
                assertEquals("ended", run.get("state"));
                assertEquals("superseded", run.get("ended_reason"));
            }
            assertEquals("pending", jdbc.queryForObject(
                    "SELECT state FROM task_runs WHERE run_id = ?", String.class,
                    second.childRunIds().get(0)));
            assertEquals(1, activeChildRuns(parentId), "收口后只应剩新一批的 1 个 active 子 run");

            // 旧子任务行保留且收敛终态；只有新一批是非终态
            assertEquals(3, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
            assertEquals(2, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?"
                    + " AND status = 'cancelled'", parentId));
            assertEquals(1, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?"
                    + " AND status NOT IN ('done','cancelled','error')", parentId));

            // 父任务槽：恰好 1 行，且子任务从未持槽
            assertEquals(1, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", parentId));
            assertTrue(limiter.isHeld(parentId), "收口子 run 不得误释放父任务槽");
            List<Long> childIds = new ArrayList<>(second.childTaskIds());
            childIds.addAll(first.childTaskIds());
            for (Long childId : childIds) {
                assertEquals(0, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", childId),
                        "子任务不占槽，收口时 release 应为 no-op");
            }
            assertEquals("executing", jdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, parentId));
        } finally {
            limiter.release(parentId);
            cleanupSupervise(parentId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：父 run 仍 active 时第二次 supervise 先失败，不误伤旧批次")
    void realDb_repeatSupervise_parentRunActive_keepsOldBatch() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long parentId = uniqueTaskId();
        try {
            Owner owner = insertTask(parentId, "created");
            TaskWriteTxService.SupervisePreparation first = writeTx.prepareSupervise(
                    parentTask(parentId, owner), owner.userId(),
                    List.of(childTask(owner, parentId), childTask(owner, parentId)));

            BusinessException ex = assertThrows(BusinessException.class,
                    () -> writeTx.prepareSupervise(parentTask(parentId, owner), owner.userId(),
                            List.of(childTask(owner, parentId))));
            assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());

            assertEquals(2, activeChildRuns(parentId), "被拒的第二次编排不得收口正在执行的旧批次");
            assertEquals(2, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
            assertEquals("pending", jdbc.queryForObject(
                    "SELECT state FROM task_runs WHERE run_id = ?", String.class, first.parentRunId()));
            assertEquals(1, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", parentId));
        } finally {
            endAllRuns(parentId);
            limiter.release(parentId);
            cleanupSupervise(parentId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：旧子 run 已正常结束则保留原因；其任务行仍收敛 cancelled")
    void realDb_repeatSupervise_endedChildRunReasonKept() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long parentId = uniqueTaskId();
        try {
            Owner owner = insertTask(parentId, "created");
            TaskWriteTxService.SupervisePreparation first = writeTx.prepareSupervise(
                    parentTask(parentId, owner), owner.userId(),
                    List.of(childTask(owner, parentId), childTask(owner, parentId)));

            String completedChildRun = first.childRunIds().get(0);
            runService.markEnded(completedChildRun, "completed", "done", null);
            runService.markEnded(first.parentRunId(), "completed", "done", null);

            writeTx.prepareSupervise(parentTask(parentId, owner), owner.userId(),
                    List.of(childTask(owner, parentId)));

            Map<String, Object> completed = jdbc.queryForMap(
                    "SELECT state, ended_reason FROM task_runs WHERE run_id = ?", completedChildRun);
            assertEquals("ended", completed.get("state"));
            assertEquals("completed", completed.get("ended_reason"),
                    "已正常结束的旧 run 不得被改写成 superseded");
            assertEquals("superseded", jdbc.queryForObject(
                    "SELECT ended_reason FROM task_runs WHERE run_id = ?", String.class,
                    first.childRunIds().get(1)));
            assertEquals(2, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?"
                    + " AND status = 'cancelled'", parentId),
                    "无 active run 但非终态的旧子任务同样要收敛");
            assertEquals(1, activeChildRuns(parentId));
        } finally {
            endAllRuns(parentId);
            limiter.release(parentId);
            cleanupSupervise(parentId);
        }
    }

    // ---------------------- 夹具 ----------------------

    private static int activeChildRuns(long parentId) {
        return count("SELECT COUNT(*) FROM task_runs r JOIN tasks c ON c.id = r.task_id"
                + " WHERE c.parent_task_id = ? AND r.state IN ('pending','running')", parentId);
    }

    private static void endAllRuns(long parentId) {
        List<String> runIds = jdbc.queryForList(
                "SELECT r.run_id FROM task_runs r JOIN tasks c ON c.id = r.task_id"
                        + " WHERE (c.id = ? OR c.parent_task_id = ?)"
                        + "   AND r.state IN ('pending','running')",
                String.class, parentId, parentId);
        for (String runId : runIds) {
            runService.markEnded(runId, "error", null, "b8 test cleanup");
        }
    }

    private static Owner insertTask(long taskId, String status) {
        List<Map<String, Object>> agents = jdbc.queryForList(
                "SELECT id, user_id FROM agent_configs ORDER BY id LIMIT 1");
        assumeTrue(!agents.isEmpty(), "dev 库无 agent_configs，跳过 B8 收口测");
        long agentId = ((Number) agents.get(0).get("id")).longValue();
        long userId = ((Number) agents.get(0).get("user_id")).longValue();
        jdbc.update(
                "INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status)"
                        + " VALUES (?, ?, ?, ?, 'b8-supersede-test', 'x', 'text', 'goal', '/tmp', ?)",
                taskId, "b8-" + taskId, userId, agentId, status);
        return new Owner(userId, agentId);
    }

    private static Task parentTask(long id, Owner owner) {
        Task task = baseTask(owner);
        task.setId(id);
        task.setTitle("b8-supersede-parent");
        return task;
    }

    private static Task childTask(Owner owner, long parentId) {
        Task task = baseTask(owner);
        task.setTitle("b8-supersede-child");
        task.setParentTaskId(parentId);
        return task;
    }

    private static Task baseTask(Owner owner) {
        Task task = new Task();
        task.setUserId(owner.userId());
        task.setAgentId(owner.agentId());
        task.setSessionId("b8-session");
        task.setInputText("拆分演示");
        task.setInputType("text");
        task.setCommandMode("goal");
        task.setWorkspacePath("/tmp");
        task.setStatus("created");
        task.setCreatedAt(LocalDateTime.now());
        return task;
    }

    private static int count(String sql, Object... args) {
        Integer value = jdbc.queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    private static void cleanupSupervise(long parentId) {
        List<Long> ids = new ArrayList<>(jdbc.queryForList(
                "SELECT id FROM tasks WHERE parent_task_id = ?", Long.class, parentId));
        ids.add(parentId);
        String in = String.join(",", ids.stream().map(String::valueOf).toList());
        jdbc.update("DELETE FROM task_events WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM task_slots WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM task_runs WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM task_mandates WHERE task_id IN (" + in + ")");
        jdbc.update("DELETE FROM tasks WHERE id IN (" + in + ")");
    }

    private static final java.util.concurrent.atomic.AtomicInteger TASK_ID_SEQ =
            new java.util.concurrent.atomic.AtomicInteger();

    private static long uniqueTaskId() {
        return 9_730_000_000L + Math.floorMod(
                System.nanoTime() + TASK_ID_SEQ.incrementAndGet() * 1_000_003L,
                1_000_000_000L);
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}