package com.verbot.harness.service;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.baomidou.mybatisplus.spring.MybatisSqlSessionFactoryBean;
import com.verbot.event.service.EventStore;
import com.verbot.harness.config.HarnessProperties;
import com.verbot.harness.dto.JobCancelData;
import com.verbot.harness.dto.JobListData;
import com.verbot.harness.dto.internal.InternalJobClaimData;
import com.verbot.harness.dto.internal.InternalJobCreateData;
import com.verbot.harness.dto.internal.InternalJobResultData;
import com.verbot.harness.dto.request.InternalJobCancelRequest;
import com.verbot.harness.dto.request.InternalJobClaimRequest;
import com.verbot.harness.dto.request.InternalJobCreateRequest;
import com.verbot.harness.dto.request.InternalJobHeartbeatRequest;
import com.verbot.harness.dto.request.InternalJobResultRequest;
import com.verbot.harness.entity.HarnessJob;
import com.verbot.harness.mapper.HarnessJobMapper;
import com.verbot.harness.metrics.HarnessMetrics;
import com.verbot.testsupport.RealDbTestSupport;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.BeforeAll;
import io.micrometer.core.instrument.simple.SimpleMeterRegistry;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import tools.jackson.databind.ObjectMapper;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.time.Duration;
import java.time.LocalDateTime;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;
import java.util.UUID;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.function.Supplier;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * Harness Job 控制面 RealDb 测试（H3A-J）：真实 MySQL {@code verbot_test}。
 *
 * <p>覆盖 Gate 3A-B 的库级语义：并发 claim 单赢家、同 worker 重复 claim 幂等、
 * 旧 fencing token 拒绝、租约过期 → unknown（清 token，迟到写入拒绝）、配额 429、
 * 跨用户 404、Task stop 级联。事务边界用 {@link TransactionTemplate} 显式模拟生产
 * {@code @Transactional}（手工装配、无 Spring 容器，与 TaskQuotaConcurrencyTest 同法）。</p>
 *
 * <p>隔离：只连 {@code verbot_test}（{@link RealDbTestSupport} guard）；每个用例前清空
 * {@code harness_jobs}（测试库专属表），事后按 task_id 精确清理事件/任务，不删基线行。</p>
 */
class HarnessJobRealDbTest {

    private static final SecureRandom RANDOM = new SecureRandom();

    private static JdbcTemplate jdbc;

    private static HarnessJobMapper mapper;

    private static HarnessJobService service;

    private static TransactionTemplate tx;

    private static HarnessProperties properties;

    private static HarnessSpool spool;

    private static long taskMain;

    private static long taskOtherUser;

    private static boolean dbAvailable;

    private static String unavailableReason = "";

    private static final List<Long> createdTaskIds = new ArrayList<>();

    @BeforeAll
    static void initRealMysql() {
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(new MybatisConfiguration(), "");
        TableInfoHelper.initTableInfo(assistant, HarnessJob.class);

        if (!RealDbTestSupport.isAvailable()) {
            unavailableReason = RealDbTestSupport.unavailableReason();
            dbAvailable = false;
            return;
        }
        try {
            DriverManagerDataSource dataSource =
                    (DriverManagerDataSource) RealDbTestSupport.dataSource();
            JdbcTemplate jdbcTemplate = RealDbTestSupport.jdbcTemplate();

            MybatisConfiguration configuration = new MybatisConfiguration();
            configuration.setMapUnderscoreToCamelCase(true);
            configuration.addMapper(HarnessJobMapper.class);
            MybatisSqlSessionFactoryBean factoryBean = new MybatisSqlSessionFactoryBean();
            factoryBean.setDataSource(dataSource);
            factoryBean.setConfiguration(configuration);
            SqlSessionFactory factory = factoryBean.getObject();
            mapper = new SqlSessionTemplate(factory).getMapper(HarnessJobMapper.class);
            jdbc = jdbcTemplate;

            properties = new HarnessProperties();
            properties.getJobs().setEnabled(true);
            properties.getJobs().setLeaseSeconds(30);
            properties.getJobs().setMaxConcurrent(16);
            properties.getJobs().setMaxConcurrentPerUser(8);
            properties.getJobs().setMaxConcurrentPerRun(8);
            properties.getJobs().setMaxQueuedPerUser(100);
            properties.getOutput().setRetentionHours(24);

            spool = new HarnessSpool(Files.createTempDirectory("h3aj-spool-").toString());
            spool.initialize();

            service = new HarnessJobService(mapper, new EventStore(jdbcTemplate), properties, spool,
                    new ObjectMapper(),
                    new HarnessMetrics(new SimpleMeterRegistry(), properties));
            tx = new TransactionTemplate(new DataSourceTransactionManager(dataSource));

            taskMain = createTask(RealDbTestSupport.BASELINE_USER_ID,
                    RealDbTestSupport.BASELINE_AGENT_ID, "h3aj-main");
            taskOtherUser = createTask(RealDbTestSupport.OTHER_USER_ID,
                    RealDbTestSupport.OTHER_AGENT_ID, "h3aj-other");
            dbAvailable = true;
        } catch (Exception e) {
            unavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
            dbAvailable = false;
        }
    }

    @AfterAll
    static void cleanup() {
        if (!dbAvailable) {
            return;
        }
        for (Long taskId : createdTaskIds) {
            jdbc.update("DELETE FROM task_events WHERE task_id = ?", taskId);
            jdbc.update("DELETE FROM task_event_streams WHERE stream_id = ?", "task:" + taskId);
        }
        jdbc.update("DELETE FROM harness_jobs WHERE task_id IN ("
                + String.join(",", createdTaskIds.stream().map(String::valueOf).toList()) + ")");
        for (Long taskId : createdTaskIds) {
            jdbc.update("DELETE FROM tasks WHERE id = ?", taskId);
        }
    }

