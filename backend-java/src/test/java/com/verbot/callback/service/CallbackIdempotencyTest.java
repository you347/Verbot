package com.verbot.callback.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.callback.dedup.CallbackDedupStore;
import com.verbot.callback.dto.CallbackMemoryRequest;
import com.verbot.callback.dto.CallbackNotificationRequest;
import com.verbot.callback.entity.CallbackDedup;
import com.verbot.callback.entity.GlobalMemory;
import com.verbot.callback.entity.Notification;
import com.verbot.callback.entity.Output;
import com.verbot.callback.mapper.CallbackDedupMapper;
import com.verbot.callback.mapper.GlobalMemoryMapper;
import com.verbot.callback.mapper.NotificationMapper;
import com.verbot.session.mapper.SessionMapper;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.ArgumentCaptor;
import org.mockito.InjectMocks;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.transaction.support.TransactionTemplate;

import tools.jackson.databind.ObjectMapper;

import javax.sql.DataSource;
import java.util.ArrayList;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.junit.jupiter.api.Assertions.fail;
import static org.junit.jupiter.api.Assumptions.assumeTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.lenient;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

/**
 * P5/V1 回调幂等原子化测试（{@code callback_dedup} claim）。
 *
 * <p>覆盖两层：</p>
 * <ul>
 *   <li>Mockito 单测：claim=true 走业务、claim=false 不写业务、DuplicateKeyException→false、
 *       request_id 为空保持旧行为、callbackMemory 幂等命中返回已有 id；</li>
 *   <li>真实 MySQL（dev 库 3307）集成测：同一 (op, request_id) 并发 20 次只落 1 行；
 *       业务异常回滚后同键可重试成功。使用唯一 request_id，测试后删除自己插入的行。</li>
 * </ul>
 *
 * <p>集成测连不上 MySQL 时以 JUnit Assumption 跳过（报告需如实写「未实测」），
 * 不使用 H2/SQLite 冒充。</p>
 */
@ExtendWith(MockitoExtension.class)
class CallbackIdempotencyTest {

    // ---------------------- Mockito 单测依赖 ----------------------

    @Mock
    private TaskMapper taskMapper;
    /** Agent 归属真源（P5/R8，Backlog B7）。 */
    @Mock
    private com.verbot.agent.mapper.AgentMapper agentMapper;
    @Mock
    private TaskStepMapper taskStepMapper;
    @Mock
    private com.verbot.callback.mapper.ConversationLogMapper conversationLogMapper;
    @Mock
    private com.verbot.callback.mapper.OutputMapper outputMapper;
    @Mock
    private NotificationMapper notificationMapper;
    @Mock
    private GlobalMemoryMapper globalMemoryMapper;
    @Mock
    private com.verbot.callback.mapper.AgentMessageMapper agentMessageMapper;
    @Mock
    private com.verbot.callback.mapper.WorkReportMapper workReportMapper;
    @Mock
    private com.verbot.callback.mapper.LlmUsageMapper llmUsageMapper;
    @Mock
    private SessionMapper sessionMapper;
    @Mock
    private ObjectMapper objectMapper;
    @Mock
    private JdbcTemplate jdbcTemplate;
    @Mock
    private com.verbot.output.service.OutputSnapshotStore outputSnapshotStore;

    /** 被服务调用的 claim 组件（单测中 mock）。 */
    @Mock
    private CallbackDedupStore dedupStore;

    /** 运行态真源（P5/V2）：本测试不覆盖 run 逻辑，仅满足构造器注入。 */
    @Mock
    private com.verbot.task.service.TaskRunService taskRunService;

    /** 供 Store 单测使用：真实 mapper 的 mock。 */
    @Mock
    private CallbackDedupMapper callbackDedupMapper;

    @InjectMocks
    private CallbackServiceImpl service;

