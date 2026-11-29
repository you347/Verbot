package com.verbot.harness.service;

import com.verbot.event.service.EventStore;
import com.verbot.harness.config.HarnessProperties;
import com.verbot.harness.entity.HarnessJob;
import com.verbot.harness.mapper.HarnessJobMapper;
import com.verbot.harness.metrics.HarnessMetrics;

import io.micrometer.core.instrument.simple.SimpleMeterRegistry;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.mockito.junit.jupiter.MockitoSettings;
import org.mockito.quality.Strictness;

import tools.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDateTime;
import java.util.List;
import java.util.UUID;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

/**
 * spool 到期清理单元测试（H3B-J）：临时 spool 根，钉住「只删终态+到期、
 * 路径严格按 id、失败保留 spool_ref」。
 *
 * <p>SQL 级筛选（未到期/非终态不进候选）由 {@code HarnessJobRealDbTest} 覆盖；
 * 本类验证 Service 的防御性复核与文件删除边界。</p>
 */
@ExtendWith(MockitoExtension.class)
@MockitoSettings(strictness = Strictness.LENIENT)
class HarnessJobCleanupTest {

    private static final long USER_ID = 11L;

    private static final long TASK_ID = 22L;

    @TempDir
    Path tempDir;

    @Mock
    private HarnessJobMapper mapper;

    @Mock
    private EventStore eventStore;

    private HarnessProperties properties;

    private HarnessSpool spool;

    private HarnessJobService service;

    @BeforeEach
    void setUp() {
        properties = new HarnessProperties();
        properties.getJobs().setEnabled(true);
        properties.getOutput().setCleanupEnabled(true);
        properties.getOutput().setRetentionHours(24);
        spool = new HarnessSpool(tempDir.toString());
        spool.initialize();
        service = new HarnessJobService(mapper, eventStore, properties, spool, new ObjectMapper(),
                new HarnessMetrics(new SimpleMeterRegistry(), properties));
    }

    @Test
    @DisplayName("终态+到期：删除 Job 目录文件并清空 spool_ref（行不删）")
    void cleanup_expiredTerminal_deletesDirAndClearsRef() throws IOException {
        HarnessJob job = terminalJob("succeeded", LocalDateTime.now().minusMinutes(5));
        Path dir = spool.jobDir(USER_ID, TASK_ID, job.getJobId());
        Files.createDirectories(dir.resolve("nested"));
        Files.writeString(dir.resolve("stdout.log"), "hello");
        Files.writeString(dir.resolve("meta.json"), "{}");
        Files.writeString(dir.resolve("nested").resolve("stderr.log"), "err");
        when(mapper.selectSpoolCleanupCandidates(any(), anyInt())).thenReturn(List.of(job));
        when(mapper.clearSpoolRef(job.getJobId(), job.getSpoolRef())).thenReturn(1);

        assertEquals(1, service.cleanupExpiredSpools());

        assertFalse(Files.exists(dir), "Job 目录（含嵌套文件）必须整体删除");
        assertTrue(Files.exists(spool.root().resolve(Long.toString(USER_ID))),
                "父目录不属于 Job，不应被删除");
        verify(mapper).clearSpoolRef(job.getJobId(), job.getSpoolRef());
    }

    @Test
    @DisplayName("未到期/非终态/空 ref：即使进入候选也不删文件、不清 spool_ref")
    void cleanup_ineligible_skipped() throws IOException {
        HarnessJob notExpired = terminalJob("succeeded", LocalDateTime.now().plusHours(1));
        HarnessJob running = terminalJob("running", LocalDateTime.now().minusHours(1));
        HarnessJob blankRef = terminalJob("failed", LocalDateTime.now().minusHours(1));
        blankRef.setSpoolRef("");
        Path notExpiredDir = writeMarker(notExpired);
        Path runningDir = writeMarker(running);
        when(mapper.selectSpoolCleanupCandidates(any(), anyInt()))
                .thenReturn(List.of(notExpired, running, blankRef));

        assertEquals(0, service.cleanupExpiredSpools());

        assertTrue(Files.exists(notExpiredDir), "未到期不得删除");
        assertTrue(Files.exists(runningDir), "非终态不得删除");
        verify(mapper, never()).clearSpoolRef(anyString(), anyString());
    }