    @BeforeEach
    void setUp() {
        Assumptions.assumeTrue(dbAvailable, () -> "MySQL 测试库不可用：" + unavailableReason);
        jdbc.update("DELETE FROM harness_jobs WHERE task_id IN (?, ?)", taskMain, taskOtherUser);
    }

    // ==================================================================
    // claim / fencing
    // ==================================================================

    @Test
    @DisplayName("并发 claim：两个 worker 同时领取同一 Job，恰好一个赢，attempt_no=1")
    void concurrentClaim_singleWinner() throws Exception {
        HarnessJob job = createJob(taskMain, "run-single-winner");
        ExecutorService pool = Executors.newFixedThreadPool(2);
        CountDownLatch ready = new CountDownLatch(2);
        CountDownLatch go = new CountDownLatch(1);
        try {
            List<Future<String>> futures = new ArrayList<>();
            for (String worker : List.of("worker-a", "worker-b")) {
                futures.add(pool.submit(() -> {
                    ready.countDown();
                    go.await(5, TimeUnit.SECONDS);
                    try {
                        InternalJobClaimData data = inTx(() -> service.claim(job.getJobId(),
                                new InternalJobClaimRequest(worker)));
                        return "ok:" + worker + ":" + data.fencingToken();
                    } catch (HarnessJobException e) {
                        return "fail:" + e.getReasonCode();
                    }
                }));
            }
            assertTrue(ready.await(5, TimeUnit.SECONDS));
            go.countDown();
            List<String> results = new ArrayList<>();
            for (Future<String> future : futures) {
                results.add(future.get(20, TimeUnit.SECONDS));
            }
            long winners = results.stream().filter(r -> r.startsWith("ok:")).count();
            assertEquals(1, winners, "并发 claim 必须只有一个赢家：" + results);
            assertEquals(List.of("JOB_NOT_CLAIMABLE"), results.stream()
                    .filter(r -> r.startsWith("fail:"))
                    .map(r -> r.substring("fail:".length())).toList());

            HarnessJob stored = mapper.selectById(job.getJobId());
            assertEquals("running", stored.getState());
            assertEquals(1, stored.getAttemptNo());
            assertNotNull(stored.getFencingToken());
            assertEquals(64, stored.getFencingToken().length());
            assertEquals(1, countEvents(taskMain, "job_started", job.getJobId()),
                    "job_started 只写一条");
        } finally {
            pool.shutdownNow();
        }
    }

    @Test
    @DisplayName("同 worker 重复 claim：返回已有 token（attempt_no 不增、事件不重复）")
    void claim_sameWorkerIdempotent() {
        HarnessJob job = createJob(taskMain, "run-repeat-claim");
        InternalJobClaimData first = inTx(() -> service.claim(job.getJobId(),
                new InternalJobClaimRequest("worker-a")));
        InternalJobClaimData second = inTx(() -> service.claim(job.getJobId(),
                new InternalJobClaimRequest("worker-a")));

        assertEquals(first.fencingToken(), second.fencingToken());
        assertEquals(1, mapper.selectById(job.getJobId()).getAttemptNo());
        assertEquals(1, countEvents(taskMain, "job_started", job.getJobId()));

        HarnessJobException other = assertThrows(HarnessJobException.class,
                () -> inTx(() -> service.claim(job.getJobId(),
                        new InternalJobClaimRequest("worker-b"))));
        assertEquals("JOB_NOT_CLAIMABLE", other.getReasonCode());
    }

    @Test
    @DisplayName("旧 fencing token：heartbeat/result 均 409 FENCING_STALE，新 token 可写")
    void staleFencingTokenRejected() {
        HarnessJob job = createJob(taskMain, "run-stale");
        InternalJobClaimData claim = inTx(() -> service.claim(job.getJobId(),
                new InternalJobClaimRequest("worker-a")));
        String newToken = randomHex();
        jdbc.update("UPDATE harness_jobs SET fencing_token = ? WHERE job_id = ?",
                newToken, job.getJobId());

        HarnessJobException heartbeat = assertThrows(HarnessJobException.class,
                () -> inTx(() -> service.heartbeat(job.getJobId(),
                        new InternalJobHeartbeatRequest("worker-a", claim.fencingToken(), null, null, null))));
        assertEquals("FENCING_STALE", heartbeat.getReasonCode());

        HarnessJobException result = assertThrows(HarnessJobException.class,
                () -> inTx(() -> service.result(job.getJobId(),
                        resultRequest("succeeded", "worker-a", claim.fencingToken(), 0))));
        assertEquals("FENCING_STALE", result.getReasonCode());
        assertEquals("running", mapper.selectById(job.getJobId()).getState(),
                "旧 token 写入不得改变状态");

        InternalJobResultData ok = inTx(() -> service.result(job.getJobId(),
                resultRequest("succeeded", "worker-a", newToken, 0)));
        assertEquals("succeeded", ok.state());
    }

    // ==================================================================
    // 终态 / 配额
    // ==================================================================