    @BeforeAll
    static void initTableInfo() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, Notification.class);
        TableInfoHelper.initTableInfo(assistant, GlobalMemory.class);
        TableInfoHelper.initTableInfo(assistant, Output.class);
        TableInfoHelper.initTableInfo(assistant, Task.class);
        TableInfoHelper.initTableInfo(assistant, CallbackDedup.class);
    }

    /** 默认 Agent 归属：agent 5 -> user 1（P5/R8 身份核验真源）。 */
    @BeforeEach
    void stubAgentOwner() {
        lenient().when(agentMapper.selectById(any())).thenAnswer(invocation -> {
            com.verbot.agent.entity.Agent agent = new com.verbot.agent.entity.Agent();
            agent.setId(invocation.getArgument(0));
            agent.setUserId(1L);
            return agent;
        });
    }

    // ---------------------- Store 单测 ----------------------

    @Test
    @DisplayName("Store：唯一键冲突（DuplicateKeyException）→ 返回 false")
    void claim_duplicateKey_returnsFalse() {
        when(callbackDedupMapper.insert(any(CallbackDedup.class)))
                .thenThrow(new DuplicateKeyException("Duplicate entry for PRIMARY"));

        CallbackDedupStore store = new CallbackDedupStore(callbackDedupMapper);

        assertFalse(store.claim("task_status", uuidRequestId(), 1L));
    }

    @Test
    @DisplayName("Store：正常插入 → 返回 true，并按 op/request_id/task_id 落库")
    void claim_firstTime_returnsTrue() {
        CallbackDedupStore store = new CallbackDedupStore(callbackDedupMapper);
        String requestId = uuidRequestId();

        assertTrue(store.claim("task_status", requestId, 42L));

        ArgumentCaptor<CallbackDedup> captor = ArgumentCaptor.forClass(CallbackDedup.class);
        verify(callbackDedupMapper).insert(captor.capture());
        assertEquals("task_status", captor.getValue().getOp());
        assertEquals(requestId, captor.getValue().getRequestId());
        assertEquals(42L, captor.getValue().getTaskId());
    }

    @Test
    @DisplayName("Store：request_id 为空/空白 → 不 claim、返回 true（保持旧行为）")
    void claim_blankRequestId_keepsLegacyBehavior() {
        CallbackDedupStore store = new CallbackDedupStore(callbackDedupMapper);

        assertTrue(store.claim("task_status", null, 1L));
        assertTrue(store.claim("task_status", "   ", 1L));

        verify(callbackDedupMapper, never()).insert(any(CallbackDedup.class));
    }

    // ---------------------- Service 单测 ----------------------

    @Test
    @DisplayName("Service：claim=true → 正常写业务")
    void service_claimTrue_writesBusiness() {
        when(dedupStore.claim(eq("notifications"), eq("rid-ok-1"), any())).thenReturn(true);

        CallbackNotificationRequest request = new CallbackNotificationRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setType("task_done");
        request.setTitle("完成");
        request.setContent("ok");
        request.setRequestId("rid-ok-1");

        service.callbackNotification(request);

        verify(notificationMapper).insert(any(Notification.class));
        verify(jdbcTemplate, never()).update(anyString(), any(), any(), any());
    }

    @Test
    @DisplayName("Service：claim=false → 不写业务，仅写 WARN 审计")
    void service_claimFalse_skipsBusiness() {
        when(dedupStore.claim(eq("notifications"), eq("rid-dup-1"), any())).thenReturn(false);

        CallbackNotificationRequest request = new CallbackNotificationRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setType("task_done");
        request.setTitle("完成");
        request.setContent("ok");
        request.setRequestId("rid-dup-1");

        service.callbackNotification(request);

        verify(notificationMapper, never()).insert(any(Notification.class));
        ArgumentCaptor<String> level = ArgumentCaptor.forClass(String.class);
        ArgumentCaptor<String> message = ArgumentCaptor.forClass(String.class);
        verify(jdbcTemplate).update(anyString(), level.capture(), anyString(), message.capture());
        assertEquals("WARN", level.getValue());
        assertTrue(message.getValue().contains("rid-dup-1"));
    }

    @Test
    @DisplayName("Service：callbackMemory 幂等命中 → 回查并返回已有 global_memories.id")
    void service_memoryDuplicate_returnsExistingId() {
        when(dedupStore.claim(eq("memories"), eq("rid-mem-1"), any())).thenReturn(false);
        GlobalMemory existing = new GlobalMemory();
        existing.setId(77L);
        when(globalMemoryMapper.selectOne(any())).thenReturn(existing);

        CallbackMemoryRequest request = new CallbackMemoryRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setCategory("preference");
        request.setContent("喜欢深色主题");
        request.setRequestId("rid-mem-1");

        Long memoryId = service.callbackMemory(request);

        assertEquals(77L, memoryId);
        verify(globalMemoryMapper, never()).insert(any(GlobalMemory.class));
    }

    @Test
    @DisplayName("Service：callbackMemory 幂等命中但回查不到 → 返回 null")
    void service_memoryDuplicate_missingRow_returnsNull() {
        when(dedupStore.claim(eq("memories"), eq("rid-mem-2"), any())).thenReturn(false);
        when(globalMemoryMapper.selectOne(any())).thenReturn(null);

        CallbackMemoryRequest request = new CallbackMemoryRequest();
        request.setUserId(1L);
        request.setAgentId(5L);
        request.setCategory("preference");
        request.setContent("x");
        request.setRequestId("rid-mem-2");

        assertEquals(null, service.callbackMemory(request));
        verify(globalMemoryMapper, never()).insert(any(GlobalMemory.class));
    }

    // ---------------------- 真实 MySQL 集成测 ----------------------

    /** 真实 MySQL 连接信息（dev 库，端口 3307，与 application-dev.yml 默认值一致）。 */
    private static DataSource realDataSource;
    private static JdbcTemplate realJdbc;
    private static CallbackDedupStore realStore;
    private static volatile boolean dbAvailable;
    private static String dbUnavailableReason = "";

    @BeforeAll
    static void initRealMysql() {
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
            JdbcTemplate jdbc = new JdbcTemplate(dataSource);
            jdbc.queryForObject("SELECT 1", Integer.class);

            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(CallbackDedupMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();

            realDataSource = dataSource;
            realJdbc = jdbc;
            realStore = new CallbackDedupStore(new SqlSessionTemplate(factory)
                    .getMapper(CallbackDedupMapper.class));
            dbAvailable = true;
        } catch (Exception e) {
            dbUnavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @Test
    @DisplayName("真实 MySQL：同一 (op, request_id) 并发 20 次只落 1 行")
    void concurrentTwentyClaims_onlyOneRow() throws Exception {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        String requestId = uuidRequestId();
        String op = "task_status";
        int concurrency = 20;
        ExecutorService pool = Executors.newFixedThreadPool(concurrency);
        CountDownLatch start = new CountDownLatch(1);
        List<Future<Boolean>> futures = new ArrayList<>();
        try {
            for (int i = 0; i < concurrency; i++) {
                futures.add(pool.submit(() -> {
                    start.await(10, TimeUnit.SECONDS);
                    return realStore.claim(op, requestId, null);
                }));
            }
            start.countDown();
            int claimed = 0;
            for (Future<Boolean> future : futures) {
                if (future.get(30, TimeUnit.SECONDS)) {
                    claimed++;
                }
            }
            assertEquals(1, claimed, "并发 claim 成功次数必须为 1");

            Integer rows = realJdbc.queryForObject(
                    "SELECT COUNT(*) FROM callback_dedup WHERE op = ? AND request_id = ?",
                    Integer.class, op, requestId);
            assertEquals(1, rows, "callback_dedup 同键必须只有 1 行");
        } finally {
            pool.shutdownNow();
            realJdbc.update("DELETE FROM callback_dedup WHERE op = ? AND request_id = ?", op, requestId);
        }
    }

    @Test
    @DisplayName("真实 MySQL：业务异常回滚后同键可重试成功（claim 与业务同事务）")
    void rollbackThenRetry_succeeds() {
        assumeTrue(dbAvailable, "MySQL 不可用，未实测：" + dbUnavailableReason);
        String requestId = uuidRequestId();
        String op = "task_status";
        TransactionTemplate tx = new TransactionTemplate(new DataSourceTransactionManager(realDataSource));
        try {
            try {
                tx.executeWithoutResult(status -> {
                    assertTrue(realStore.claim(op, requestId, null));
                    throw new IllegalStateException("模拟业务写入失败");
                });
                fail("应当抛出业务异常");
            } catch (IllegalStateException expected) {
                // 预期：事务回滚，claim 一并回滚
            }
            Integer afterRollback = realJdbc.queryForObject(
                    "SELECT COUNT(*) FROM callback_dedup WHERE op = ? AND request_id = ?",
                    Integer.class, op, requestId);
            assertEquals(0, afterRollback, "回滚后 claim 行必须消失");

            assertTrue(realStore.claim(op, requestId, null), "同键重试必须可再次 claim");
            Integer afterRetry = realJdbc.queryForObject(
                    "SELECT COUNT(*) FROM callback_dedup WHERE op = ? AND request_id = ?",
                    Integer.class, op, requestId);
            assertEquals(1, afterRetry);
        } finally {
            realJdbc.update("DELETE FROM callback_dedup WHERE op = ? AND request_id = ?", op, requestId);
        }
    }

    // ---------------------- 工具 ----------------------

    /** 生成 36 字符、带 v1 前缀的唯一 request_id（callback_dedup.request_id 为 CHAR(36)）。 */
    private static String uuidRequestId() {
        return "v1" + UUID.randomUUID().toString().substring(2);
    }

    private static String envOrDefault(String key, String fallback) {
        String value = System.getenv(key);
        return (value == null || value.isBlank()) ? fallback : value;
    }
}
