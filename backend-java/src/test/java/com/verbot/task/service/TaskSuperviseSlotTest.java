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
import com.verbot.testsupport.RealDbTestSupport;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.transaction.support.TransactionTemplate;

import tools.jackson.databind.ObjectMapper;

import javax.sql.DataSource;

import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

/**
 * P5/B1 supervise 并发槽测试（真实 MySQL dev 库 3307）。
 *
 * <p>覆盖任务卡验收：</p>
 * <ul>
 *   <li>父任务占 1 槽、子任务 run 不占槽；子 run 结束不释放父槽，父 run 结束才归还；</li>
 *   <li>槽满时 {@code prepareSupervise} 在写库前失败，tasks/task_runs/task_events 无残留，
 *       且不误释放其它 active run 的许可；</li>
 *   <li>事务内中途失败整体回滚（父 run、子任务行、事件均不残留），并归还本次新占的槽；</li>
 *   <li>重启重建只统计顶层任务的 active run（子 run 计入会凭空吃许可）。</li>
 * </ul>
 *
 * <p>连不上 MySQL 时以 JUnit Assumption 跳过，报告如实记「未实测」，不使用 H2 冒充。</p>
 */
class TaskSuperviseSlotTest {

    /** V2-A2：mandate 签发要求真实存在的绝对工作区。 */
    private static final String TEST_WORKSPACE = System.getProperty("java.io.tmpdir");

    private static JdbcTemplate jdbc;
    private static DataSource dataSource;
    private static TaskMapper taskMapper;
    private static TaskWriteTxService writeTx;
    private static TaskRunService runService;
    private static TaskMandateService mandates;
    private static TaskDispatchLimiter limiter;
    private static volatile boolean dbAvailable;
    private static String dbUnavailableReason = "";

    /** 任务所属用户/Agent（固定测试基线，满足外键；不属于本测试、不删除）。 */
    private record Owner(long userId, long agentId) {
    }

    /** 本类创建的所有 task_id（含子任务），@AfterEach 兜底清理并断言零残留。 */
    private static final List<Long> TRACKED_TASK_IDS = new ArrayList<>();

    @AfterEach
    void assertNoSlotOrRunResidue() {
        if (!dbAvailable) {
            return;
        }
        for (long taskId : TRACKED_TASK_IDS) {
            cleanupTask(taskId);
        }
        for (long taskId : TRACKED_TASK_IDS) {
            assertEquals(0, count("SELECT COUNT(*) FROM tasks WHERE id = ?", taskId),
                    "本测试 task 不得残留：" + taskId);
            assertEquals(0, count("SELECT COUNT(*) FROM task_runs WHERE task_id = ?", taskId),
                    "本测试 run 不得残留：" + taskId);
            assertEquals(0, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", taskId),
                    "本测试 slot 不得残留（含孤儿槽）：" + taskId);
            assertEquals(0, count("SELECT COUNT(*) FROM task_events WHERE task_id = ?", taskId),
                    "本测试事件不得残留：" + taskId);
            assertEquals(0, count("SELECT COUNT(*) FROM task_mandates WHERE task_id = ?", taskId),
                    "本测试 mandate 不得残留：" + taskId);
        }
        TRACKED_TASK_IDS.clear();
    }

    @BeforeAll
    static void initRealMysql() {
        // 纯手工装配无 Spring 容器，lambda 列名解析依赖 TableInfo
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, TaskRun.class);
        TableInfoHelper.initTableInfo(assistant, AgentSkill.class);
        TableInfoHelper.initTableInfo(assistant, Skill.class);

