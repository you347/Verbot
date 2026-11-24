package com.verbot.task.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.DecomposeSubtaskPayload;
import com.verbot.agent.client.dto.DecomposeTaskResult;
import com.verbot.agent.entity.Agent;
import com.verbot.agent.mapper.AgentMapper;
import com.verbot.agent.support.AgentConfigAssembler;
import com.verbot.task.dto.request.TaskDecomposeRequest;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.testsupport.RealDbTestSupport;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.jdbc.core.JdbcTemplate;

import tools.jackson.databind.ObjectMapper;

import java.nio.file.Path;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/**
 * WB-7A V-3 / V2-A5：decompose 前后本测试任务的任务/运行/授权/对话行数不变。
 *
 * <p><b>隔离</b>：只连 {@code verbot_test}；每例自建唯一 task_id 的顶层任务
 * （session_id 唯一），计数全部按本测试 session/task_id 口径，不再依赖全库数据。
 * Python 与 Agent 目录用 mock，真实落库路径只有 MyBatis 的 TaskMapper 读。</p>
 */
class TaskDecomposeRealDbCountTest {

    private static final AtomicInteger ID_SEQ = new AtomicInteger();

    private static JdbcTemplate jdbc;

    private static TaskMapper taskMapper;

    private static AgentMapper agentMapper;

    private static PythonInternalClient pythonClient;

    private static TaskServiceImpl service;

    /** V2-A2：任务工作区必须是真实绝对目录；JUnit 负责清理。 */
    @TempDir
    static Path workspace;

    private long taskId;

    private String sessionId;

    private static final String TITLE_PREFIX = "v2a5-decompose";

    @BeforeAll
    static void initRealMysql() {
        RealDbTestSupport.assumeAvailable();
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, Agent.class);

        jdbc = RealDbTestSupport.jdbcTemplate();
        MybatisConfiguration configuration = new MybatisConfiguration();
        configuration.setMapUnderscoreToCamelCase(true);
        configuration.addMapper(TaskMapper.class);
        MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
        factoryBean.setDataSource(RealDbTestSupport.dataSource());
        factoryBean.setConfiguration(configuration);
        SqlSessionFactory factory;
        try {
            factory = factoryBean.getObject();
        } catch (Exception e) {
            throw new IllegalStateException(e);
        }
        taskMapper = new SqlSessionTemplate(factory).getMapper(TaskMapper.class);
        agentMapper = mock(AgentMapper.class);
        pythonClient = mock(PythonInternalClient.class);

        Agent reviewer = new Agent();
        reviewer.setId(RealDbTestSupport.BASELINE_AGENT_ID);
        reviewer.setUserId(RealDbTestSupport.BASELINE_USER_ID);
        reviewer.setName("reviewer");
        reviewer.setRoleDescription("只读审查");
        reviewer.setIsDeleted(false);
        when(agentMapper.selectList(any())).thenReturn(List.of(reviewer));
        AgentConfigAssembler assembler = mock(AgentConfigAssembler.class);
        when(assembler.loadSkillRefs(anyLong())).thenReturn(List.of());
        when(pythonClient.decomposeTask(any())).thenReturn(new DecomposeTaskResult(List.of(
                new DecomposeSubtaskPayload(1L, "审查接口命名", List.of(), "只读"),
                new DecomposeSubtaskPayload(1L, "补文档", List.of(0), "写作"))));

        service = new TaskServiceImpl(taskMapper,
                mock(com.verbot.task.mapper.TaskStepMapper.class), agentMapper,
                mock(com.verbot.agent.mapper.ApiKeyMapper.class), pythonClient,
                mock(com.verbot.common.util.AesUtils.class), assembler,
                new ObjectMapper(), mock(com.verbot.user.mapper.UserSettingMapper.class),
                jdbc, mock(TaskRunService.class), mock(TaskMandateService.class),
                mock(TaskDispatchLimiter.class), mock(TaskStageService.class),
                mock(TaskWriteTxService.class), WorkspacePathGuard.defaults());
    }

    @BeforeEach
    void fixture() {
        taskId = uniqueTaskId();
        sessionId = "v2a5-decompose-" + taskId;
        jdbc.update("INSERT INTO tasks (id, session_id, user_id, agent_id, title, input_text,"
                        + " input_type, command_mode, workspace_path, status)"
                        + " VALUES (?, ?, ?, ?, ?, '帮我做一个演示', 'text', 'goal', ?, 'created')",
                taskId, sessionId, RealDbTestSupport.BASELINE_USER_ID,
                RealDbTestSupport.BASELINE_AGENT_ID, TITLE_PREFIX + "-" + taskId,
                workspace.toString());
    }

    @AfterEach
    void cleanup() {
        jdbc.update("DELETE FROM conversation_logs WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_events WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_steps WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_slots WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_runs WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM task_mandates WHERE task_id = ?", taskId);
        jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
        assertEquals(0, scoped("tasks"), "清理后本测试任务不得残留");
    }

    @Test
    @DisplayName("真实 MySQL：decompose 前后本测试 tasks/task_runs/task_mandates/conversation_logs 行数不变")
    void realDb_decompose_keepsBusinessTableCounts() {
        long userId = RealDbTestSupport.BASELINE_USER_ID;

        long tasksBefore = scoped("tasks");
        long runsBefore = scoped("task_runs");
        long mandatesBefore = scoped("task_mandates");
        long conversationsBefore = scoped("conversation_logs");
        assertEquals(1, tasksBefore, "fixture 应恰好 1 条本测试任务");

        assertEquals(2, service.decompose(userId, taskId, new TaskDecomposeRequest())
                .getSubtasks().size());

        assertEquals(tasksBefore, scoped("tasks"), "decompose 不应新增 tasks 行");
        assertEquals(runsBefore, scoped("task_runs"), "decompose 不应新增 task_runs 行");
        assertEquals(mandatesBefore, scoped("task_mandates"), "decompose 不应新增 task_mandates 行");
        assertEquals(conversationsBefore, scoped("conversation_logs"),
                "decompose 不应新增 conversation_logs 行");

        System.out.printf("V2-A5 decompose task=%d before=%d/%d/%d/%d after=%d/%d/%d/%d%n",
                taskId, tasksBefore, runsBefore, mandatesBefore, conversationsBefore,
                scoped("tasks"), scoped("task_runs"), scoped("task_mandates"),
                scoped("conversation_logs"));
    }

    /** 只统计本测试 session（唯一）下的行，避免全库共享计数。 */
    private long scoped(String table) {
        String sql = switch (table) {
            case "tasks" -> "SELECT COUNT(*) FROM tasks WHERE session_id = ?";
            case "task_runs" -> "SELECT COUNT(*) FROM task_runs r JOIN tasks t ON t.id = r.task_id"
                    + " WHERE t.session_id = ?";
            case "task_mandates" -> "SELECT COUNT(*) FROM task_mandates m"
                    + " JOIN tasks t ON t.id = m.task_id WHERE t.session_id = ?";
            case "conversation_logs" -> "SELECT COUNT(*) FROM conversation_logs c"
                    + " JOIN tasks t ON t.id = c.task_id WHERE t.session_id = ?";
            default -> throw new IllegalArgumentException(table);
        };
        Long value = jdbc.queryForObject(sql, Long.class, sessionId);
        return value == null ? 0L : value;
    }

    private static long uniqueTaskId() {
        return 9_840_000_000L + Math.floorMod(
                System.nanoTime() + ID_SEQ.incrementAndGet() * 1_000_033L, 1_000_000_000L);
    }
}