    @Test
    @DisplayName("result：终态落库 + retention；重复同状态幂等；异状态 409；不可再 claim")
    void resultTerminalIdempotent() {
        HarnessJob job = createJob(taskMain, "run-terminal");
        InternalJobClaimData claim = inTx(() -> service.claim(job.getJobId(),
                new InternalJobClaimRequest("worker-a")));

        InternalJobResultData first = inTx(() -> service.result(job.getJobId(),
                resultRequest("succeeded", "worker-a", claim.fencingToken(), 7)));
        HarnessJob stored = mapper.selectById(job.getJobId());
        assertEquals("succeeded", stored.getState());
        assertEquals(7, stored.getExitCode());
        assertNotNull(stored.getFinishedAt());
        assertNotNull(stored.getOutputRetentionUntil(), "终态必须写 output_retention_until");
        assertEquals(1, countEvents(taskMain, "job_succeeded", job.getJobId()));

        InternalJobResultData again = inTx(() -> service.result(job.getJobId(),
                resultRequest("succeeded", "worker-a", claim.fencingToken(), 7)));
        assertEquals(stored.getFinishedAt(), again.finishedAt(), "幂等返回落库的 finished_at");
        assertEquals(1, countEvents(taskMain, "job_succeeded", job.getJobId()), "幂等不重复写事件");

        HarnessJobException conflict = assertThrows(HarnessJobException.class,
                () -> inTx(() -> service.result(job.getJobId(),
                        resultRequest("failed", "worker-a", claim.fencingToken(), 1))));
        assertEquals("JOB_STATE_CONFLICT", conflict.getReasonCode());

        HarnessJobException claimAgain = assertThrows(HarnessJobException.class,
                () -> inTx(() -> service.claim(job.getJobId(),
                        new InternalJobClaimRequest("worker-a"))));
        assertEquals("JOB_NOT_CLAIMABLE", claimAgain.getReasonCode());
    }

    @Test
    @DisplayName("配额：单用户 running 达上限后 claim → 429 JOB_LIMIT_EXCEEDED")
    void claimQuota429() {
        int original = properties.getJobs().getMaxConcurrentPerUser();
        properties.getJobs().setMaxConcurrentPerUser(1);
        try {
            HarnessJob first = createJob(taskMain, "run-quota-1");
            HarnessJob second = createJob(taskMain, "run-quota-2");
            inTx(() -> service.claim(first.getJobId(), new InternalJobClaimRequest("worker-a")));

            HarnessJobException ex = assertThrows(HarnessJobException.class,
                    () -> inTx(() -> service.claim(second.getJobId(),
                            new InternalJobClaimRequest("worker-b"))));
            assertEquals("JOB_LIMIT_EXCEEDED", ex.getReasonCode());
            assertEquals(429, ex.getStatus().value());
            assertEquals("queued", mapper.selectById(second.getJobId()).getState());
        } finally {
            properties.getJobs().setMaxConcurrentPerUser(original);
        }
    }

    // ==================================================================
    // 取消 / 级联 / 清扫 / 越权
    // ==================================================================

    @Test
    @DisplayName("取消：queued → cancelled(confirmed)；running → cancel_requested → kill 失败 cancel_failed")
    void cancelSemantics() {
        HarnessJob queued = createJob(taskMain, "run-cancel-q");
        JobCancelData cancelled = inTx(() -> service.userCancel(RealDbTestSupport.BASELINE_USER_ID,
                queued.getJobId()));
        assertEquals("cancelled", cancelled.state());
        assertTrue(cancelled.confirmed());
        assertEquals(1, countEvents(taskMain, "job_cancelled", queued.getJobId()));

        HarnessJob running = createJob(taskMain, "run-cancel-r");
        InternalJobClaimData claim = inTx(() -> service.claim(running.getJobId(),
                new InternalJobClaimRequest("worker-a")));
        JobCancelData requested = inTx(() -> service.userCancel(
                RealDbTestSupport.BASELINE_USER_ID, running.getJobId()));
        assertEquals("cancel_requested", requested.state());
        assertTrue(!requested.confirmed(), "running 取消未确认前 confirmed=false");
        assertNotNull(mapper.selectById(running.getJobId()).getCancelRequestedAt());

        inTx(() -> service.internalCancel(running.getJobId(),
                new InternalJobCancelRequest("worker-a", claim.fencingToken(), false, "kill failed")));
        HarnessJob failed = mapper.selectById(running.getJobId());
        assertEquals("cancel_failed", failed.getState());
        assertEquals("cancel_failed", failed.getErrorCode());
        assertEquals(1, countEvents(taskMain, "job_cancel_failed", running.getJobId()));

        // 契约：已终态重复取消 → 200 幂等原状态，confirmed 仅 cancelled 为 true（不假成功）
        JobCancelData repeat = inTx(() -> service.userCancel(
                RealDbTestSupport.BASELINE_USER_ID, running.getJobId()));
        assertEquals("cancel_failed", repeat.state());
        assertTrue(!repeat.confirmed(), "取消失败不得返回 confirmed=true");
    }

    @Test
    @DisplayName("租约过期：sweep 置 unknown、清 worker/token/lease，写 job_unknown；迟到写入 409")
    void leaseExpiredBecomesUnknown() {
        HarnessJob job = createJob(taskMain, "run-lease");
        InternalJobClaimData claim = inTx(() -> service.claim(job.getJobId(),
                new InternalJobClaimRequest("worker-a")));
        jdbc.update("UPDATE harness_jobs SET lease_expires_at = DATE_SUB(NOW(3), INTERVAL 5 SECOND)"
                + " WHERE job_id = ?", job.getJobId());

        int swept = inTx(() -> service.sweepExpiredLeases());
        assertEquals(1, swept);

        HarnessJob stored = mapper.selectById(job.getJobId());
        assertEquals("unknown", stored.getState());
        assertNull(stored.getWorkerId());
        assertNull(stored.getFencingToken());
        assertNull(stored.getLeaseExpiresAt());
        assertNull(stored.getFinishedAt(), "unknown 非终态，不写 finished_at");
        assertEquals(1, countEvents(taskMain, "job_unknown", job.getJobId()));

        HarnessJobException late = assertThrows(HarnessJobException.class,
                () -> inTx(() -> service.result(job.getJobId(),
                        resultRequest("succeeded", "worker-a", claim.fencingToken(), 0))));
        assertEquals("FENCING_STALE", late.getReasonCode());

        assertEquals(0, inTx(() -> service.sweepExpiredLeases()), "已 unknown 不重复清扫");
    }

