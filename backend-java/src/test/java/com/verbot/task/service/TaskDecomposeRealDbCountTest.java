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
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.entity.Task;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;

import tools.jackson.databind.ObjectMapper;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assumptions.assumeTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyLong;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

/**
 * WB-7A 验收 V-3：decompose 前后 tasks / task_runs / task_mandates / conversation_logs 行数不变。
 *
 * <p>真实 MySQL（dev 库 3307）只读计数：取一条既有顶层任务，用 mock Python 返回合法方案，
 * 调用 {@link TaskServiceImpl#decompose(long, long, TaskDecomposeRequest)} 后比对四张表计数。
 * 本测试<b>不插入/更新任何行</b>（没有 fixture 写入），只做 SELECT COUNT。</p>
 *
 * <p>连不上 MySQL 时以 JUnit Assumption 跳过，报告如实记「未实测」，不用 H2 冒充。</p>
 */
class TaskDecomposeRealDbCountTest {

    private static JdbcTemplate jdbc;
    private static TaskMapper taskMapper;
    private static AgentMapper agentMapper;
    private static PythonInternalClient pythonClient;
    private static volatile boolean dbAvailable;
    private static String dbUnavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, Agent.class);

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
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            SqlSessionTemplate template = new SqlSessionTemplate(factory);

            jdbc = jdbcTemplate;
            taskMapper = template.getMapper(TaskMapper.class);
            agentMapper = mock(AgentMapper.class);
            pythonClient = mock(PythonInternalClient.class);
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    private static String envOrDefault(String name, String fallback) {
        String value = System.getenv(name);
        return value == null || value.isBlank() ? fallback : value;
    }

    @Test
    @DisplayName("真实 MySQL：decompose 前后 tasks/task_runs/task_mandates/conversation_logs 行数不变")
    void realDb_decompose_keepsBusinessTableCounts() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);

        Long taskId = jdbc.queryForList(
                "SELECT id FROM tasks WHERE parent_task_id IS NULL AND is_deleted = 0 "
                        + "ORDER BY id DESC LIMIT 1",
                Long.class).stream().findFirst().orElse(null);
        assumeTrue(taskId != null, "dev 库没有顶层任务，未实测");

        Long userId = jdbc.queryForObject(
                "SELECT user_id FROM tasks WHERE id = ?", Long.class, taskId);

        Agent reviewer = new Agent();
        reviewer.setId(1L);
        reviewer.setUserId(userId);
        reviewer.setName("reviewer");
        reviewer.setRoleDescription("只读审查");
        reviewer.setIsDeleted(false);
        when(agentMapper.selectList(any())).thenReturn(List.of(reviewer));
        AgentConfigAssembler assembler = mock(AgentConfigAssembler.class);
        when(assembler.loadSkillRefs(anyLong())).thenReturn(List.of());
        when(pythonClient.decomposeTask(any())).thenReturn(new DecomposeTaskResult(List.of(
                new DecomposeSubtaskPayload(1L, "审查接口命名", List.of(), "只读"),
                new DecomposeSubtaskPayload(1L, "补文档", List.of(0), "写作"))));

        TaskServiceImpl service = new TaskServiceImpl(taskMapper,
                mock(com.verbot.task.mapper.TaskStepMapper.class), agentMapper,
                mock(com.verbot.agent.mapper.ApiKeyMapper.class), pythonClient,
                mock(com.verbot.common.util.AesUtils.class), assembler,
                new ObjectMapper(), mock(com.verbot.user.mapper.UserSettingMapper.class),
                jdbc, mock(TaskRunService.class), mock(TaskMandateService.class),
                mock(TaskDispatchLimiter.class), mock(TaskStageService.class),
                mock(TaskWriteTxService.class));

        long tasksBefore = count("tasks");
        long runsBefore = count("task_runs");
        long mandatesBefore = count("task_mandates");
        long conversationsBefore = count("conversation_logs");

        assertEquals(2, service.decompose(userId, taskId, new TaskDecomposeRequest())
                .getSubtasks().size());

        assertEquals(tasksBefore, count("tasks"), "decompose 不应新增 tasks 行");
        assertEquals(runsBefore, count("task_runs"), "decompose 不应新增 task_runs 行");
        assertEquals(mandatesBefore, count("task_mandates"), "decompose 不应新增 task_mandates 行");
        assertEquals(conversationsBefore, count("conversation_logs"),
                "decompose 不应新增 conversation_logs 行");

        System.out.printf("WB-7A DB counts before=%d/%d/%d/%d after=%d/%d/%d/%d%n",
                tasksBefore, runsBefore, mandatesBefore, conversationsBefore,
                count("tasks"), count("task_runs"), count("task_mandates"),
                count("conversation_logs"));
    }

    private static long count(String table) {
        Long value = jdbc.queryForObject("SELECT COUNT(*) FROM " + table, Long.class);
        return value == null ? 0L : value;
    }
}