        if (!RealDbTestSupport.isAvailable()) {
            dbUnavailableReason = RealDbTestSupport.unavailableReason();
            dbAvailable = false;
            return;
        }
        try {
            DriverManagerDataSource driverManagerDataSource =
                    (DriverManagerDataSource) RealDbTestSupport.dataSource();
            JdbcTemplate jdbcTemplate = RealDbTestSupport.jdbcTemplate();

            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(TaskMapper.class);
            configuration.addMapper(TaskRunMapper.class);
            configuration.addMapper(AgentSkillMapper.class);
            configuration.addMapper(SkillMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(driverManagerDataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            SqlSessionTemplate template = new SqlSessionTemplate(factory);
            TaskMapper mapper = template.getMapper(TaskMapper.class);
            TaskRunMapper runMapper = template.getMapper(TaskRunMapper.class);
            TaskMandateService mandateService = new TaskMandateService(jdbcTemplate,
                    template.getMapper(AgentSkillMapper.class),
                    template.getMapper(SkillMapper.class),
                    new ObjectMapper(), new EventStore(jdbcTemplate));

            // 槽上限 1：supervise 若父子各占槽，第三个任务再也申请不到
            TaskDispatchLimiter dispatchLimiter = new TaskDispatchLimiter(jdbcTemplate, 1, 1);
            TaskRunService runServiceInstance =
                    new TaskRunService(runMapper, jdbcTemplate, dispatchLimiter, new EventStore(jdbcTemplate));

            jdbc = jdbcTemplate;
            dataSource = driverManagerDataSource;
            taskMapper = mapper;
            runService = runServiceInstance;
            mandates = mandateService;
            limiter = dispatchLimiter;
            writeTx = new TaskWriteTxService(mapper, runServiceInstance, mandates,
                    dispatchLimiter, jdbcTemplate);
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @Test
    @DisplayName("真实 MySQL：父任务占 1 槽、子任务不占槽；子 run 结束不释放，父 run 结束归还")
    void realDb_supervise_holdsOneSlotForParentOnly() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long parentId = uniqueTaskId();
        long otherId = parentId + 1;
        long other2Id = parentId + 2;
        try {
            Owner owner = insertTask(parentId, "created");
            assertFalse(limiter.isHeld(parentId), "supervise 之前父任务不应持槽");

            TaskWriteTxService.SupervisePreparation prep = writeTx.prepareSupervise(
                    parentTask(parentId, owner), owner.userId(),
                    List.of(childTask(owner, parentId), childTask(owner, parentId)));

            assertNotNull(prep.parentRunId());
            assertEquals(2, prep.childTaskIds().size());
            assertEquals(2, prep.childRunIds().size());
            assertEquals("executing", jdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, parentId));
            assertEquals("pending", jdbc.queryForObject(
                    "SELECT state FROM task_runs WHERE run_id = ?", String.class, prep.parentRunId()));
            assertEquals(2, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
            assertEquals(2, count("SELECT COUNT(*) FROM task_runs WHERE task_id IN (?, ?)",
                    prep.childTaskIds().get(0), prep.childTaskIds().get(1)));

            // 父占 1 槽：上限 1 时第三个任务申请不到
            assertTrue(limiter.isHeld(parentId), "supervise 后父任务应持槽");
            for (Long childId : prep.childTaskIds()) {
                assertFalse(limiter.isHeld(childId), "子任务不应单独占槽");
            }
            assertFalse(limiter.tryAcquire(otherId, owner.userId()),
                    "父子共 3 个 run 只应占 1 槽，其它任务应申请不到");

            // 子 run 结束：release(子 taskId) 是 no-op，父槽仍在
            runService.markEnded(prep.childRunIds().get(0), "completed", "done", null);
            runService.markEnded(prep.childRunIds().get(1), "completed", "done", null);
            assertTrue(limiter.isHeld(parentId), "子 run 结束不得释放父任务槽");
            assertFalse(limiter.tryAcquire(otherId, owner.userId()), "槽位仍应被父任务占着");

            // 父 run 结束：归还 1 槽，且不产生额外许可
            runService.markEnded(prep.parentRunId(), "completed", "done", null);
            assertFalse(limiter.isHeld(parentId), "父 run 结束后应归还槽");
            assertTrue(limiter.tryAcquire(otherId, owner.userId()), "槽位应已归还");
            assertFalse(limiter.tryAcquire(other2Id, owner.userId()),
                    "只归还 1 个槽，不能因父子 run 重复归还而放大许可");

            // 重复 release 不得放大许可
            limiter.release(otherId);
            limiter.release(otherId);
            assertTrue(limiter.tryAcquire(otherId, owner.userId()));
            assertFalse(limiter.tryAcquire(other2Id, owner.userId()),
                    "重复 release 不得增加许可");
        } finally {
            limiter.release(parentId);
            limiter.release(otherId);
            limiter.release(other2Id);
            cleanupSupervise(parentId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：槽已满 → prepareSupervise 写库前拒绝，无残留且不误释放他人槽")
    void realDb_supervise_noSlot_writesNothing() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long parentId = uniqueTaskId();
        long blockerId = parentId + 1;
        try {
            Owner owner = insertTask(parentId, "created");
            assertTrue(limiter.tryAcquire(blockerId, owner.userId()), "先占满唯一槽");

            BusinessException ex = assertThrows(BusinessException.class,
                    () -> writeTx.prepareSupervise(parentTask(parentId, owner), owner.userId(),
                            List.of(childTask(owner, parentId))));

            assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
            assertEquals("created", jdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, parentId));
            assertEquals(0, count("SELECT COUNT(*) FROM task_runs WHERE task_id = ?", parentId));
            assertEquals(0, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
            assertEquals(0, count("SELECT COUNT(*) FROM task_events WHERE task_id = ?", parentId));
            assertFalse(limiter.isHeld(parentId), "申请失败不应记录为持槽");
            assertTrue(limiter.isHeld(blockerId), "失败路径不得释放别的 active run 的槽");
        } finally {
            limiter.release(blockerId);
            cleanupSupervise(parentId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：事务内中途失败 → 父 run/子任务/事件整体回滚，新占槽归还")
    void realDb_supervise_midFailure_rollsBackAndReleasesSlot() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long parentId = uniqueTaskId();
        long probeId = parentId + 1;
        try {
            Owner owner = insertTask(parentId, "created");
            // 子任务 id 与父任务相同 → 插入主键冲突，制造「父 run 已建、子任务写失败」的中途失败
            Task badChild = childTask(owner, parentId);
            badChild.setId(parentId);
            TransactionTemplate tx = new TransactionTemplate(
                    new DataSourceTransactionManager(dataSource));

            assertThrows(RuntimeException.class, () -> tx.execute(status -> {
                writeTx.prepareSupervise(parentTask(parentId, owner), owner.userId(),
                        List.of(badChild));
                return null;
            }));

            assertEquals("created", jdbc.queryForObject(
                    "SELECT status FROM tasks WHERE id = ?", String.class, parentId));
            assertEquals(0, count("SELECT COUNT(*) FROM task_runs WHERE task_id = ?", parentId),
                    "回滚后不应残留父 run");
            assertEquals(0, count("SELECT COUNT(*) FROM task_events WHERE task_id = ?", parentId),
                    "回滚后不应残留 dispatched 事件");
            assertEquals(0, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
            assertEquals(0, count("SELECT COUNT(*) FROM task_mandates WHERE task_id = ?", parentId));

            // 事务回滚不会撤销内存许可：本次新占的槽必须显式归还
            assertFalse(limiter.isHeld(parentId), "失败后应归还本次新占的槽");
            assertTrue(limiter.tryAcquire(probeId, owner.userId()), "槽位应已可再次申请");
        } finally {
            limiter.release(parentId);
            limiter.release(probeId);
            cleanupSupervise(parentId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：重建只统计顶层 active run，子 run 不计入许可")
    void realDb_rebuild_ignoresChildRuns() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long parentId = uniqueTaskId();
        int maxConcurrent = 8;
        TaskDispatchLimiter rebuilt = new TaskDispatchLimiter(jdbc, maxConcurrent, maxConcurrent);
        TaskWriteTxService writeTxWith = new TaskWriteTxService(
                taskMapper, runService, mandates, rebuilt, jdbc);
        List<Long> probeIds = new ArrayList<>();
        try {
            Owner owner = insertTask(parentId, "created");
            TaskWriteTxService.SupervisePreparation prep = writeTxWith.prepareSupervise(
                    parentTask(parentId, owner), owner.userId(),
                    List.of(childTask(owner, parentId), childTask(owner, parentId)));
            assertTrue(rebuilt.isHeld(parentId));

            rebuilt.rebuildFromActiveRuns();

            assertTrue(rebuilt.isHeld(parentId), "重建后父任务仍应记为持槽");
            for (Long childId : prep.childTaskIds()) {
                assertFalse(rebuilt.isHeld(childId), "重建不得把子 run 计入持槽");
            }
            int globalFree = Math.max(0, maxConcurrent
                    - count("SELECT COUNT(*) FROM task_slots"));
            int userFree = Math.max(0, maxConcurrent
                    - count("SELECT COUNT(*) FROM task_slots WHERE user_id = ?", owner.userId()));
            int expectedFree = Math.min(globalFree, userFree);
            for (int i = 0; i < expectedFree; i++) {
                long probeId = parentId + 1000 + i;
                probeIds.add(probeId);
                assertTrue(rebuilt.tryAcquire(probeId, owner.userId()),
                        "重建后应有 " + expectedFree + " 个可用许可（子 run 不应被计入）");
            }
            assertFalse(rebuilt.tryAcquire(parentId + 9000, owner.userId()),
                    "许可用尽后不应还能申请");
        } finally {
            for (Long probeId : probeIds) {
                rebuilt.release(probeId);
            }
            for (String childRunId : endSuperviseRuns(parentId)) {
                runService.markEnded(childRunId, "error", null, "test cleanup");
            }
            cleanupSupervise(parentId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：父任务已持槽（单 Agent 派发中）时转编排失败，保留原槽不误释放")
    void realDb_supervise_parentAlreadyHeld_failureKeepsOriginalSlot() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        long parentId = uniqueTaskId();
        long probeId = parentId + 1;
        int activeBefore = activeTopLevelRuns();
        // 库中若已有其它 active 顶层 run，用更大的上限保证本用例的父任务能持槽；
        // 仅当库中只有本用例这一条时，才用 1 构造「另一任务申请不到」的强断言。
        int limit = activeBefore == 0 ? 1 : activeBefore + 4;
        TaskDispatchLimiter dedicated = new TaskDispatchLimiter(jdbc, limit, limit);
        TaskWriteTxService writeTxWith = new TaskWriteTxService(
                taskMapper, runService, mandates, dedicated, jdbc);
        try {
            Owner owner = insertTask(parentId, "created");
            // 模拟「单 Agent 已派发」：父任务已有 pending run，重建后该任务持槽
            TaskRun pending = runService.startRun(parentTask(parentId, owner));
            dedicated.rebuildFromActiveRuns();
            assertTrue(dedicated.isHeld(parentId), "重建后父任务应记为持槽");

            BusinessException ex = assertThrows(BusinessException.class,
                    () -> writeTxWith.prepareSupervise(parentTask(parentId, owner), owner.userId(),
                            List.of(childTask(owner, parentId))));

            assertEquals(ResultCode.PARAM_INVALID.getCode(), ex.getCode());
            assertTrue(dedicated.isHeld(parentId),
                    "失败路径不得释放父任务原有槽（acquiredHere=false）");
            assertEquals("pending", jdbc.queryForObject(
                    "SELECT state FROM task_runs WHERE run_id = ?", String.class, pending.getRunId()),
                    "原有 active run 不应被本次失败收口");
            assertEquals(0, count("SELECT COUNT(*) FROM tasks WHERE parent_task_id = ?", parentId));
            if (limit == 1) {
                assertFalse(dedicated.tryAcquire(probeId, owner.userId()),
                        "原槽仍被父任务占着，其它任务不应申请到");
            }

            // 原 run 正常结束后槽才归还，后续任务可申请
            runService.markEnded(pending.getRunId(), "error", null, "b1 v3 cleanup");
            dedicated.release(parentId);
            assertFalse(dedicated.isHeld(parentId), "原 run 结束后应释放父槽");
            assertTrue(dedicated.tryAcquire(probeId, owner.userId()), "槽位应可被其它任务申请");
        } finally {
            dedicated.release(parentId);
            dedicated.release(probeId);
            for (String runId : endSuperviseRuns(parentId)) {
                runService.markEnded(runId, "error", null, "b1 v3 cleanup");
            }
            cleanupSupervise(parentId);
        }
    }

    // ---------------------- 夹具 ----------------------

    /** 结束该父任务下的所有 active run（清理内存槽用），返回 run_id 列表。 */
    private static List<String> endSuperviseRuns(long parentId) {
        return jdbc.queryForList(
                "SELECT run_id FROM task_runs WHERE state IN ('pending','running')"
                        + " AND task_id IN (SELECT id FROM tasks WHERE id = ? OR parent_task_id = ?)",
                String.class, parentId, parentId);
    }

    private static Owner insertTask(long taskId, String status) {
        Owner owner = new Owner(RealDbTestSupport.BASELINE_USER_ID,
                RealDbTestSupport.BASELINE_AGENT_ID);
        TRACKED_TASK_IDS.add(taskId);
        assertEquals(0, count("SELECT COUNT(*) FROM task_runs WHERE task_id = ?", taskId),
                "每例开始前本测试 task 不得有残留 run");
        assertEquals(0, count("SELECT COUNT(*) FROM task_slots WHERE task_id = ?", taskId),
                "每例开始前本测试 task 不得有残留 slot");
        jdbc.update(
                "INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status)"
                        + " VALUES (?, ?, ?, ?, 'b1-supervise-test', 'x', 'text', 'goal', '/tmp', ?)",
                taskId, "b1-" + taskId, owner.userId(), owner.agentId(), status);
        return owner;
    }

    private static Task parentTask(long id, Owner owner) {
        Task task = baseTask(owner);
        task.setId(id);
        task.setTitle("b1-supervise-parent");
        return task;
    }

    private static Task childTask(Owner owner, long parentId) {
        Task task = baseTask(owner);
        task.setTitle("b1-supervise-child");
        task.setParentTaskId(parentId);
        return task;
    }

    private static Task baseTask(Owner owner) {
        Task task = new Task();
        task.setUserId(owner.userId());
        task.setAgentId(owner.agentId());
        task.setSessionId("b1-session");
        task.setInputText("帮我做一个演示");
        task.setInputType("text");
        task.setCommandMode("goal");
        task.setWorkspacePath(TEST_WORKSPACE);
        task.setStatus("created");
        task.setCreatedAt(LocalDateTime.now());
        return task;
    }

    private static int activeTopLevelRuns() {
        return count("SELECT COUNT(*) FROM task_runs r JOIN tasks t ON t.id = r.task_id"
                + " WHERE r.state IN ('pending','running') AND t.parent_task_id IS NULL");
    }

    private static int count(String sql, Object... args) {
        Integer value = jdbc.queryForObject(sql, Integer.class, args);
        return value == null ? 0 : value;
    }

    private static void cleanupSupervise(long parentId) {
        List<Long> childIds = jdbc.queryForList(
                "SELECT id FROM tasks WHERE parent_task_id = ?", Long.class, parentId);
        TRACKED_TASK_IDS.add(parentId);
        TRACKED_TASK_IDS.addAll(childIds);
        for (Long childId : childIds) {
            cleanupTask(childId);
        }
        cleanupTask(parentId);
    }

    private static void cleanupTask(long taskId) {
        jdbc.update("DELETE FROM task_events WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_slots WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_runs WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_mandates WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
    }

    private static final java.util.concurrent.atomic.AtomicInteger TASK_ID_SEQ =
            new java.util.concurrent.atomic.AtomicInteger();

    private static long uniqueTaskId() {
        // 与其它 realDb 测试错开号段；nanoTime 粒度不足时叠加序号避免同毫秒撞 id
        return 9_700_000_000L + Math.floorMod(
                System.nanoTime() + TASK_ID_SEQ.incrementAndGet() * 1_000_003L,
                1_000_000_000L);
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}