    @Test
    @DisplayName("Task stop 级联：queued→cancelled、running→cancel_requested")
    void taskStopCascade() {
        String runId = "run-stop-cascade";
        HarnessJob queued = createJob(taskMain, runId);
        HarnessJob running = createJob(taskMain, runId);
        inTx(() -> service.claim(running.getJobId(), new InternalJobClaimRequest("worker-a")));

        assertEquals(2, inTx(() -> service.cancelByRun(runId)));
        assertEquals("cancelled", mapper.selectById(queued.getJobId()).getState());
        assertEquals("cancel_requested", mapper.selectById(running.getJobId()).getState());
        assertEquals(1, countEvents(taskMain, "job_cancelled", queued.getJobId()));
        assertEquals(1, countEvents(taskMain, "job_cancel_requested", running.getJobId()));
    }

    @Test
    @DisplayName("跨用户/软删：详情/取消 404；列表不返回他人 Job")
    void crossUser404() {
        HarnessJob job = createJob(taskMain, "run-cross-user");
        long otherUser = RealDbTestSupport.OTHER_USER_ID;

        assertThrows(HarnessJobException.class, () -> service.detail(otherUser, job.getJobId()));
        assertThrows(HarnessJobException.class, () -> service.userCancel(otherUser, job.getJobId()));

        JobListData otherList = service.list(otherUser, null, null, 20, null);
        assertTrue(otherList.jobs().stream().noneMatch(j -> j.jobId().equals(job.getJobId())));

        JobListData ownList = service.list(RealDbTestSupport.BASELINE_USER_ID, taskMain, null, 20, null);
        assertTrue(ownList.jobs().stream().anyMatch(j -> j.jobId().equals(job.getJobId())));

        jdbc.update("UPDATE tasks SET is_deleted = 1 WHERE id = ?", taskMain);
        try {
            assertThrows(HarnessJobException.class,
                    () -> service.detail(RealDbTestSupport.BASELINE_USER_ID, job.getJobId()));
            JobListData afterDelete = service.list(RealDbTestSupport.BASELINE_USER_ID, null, null,
                    20, null);
            assertTrue(afterDelete.jobs().stream().noneMatch(j -> j.jobId().equals(job.getJobId())),
                    "任务软删后 Job 不在列表返回");
        } finally {
            jdbc.update("UPDATE tasks SET is_deleted = 0 WHERE id = ?", taskMain);
        }
    }

    @Test
    @DisplayName("创建幂等（真实唯一键）：同 key 两键同 Job、只一条 job_queued")
    void idempotentCreate() {
        String key = randomHex();
        InternalJobCreateData first = inTx(() -> service.create(new InternalJobCreateRequest(
                taskMain, "run-idem", "shell_exec", key, randomHex(), "echo hi", 900)));
        InternalJobCreateData second = inTx(() -> service.create(new InternalJobCreateRequest(
                taskMain, "run-idem", "shell_exec", key, randomHex(), "echo hi", 900)));
        assertEquals(first.jobId(), second.jobId());
        assertEquals(1, countEvents(taskMain, "job_queued", first.jobId()));
        Long rows = jdbc.queryForObject(
                "SELECT COUNT(*) FROM harness_jobs WHERE idempotency_key = ?", Long.class, key);
        assertEquals(1L, rows);
    }

    // ==================================================================
    // M1：create 的用户级串行化（queued 配额 + 幂等）
    // ==================================================================

    @Test
    @DisplayName("M1 并发 create（8 线程 / 不同幂等键）：queued 恰好到上限，不超限、无死锁/500")
    void concurrentCreate_queuedQuotaNotExceeded() throws Exception {
        long before = mapper.countQueuedByUser(RealDbTestSupport.BASELINE_USER_ID);
        int originalMax = properties.getJobs().getMaxQueuedPerUser();
        properties.getJobs().setMaxQueuedPerUser((int) before + 3);
        try {
            List<String> keys = new ArrayList<>();
            for (int i = 0; i < 8; i++) {
                keys.add(randomHex());
            }
            List<String> results = runConcurrentCreates(taskMain, keys);

            assertEquals(3, results.stream().filter(r -> r.startsWith("ok:")).count(),
                    "上限=before+3，只能成功 3 个：" + results);
            assertEquals(5, results.stream().filter(r -> r.equals("fail:JOB_LIMIT_EXCEEDED")).count(),
                    "其余必须是配额 429（出现其它 reason/异常即死锁或 500）：" + results);
            assertEquals(before + 3, mapper.countQueuedByUser(RealDbTestSupport.BASELINE_USER_ID),
                    "queued 行数必须恰好停在上限，不得突破");
            assertEquals(before + 3, jdbc.queryForObject("SELECT COUNT(*) FROM harness_jobs"
                    + " WHERE user_id = ? AND state = 'queued'", Long.class,
                    RealDbTestSupport.BASELINE_USER_ID));
        } finally {
            properties.getJobs().setMaxQueuedPerUser(originalMax);
        }
    }

    @Test
    @DisplayName("M1 并发 create（8 线程 / 同一幂等键）：只落一行，全部返回同一个 Job")
    void concurrentCreate_sameIdempotencyKeySingleWinner() throws Exception {
        String key = randomHex();
        List<String> keys = new ArrayList<>();
        for (int i = 0; i < 8; i++) {
            keys.add(key);
        }
        List<String> results = runConcurrentCreates(taskMain, keys);

        assertTrue(results.stream().allMatch(r -> r.startsWith("ok:")), results.toString());
        String jobId = results.getFirst().substring("ok:".length());
        assertTrue(results.stream().allMatch(r -> r.equals("ok:" + jobId)),
                "固定幂等键的并发请求必须返回同一个新 Job：" + results);
        assertEquals(1, jdbc.queryForObject("SELECT COUNT(*) FROM harness_jobs"
                + " WHERE idempotency_key = ?", Long.class, key));
        assertEquals(1, countEvents(taskMain, "job_queued", jobId));
    }

