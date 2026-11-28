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
import com.verbot.testsupport.RealDbTestSupport;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.apache.ibatis.session.SqlSessionFactory;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Assumptions;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mybatis.spring.SqlSessionTemplate;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DriverManagerDataSource;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.transaction.support.TransactionTemplate;

import tools.jackson.databind.ObjectMapper;

import java.nio.file.Files;
import java.nio.file.Path;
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
                    new ObjectMapper());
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

    private static String randomHex() {
        byte[] bytes = new byte[32];
        RANDOM.nextBytes(bytes);
        return HexFormat.of().formatHex(bytes);
    }

    private static <T> T inTx(Supplier<T> action) {
        return tx.execute(status -> action.get());
    }
}