    @Test
    @DisplayName("越界/非标准 spool_ref：拒绝删除，保留 spool_ref，不动任何文件")
    void cleanup_nonCanonicalRef_rejected() throws IOException {
        HarnessJob job = terminalJob("cancelled", LocalDateTime.now().minusMinutes(1));
        job.setSpoolRef("../" + TASK_ID + "/" + job.getJobId());
        Path dir = writeMarker(job);
        when(mapper.selectSpoolCleanupCandidates(any(), anyInt())).thenReturn(List.of(job));

        assertEquals(0, service.cleanupExpiredSpools());

        assertTrue(Files.exists(dir.resolve("stdout.log")), "非标准 ref 不得触发删除");
        verify(mapper, never()).clearSpoolRef(anyString(), anyString());
    }

    @Test
    @DisplayName("非法 job_id：路径构造拒绝，跳过并保留 spool_ref")
    void cleanup_invalidJobId_skipped() {
        HarnessJob job = terminalJob("failed", LocalDateTime.now().minusMinutes(1));
        job.setJobId("../../etc");
        job.setSpoolRef("11/22/../../etc");
        when(mapper.selectSpoolCleanupCandidates(any(), anyInt())).thenReturn(List.of(job));

        assertEquals(0, service.cleanupExpiredSpools());
        verify(mapper, never()).clearSpoolRef(anyString(), anyString());
    }

    @Test
    @DisplayName("目录已不存在：幂等成功并清空 spool_ref（上轮已删文件）")
    void cleanup_missingDir_clearsRef() {
        HarnessJob job = terminalJob("timed_out", LocalDateTime.now().minusMinutes(1));
        when(mapper.selectSpoolCleanupCandidates(any(), anyInt())).thenReturn(List.of(job));
        when(mapper.clearSpoolRef(job.getJobId(), job.getSpoolRef())).thenReturn(1);

        assertEquals(1, service.cleanupExpiredSpools());
        verify(mapper).clearSpoolRef(job.getJobId(), job.getSpoolRef());
    }

    @Test
    @DisplayName("Job 路径被普通文件占用：拒绝删除并保留 spool_ref（下轮重试）")
    void cleanup_jobPathNotDirectory_keepsRef() throws IOException {
        HarnessJob job = terminalJob("cancel_failed", LocalDateTime.now().minusMinutes(1));
        Path dir = spool.jobDir(USER_ID, TASK_ID, job.getJobId());
        Files.createDirectories(dir.getParent());
        Files.writeString(dir, "not-a-directory");
        when(mapper.selectSpoolCleanupCandidates(any(), anyInt())).thenReturn(List.of(job));

        assertEquals(0, service.cleanupExpiredSpools());
        assertTrue(Files.exists(dir), "非目录路径不得删除");
        verify(mapper, never()).clearSpoolRef(anyString(), anyString());
    }

    @Test
    @DisplayName("清理开关关闭：不查库、不删文件")
    void cleanup_disabled_noQuery() {
        properties.getOutput().setCleanupEnabled(false);

        assertEquals(0, service.cleanupExpiredSpools());
        verifyNoInteractions(mapper);
    }

    private HarnessJob terminalJob(String state, LocalDateTime retention) {
        HarnessJob job = new HarnessJob();
        job.setJobId(UUID.randomUUID().toString());
        job.setTaskId(TASK_ID);
        job.setUserId(USER_ID);
        job.setRunId("run-cleanup");
        job.setTool("shell_exec");
        job.setState(state);
        job.setSpoolRef(HarnessSpool.canonicalRef(USER_ID, TASK_ID, job.getJobId()));
        job.setOutputRetentionUntil(retention);
        job.setCreatedAt(LocalDateTime.now().minusHours(2));
        return job;
    }

    private Path writeMarker(HarnessJob job) throws IOException {
        Path dir = spool.jobDir(USER_ID, TASK_ID, job.getJobId());
        Files.createDirectories(dir);
        Files.writeString(dir.resolve("stdout.log"), "keep");
        return dir;
    }
}