    // ==================================================================
    // 人工 retry
    // ==================================================================

    @Test
    @DisplayName("人工 retry 真实状态矩阵：仅 failed/timed_out 新建 queued，原 Job 不变")
    void retryStateMatrix() {
        long userId = RealDbTestSupport.BASELINE_USER_ID;
        for (String state : HarnessJobState.ALL) {
            HarnessJob original = createJob(taskMain, "run-retry-matrix-" + state);
            jdbc.update("UPDATE harness_jobs SET state = ?, retry_depth = 0 WHERE job_id = ?",
                    state, original.getJobId());
            if (HarnessJobState.isRetryable(state)) {
                var data = inTx(() -> service.retry(userId, original.getJobId()));
                HarnessJob created = mapper.selectById(data.job().jobId());
                assertEquals("queued", created.getState());
                assertEquals(original.getJobId(), created.getRetryOfJobId());
                assertEquals(1, created.getRetryDepth());
                assertEquals(state, mapper.selectById(original.getJobId()).getState());
                assertEquals(1, countEvents(taskMain, "job_retry_requested", created.getJobId()));
            } else {
                HarnessJobException ex = assertThrows(HarnessJobException.class,
                        () -> inTx(() -> service.retry(userId, original.getJobId())));
                assertEquals("JOB_NOT_RETRYABLE", ex.getReasonCode(), state);
            }
        }
        assertEquals(0, jdbc.queryForObject("SELECT COUNT(*) FROM harness_jobs"
                + " WHERE retry_of_job_id IS NOT NULL AND retry_depth <> 1", Long.class));
    }

    @Test
    @DisplayName("人工 retry 并发幂等：8 个同原 Job 请求只创建一个新 Job/一条事件")
    void concurrentRetry_idempotent() throws Exception {
        HarnessJob original = createJob(taskMain, "run-retry-concurrent");
        jdbc.update("UPDATE harness_jobs SET state = 'failed' WHERE job_id = ?", original.getJobId());
        List<String> results = runConcurrentRetries(List.of(original.getJobId(), original.getJobId(),
                original.getJobId(), original.getJobId(), original.getJobId(), original.getJobId(),
                original.getJobId(), original.getJobId()));
        assertTrue(results.stream().allMatch(r -> r.startsWith("ok:")), results.toString());
        String retryId = results.getFirst().substring("ok:".length());
        assertTrue(results.stream().allMatch(r -> r.equals("ok:" + retryId)), results.toString());
        assertEquals(1, jdbc.queryForObject("SELECT COUNT(*) FROM harness_jobs"
                + " WHERE retry_of_job_id = ?", Long.class, original.getJobId()));
        assertEquals(1, countEvents(taskMain, "job_retry_requested", retryId));

        HarnessJob stored = mapper.selectById(retryId);
        String expectedKey = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                .digest(("job-retry|" + RealDbTestSupport.BASELINE_USER_ID + "|"
                        + original.getJobId()).getBytes(StandardCharsets.UTF_8)));
        assertEquals(expectedKey, stored.getIdempotencyKey());
        String payload = jdbc.queryForObject("SELECT payload FROM task_events"
                + " WHERE task_id = ? AND event_type = 'job_retry_requested'"
                + " AND payload LIKE ?", String.class, taskMain, "%" + retryId + "%");
        assertTrue(payload.contains(original.getJobId()));
        assertEquals(1, new ObjectMapper().readTree(payload).get("retry_depth").asInt());
    }

    @Test
    @DisplayName("人工 retry 层数：链式 depth 1..3，第 4 次 409 JOB_RETRY_LIMIT")
    void retryDepthChain() {
        HarnessJob current = createJob(taskMain, "run-retry-chain");
        jdbc.update("UPDATE harness_jobs SET state = 'failed', retry_depth = 0 WHERE job_id = ?",
                current.getJobId());
        for (int depth = 1; depth <= 3; depth++) {
            String fromId = current.getJobId();
            var data = inTx(() -> service.retry(RealDbTestSupport.BASELINE_USER_ID, fromId));
            current = mapper.selectById(data.job().jobId());
            assertEquals(depth, current.getRetryDepth());
            assertEquals(fromId, current.getRetryOfJobId());
            assertEquals("queued", current.getState());
            jdbc.update("UPDATE harness_jobs SET state = 'failed' WHERE job_id = ?",
                    current.getJobId());
        }
        String lastJobId = current.getJobId();
        HarnessJobException limit = assertThrows(HarnessJobException.class,
                () -> inTx(() -> service.retry(RealDbTestSupport.BASELINE_USER_ID, lastJobId)));
        assertEquals("JOB_RETRY_LIMIT", limit.getReasonCode());
        assertEquals(3, jdbc.queryForObject("SELECT COUNT(*) FROM harness_jobs"
                + " WHERE task_id = ? AND retry_depth BETWEEN 1 AND 3", Long.class, taskMain));
    }

    @Test
    @DisplayName("人工 retry 归属：跨用户/任务软删/用户软注销统一 404，且不创建 Job")
    void retryOwnershipAndSoftDelete() {
        HarnessJob original = createJob(taskMain, "run-retry-owner");
        jdbc.update("UPDATE harness_jobs SET state = 'failed' WHERE job_id = ?", original.getJobId());
        HarnessJobException other = assertThrows(HarnessJobException.class,
                () -> inTx(() -> service.retry(RealDbTestSupport.OTHER_USER_ID,
                        original.getJobId())));
        assertEquals(HttpStatus.NOT_FOUND, other.getStatus());

        jdbc.update("UPDATE tasks SET is_deleted = 1 WHERE id = ?", taskMain);
        try {
            HarnessJobException deletedTask = assertThrows(HarnessJobException.class,
                    () -> inTx(() -> service.retry(RealDbTestSupport.BASELINE_USER_ID,
                            original.getJobId())));
            assertEquals(HttpStatus.NOT_FOUND, deletedTask.getStatus());
        } finally {
            jdbc.update("UPDATE tasks SET is_deleted = 0 WHERE id = ?", taskMain);
        }

        jdbc.update("UPDATE users SET is_deleted = 1 WHERE id = ?",
                RealDbTestSupport.BASELINE_USER_ID);
        try {
            HarnessJobException deletedUser = assertThrows(HarnessJobException.class,
                    () -> inTx(() -> service.retry(RealDbTestSupport.BASELINE_USER_ID,
                            original.getJobId())));
            assertEquals(HttpStatus.NOT_FOUND, deletedUser.getStatus());
        } finally {
            jdbc.update("UPDATE users SET is_deleted = 0 WHERE id = ?",
                    RealDbTestSupport.BASELINE_USER_ID);
        }
        assertEquals(0, jdbc.queryForObject("SELECT COUNT(*) FROM harness_jobs"
                + " WHERE retry_of_job_id = ?", Long.class, original.getJobId()));
    }

    @Test
    @DisplayName("人工 retry 并发 queued 配额：用户行锁串行化，上限 1 时仅一个成功")
    void concurrentRetry_quotaSerialized() throws Exception {
        HarnessJob first = createJob(taskMain, "run-retry-quota-a");
        HarnessJob second = createJob(taskMain, "run-retry-quota-b");
        jdbc.update("UPDATE harness_jobs SET state = 'failed' WHERE job_id IN (?, ?)",
                first.getJobId(), second.getJobId());
        int original = properties.getJobs().getMaxQueuedPerUser();
        properties.getJobs().setMaxQueuedPerUser(1);
        try {
            List<String> results = runConcurrentRetries(List.of(first.getJobId(), second.getJobId()));
            assertEquals(1, results.stream().filter(r -> r.startsWith("ok:")).count(), results.toString());
            assertEquals(1, results.stream().filter(r -> r.equals("fail:JOB_LIMIT_EXCEEDED")).count(),
                    results.toString());
            assertEquals(1, jdbc.queryForObject("SELECT COUNT(*) FROM harness_jobs"
                    + " WHERE task_id = ? AND user_id = ? AND state = 'queued'", Long.class,
                    taskMain, RealDbTestSupport.BASELINE_USER_ID));
        } finally {
            properties.getJobs().setMaxQueuedPerUser(original);
        }
    }

    @Test
    @DisplayName("人工 retry 事务原子性：业务回滚时新 Job 与 job_retry_requested 同时不存在")
    void retryEventAndJobRollbackTogether() {
        HarnessJob original = createJob(taskMain, "run-retry-rollback");
        jdbc.update("UPDATE harness_jobs SET state = 'failed' WHERE job_id = ?", original.getJobId());
        tx.execute(status -> {
            service.retry(RealDbTestSupport.BASELINE_USER_ID, original.getJobId());
            status.setRollbackOnly();
            return null;
        });
        assertEquals(0, jdbc.queryForObject("SELECT COUNT(*) FROM harness_jobs"
                + " WHERE retry_of_job_id = ?", Long.class, original.getJobId()));
        assertEquals(0, jdbc.queryForObject("SELECT COUNT(*) FROM task_events"
                + " WHERE task_id = ? AND event_type = 'job_retry_requested' AND payload LIKE ?",
                Long.class, taskMain, "%" + original.getJobId() + "%"));
    }

    @Test
    @DisplayName("M4：同一原 Job 只有一条直接 retry；唯一键拒绝第二条；多 NULL 不受影响；原 Job 不变")
    void retry_uniqueDirectRetryPerOriginal() throws Exception {
        HarnessJob original = createJob(taskMain, "run-m4-unique");
        jdbc.update("UPDATE harness_jobs SET state = 'failed' WHERE job_id = ?", original.getJobId());

        // 并发两条 retry：用户行锁 + 固定幂等键 → 只成功一条链，两条返回同一个 Job
        List<String> results = runConcurrentRetries(List.of(original.getJobId(), original.getJobId()));
        assertTrue(results.stream().allMatch(r -> r.startsWith("ok:")), results.toString());
        String retryId = results.getFirst().substring("ok:".length());
        assertTrue(results.stream().allMatch(r -> r.equals("ok:" + retryId)), results.toString());
        assertEquals(1, jdbc.queryForObject("SELECT COUNT(*) FROM harness_jobs"
                + " WHERE retry_of_job_id = ?", Long.class, original.getJobId()),
                "同一原 Job 只能有一条直接 retry");

        // 唯一键本身：换一个幂等键直接插入第二条「直接 retry」→ 1062 被拒
        assertThrows(DuplicateKeyException.class, () -> jdbc.update(
                "INSERT INTO harness_jobs (job_id, idempotency_key, task_id, run_id, retry_of_job_id,"
                        + " retry_depth, agent_id, user_id, tool, args_hash, args_preview, state,"
                        + " spool_ref) VALUES (?, ?, ?, NULL, ?, 1, ?, ?, 'shell_exec', ?, 'echo hi',"
                        + " 'queued', '')",
                UUID.randomUUID().toString(), randomHex(), taskMain, original.getJobId(),
                RealDbTestSupport.BASELINE_AGENT_ID, RealDbTestSupport.BASELINE_USER_ID, randomHex()));
        assertEquals(1, jdbc.queryForObject("SELECT COUNT(*) FROM harness_jobs"
                + " WHERE retry_of_job_id = ?", Long.class, original.getJobId()));

        // MySQL 唯一索引允许多个 NULL：原始 Job（retry_of_job_id IS NULL）可以共存
        HarnessJob another = createJob(taskMain, "run-m4-null");
        assertEquals(2, jdbc.queryForObject("SELECT COUNT(*) FROM harness_jobs"
                + " WHERE task_id = ? AND retry_of_job_id IS NULL", Long.class, taskMain),
                "原 Job 与新原始 Job 两条 NULL 必须共存（唯一索引不限制 NULL）");
        assertNull(mapper.selectById(another.getJobId()).getRetryOfJobId());

        // 原 Job 状态与参数不得被 retry 改动
        HarnessJob storedOriginal = mapper.selectById(original.getJobId());
        assertEquals("failed", storedOriginal.getState());
        assertEquals(original.getTool(), storedOriginal.getTool());
        assertEquals(original.getArgsHash(), storedOriginal.getArgsHash());
        assertEquals(original.getArgsPreview(), storedOriginal.getArgsPreview());
        assertEquals(original.getTimeoutSeconds(), storedOriginal.getTimeoutSeconds());
        assertEquals(original.getRetryDepth(), storedOriginal.getRetryDepth());
    }

    @Test
    @DisplayName("spool 清理：仅终态+到期删除文件并清空 spool_ref；未到期/非终态保留")
    void cleanupExpiredSpools_terminalOnly() throws Exception {
        String suffix = UUID.randomUUID().toString().substring(0, 8);
        // 1) 终态 + 到期 → 删除
        HarnessJob expired = createJob(taskMain, "run-cleanup-expired-" + suffix);
        InternalJobClaimData expiredClaim = inTx(() -> service.claim(expired.getJobId(),
                new InternalJobClaimRequest("worker-cleanup")));
        inTx(() -> service.result(expired.getJobId(), resultRequest(
                "succeeded", "worker-cleanup", expiredClaim.fencingToken(), 0)));
        jdbc.update("UPDATE harness_jobs SET output_retention_until = ? WHERE job_id = ?",
                LocalDateTime.now().minusMinutes(10), expired.getJobId());
        Path expiredDir = spool.jobDir(RealDbTestSupport.BASELINE_USER_ID, taskMain,
                expired.getJobId());
        Files.createDirectories(expiredDir.resolve("nested"));
        Files.writeString(expiredDir.resolve("stdout.log"), "expired");
        Files.writeString(expiredDir.resolve("nested").resolve("stderr.log"), "expired");

        // 2) 终态但未到期 → 保留
        HarnessJob notExpired = createJob(taskMain, "run-cleanup-not-expired-" + suffix);
        InternalJobClaimData notExpiredClaim = inTx(() -> service.claim(notExpired.getJobId(),
                new InternalJobClaimRequest("worker-cleanup")));
        inTx(() -> service.result(notExpired.getJobId(), resultRequest(
                "failed", "worker-cleanup", notExpiredClaim.fencingToken(), 1)));
        Path retainedDir = spool.jobDir(RealDbTestSupport.BASELINE_USER_ID, taskMain,
                notExpired.getJobId());
        Files.createDirectories(retainedDir);
        Files.writeString(retainedDir.resolve("stdout.log"), "still-retained");

        // 3) 非终态（running）即使 retention 已过 → 保留
        HarnessJob running = createJob(taskMain, "run-cleanup-running-" + suffix);
        inTx(() -> service.claim(running.getJobId(),
                new InternalJobClaimRequest("worker-cleanup")));
        jdbc.update("UPDATE harness_jobs SET output_retention_until = ? WHERE job_id = ?",
                LocalDateTime.now().minusHours(1), running.getJobId());
        Path runningDir = spool.jobDir(RealDbTestSupport.BASELINE_USER_ID, taskMain,
                running.getJobId());
        Files.createDirectories(runningDir);
        Files.writeString(runningDir.resolve("stdout.log"), "active");

        assertEquals(1, service.cleanupExpiredSpools(), "本轮只应清理 1 个终态+到期 Job");

        assertFalse(Files.exists(expiredDir), "到期终端 Job 目录必须删除");
        assertEquals("", mapper.selectById(expired.getJobId()).getSpoolRef(),
                "删除成功后 spool_ref 必须清空");
        assertNotNull(mapper.selectById(expired.getJobId()), "Job 行必须保留");

        assertTrue(Files.exists(retainedDir.resolve("stdout.log")), "未到期不得删除");
        assertFalse(mapper.selectById(notExpired.getJobId()).getSpoolRef().isBlank(),
                "未到期必须保留 spool_ref");
        assertTrue(Files.exists(runningDir.resolve("stdout.log")), "非终态不得删除");
        assertFalse(mapper.selectById(running.getJobId()).getSpoolRef().isBlank(),
                "非终态必须保留 spool_ref");

        // 清理后输出 API 复核：终态 + spool_ref='' → 410（真实 Job 行 + 真实 spool）
        HarnessJobOutputService outputService =
                new HarnessJobOutputService(service, spool, properties);
        HarnessJobException expiredRead = assertThrows(HarnessJobException.class,
                () -> outputService.read(RealDbTestSupport.BASELINE_USER_ID, expired.getJobId(),
                        "stdout", 0L, 1024));
        assertEquals("OUTPUT_EXPIRED", expiredRead.getReasonCode());

        assertEquals(0, service.cleanupExpiredSpools(), "第二轮无可清理候选（幂等）");
    }

    @Test
    @DisplayName("awaitRunTerminal：无 Job/全部终态 true；存在非终态（含 unknown）超时 false")
    void awaitRunTerminal_pollsUntilTerminal() {
        assertTrue(service.awaitRunTerminal("run-await-none-" + UUID.randomUUID(),
                Duration.ofMillis(50)), "无 Job 立即确认");

        String runId = "run-await-" + UUID.randomUUID();
        HarnessJob queued = createJob(taskMain, runId);
        assertFalse(service.awaitRunTerminal(runId, Duration.ofMillis(300)),
                "queued 未确认时必须超时返回 false");

        inTx(() -> service.userCancel(RealDbTestSupport.BASELINE_USER_ID, queued.getJobId()));
        assertTrue(service.awaitRunTerminal(runId, Duration.ofMillis(300)),
                "全部终态后必须返回 true");

        HarnessJob unknown = createJob(taskMain, "run-await-unknown-" + UUID.randomUUID());
        jdbc.update("UPDATE harness_jobs SET state = 'unknown', fencing_token = NULL,"
                + " worker_id = NULL WHERE job_id = ?", unknown.getJobId());
        assertFalse(service.awaitRunTerminal(unknown.getRunId(), Duration.ofMillis(100)),
                "unknown 不是终态，不能确认安全停止");
    }

    // ==================================================================
    // helpers
    // ==================================================================

    private static long createTask(long userId, long agentId, String prefix) {
        String title = prefix + "-" + UUID.randomUUID();
        jdbc.update("INSERT INTO tasks (user_id, agent_id, title, input_text, input_type,"
                        + " command_mode, workspace_path) VALUES (?, ?, ?, 'h3aj fixture', 'text',"
                        + " 'goal', '/tmp')",
                userId, agentId, title);
        Long id = jdbc.queryForObject("SELECT id FROM tasks WHERE title = ?", Long.class, title);
        assertNotNull(id);
        createdTaskIds.add(id);
        return id;
    }

    private static HarnessJob createJob(long taskId, String runId) {
        InternalJobCreateData data = inTx(() -> service.create(new InternalJobCreateRequest(
                taskId, runId, "shell_exec", randomHex(), randomHex(), "echo hi", 900)));
        return mapper.selectById(data.jobId());
    }

    private static InternalJobResultRequest resultRequest(String state, String worker, String token,
                                                          int exitCode) {
        return new InternalJobResultRequest(worker, token, state, exitCode, false,
                "cancelled".equals(state), false, 10L, 2L, null, null, "");
    }

    private static int countEvents(long taskId, String eventType, String jobId) {
        Integer count = jdbc.queryForObject(
                "SELECT COUNT(*) FROM task_events WHERE task_id = ? AND event_type = ?"
                        + " AND payload LIKE ?",
                Integer.class, taskId, eventType, "%" + jobId + "%");
        return count == null ? 0 : count;
    }

    private static List<String> runConcurrentRetries(List<String> jobIds) throws Exception {
        ExecutorService pool = Executors.newFixedThreadPool(jobIds.size());
        CountDownLatch ready = new CountDownLatch(jobIds.size());
        CountDownLatch go = new CountDownLatch(1);
        try {
            List<Future<String>> futures = new ArrayList<>();
            for (String jobId : jobIds) {
                futures.add(pool.submit(() -> {
                    ready.countDown();
                    go.await(5, TimeUnit.SECONDS);
                    try {
                        var data = inTx(() -> service.retry(RealDbTestSupport.BASELINE_USER_ID,
                                jobId));
                        return "ok:" + data.job().jobId();
                    } catch (HarnessJobException e) {
                        return "fail:" + e.getReasonCode();
                    }
                }));
            }
            assertTrue(ready.await(5, TimeUnit.SECONDS));
            go.countDown();
            List<String> results = new ArrayList<>();
            for (Future<String> future : futures) {
                results.add(future.get(20, TimeUnit.SECONDS));
            }
            return results;
        } finally {
            pool.shutdownNow();
        }
    }

    /** 并发 create（M1）：每个线程独立事务、独立幂等键/同键由调用方决定，返回 ok:jobId / fail:code。 */
    private static List<String> runConcurrentCreates(long taskId, List<String> idempotencyKeys)
            throws Exception {
        ExecutorService pool = Executors.newFixedThreadPool(idempotencyKeys.size());
        CountDownLatch ready = new CountDownLatch(idempotencyKeys.size());
        CountDownLatch go = new CountDownLatch(1);
        try {
            List<Future<String>> futures = new ArrayList<>();
            for (String key : idempotencyKeys) {
                futures.add(pool.submit(() -> {
                    ready.countDown();
                    go.await(5, TimeUnit.SECONDS);
                    try {
                        InternalJobCreateData data = inTx(() -> service.create(
                                new InternalJobCreateRequest(taskId, "run-create-concurrent",
                                        "shell_exec", key, randomHex(), "echo hi", 900)));
                        return "ok:" + data.jobId();
                    } catch (HarnessJobException e) {
                        return "fail:" + e.getReasonCode();
                    }
                }));
            }
            assertTrue(ready.await(5, TimeUnit.SECONDS));
            go.countDown();
            List<String> results = new ArrayList<>();
            for (Future<String> future : futures) {
                // 死锁/锁等待超时会以异常形式炸在这里，不会被当成业务失败吞掉
                results.add(future.get(30, TimeUnit.SECONDS));
            }
            return results;
        } finally {
            pool.shutdownNow();
        }
    }

    private static String randomHex() {
        byte[] bytes = new byte[32];
        RANDOM.nextBytes(bytes);
        return HexFormat.of().formatHex(bytes);
    }

    private static <T> T inTx(Supplier<T> action) {
        return tx.execute(status -> action.get());
    }
}