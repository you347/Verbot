package com.verbot.harness.service;

import com.verbot.harness.config.HarnessProperties;
import com.verbot.harness.dto.JobOutputData;
import com.verbot.harness.entity.HarnessJob;

import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.mockito.junit.jupiter.MockitoSettings;
import org.mockito.quality.Strictness;
import org.springframework.http.HttpStatus;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDateTime;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.when;

/**
 * 输出游标单元测试（H3A-J · §3.2/§3.7）：UTF-8 边界、max_bytes、410、空 chunk、eof。
 *
 * <p>真实文件写在本测试的临时 spool 根（{@code @TempDir}），Job 归属校验用 mock 隔离；
 * 不接触仓库 {@code .run/harness-spool}，避免污染真实 spool。</p>
 */
@ExtendWith(MockitoExtension.class)
@MockitoSettings(strictness = Strictness.LENIENT)
class HarnessJobOutputServiceTest {

    private static final long USER_ID = 1L;

    private static final long TASK_ID = 2L;

    private static final String JOB_ID = "6f0b7c9e-2a41-4d0b-9d3b-1b7a2c4e5f60";

    @TempDir
    Path tempDir;

    @Mock
    private HarnessJobService jobService;

    private HarnessSpool spool;

    private HarnessJobOutputService service;

    @BeforeEach
    void setUp() {
        spool = new HarnessSpool(tempDir.toString());
        spool.initialize();
        HarnessProperties properties = new HarnessProperties();
        properties.getOutput().setMaxApiBytes(65536);
        service = new HarnessJobOutputService(jobService, spool, properties);
    }

    @Test
    @DisplayName("非终态缺文件：空 chunk、eof=false、total_bytes=0（执行方尚未创建）")
    void missingFile_nonTerminal_emptyChunk() {
        stubJob("running", LocalDateTime.now().plusHours(1), "1/2/" + JOB_ID);
        JobOutputData data = service.read(USER_ID, JOB_ID, "stdout", 0L, 1024);
        assertEquals("", data.chunk());
        assertFalse(data.eof());
        assertEquals(0L, data.totalBytes());
        assertEquals(0L, data.nextCursor());
    }

    @Test
    @DisplayName("终态缺文件但保留期未过：空 chunk、eof=true（不误报 410）")
    void missingFile_terminalWithinRetention_emptyChunk() {
        stubJob("succeeded", LocalDateTime.now().plusHours(1), "1/2/" + JOB_ID);
        JobOutputData data = service.read(USER_ID, JOB_ID, "stdout", 0L, 1024);
        assertEquals("", data.chunk());
        assertTrue(data.eof());
        assertEquals(0L, data.totalBytes());
    }

    @Test
    @DisplayName("终态且保留期已过 → 410 OUTPUT_EXPIRED")
    void missingFile_retentionPassed_410() {
        stubJob("succeeded", LocalDateTime.now().minusMinutes(1), "1/2/" + JOB_ID);
        HarnessJobException ex = assertThrows(HarnessJobException.class,
                () -> service.read(USER_ID, JOB_ID, "stdout", 0L, 1024));
        assertEquals(HttpStatus.GONE, ex.getStatus());
        assertEquals("OUTPUT_EXPIRED", ex.getReasonCode());
    }

    @Test
    @DisplayName("终态且 spool_ref 为空 → 410（无输出可读）")
    void missingFile_blankSpoolRef_410() {
        stubJob("cancelled", null, "");
        HarnessJobException ex = assertThrows(HarnessJobException.class,
                () -> service.read(USER_ID, JOB_ID, "stdout", 0L, 1024));
        assertEquals("OUTPUT_EXPIRED", ex.getReasonCode());
    }

    @Test
    @DisplayName("终态且 spool_ref 为空 → 410（即使磁盘仍有残留文件也不可读）")
    void existingFile_blankSpoolRef_410() throws IOException {
        stubJob("succeeded", LocalDateTime.now().plusHours(1), "");
        writeStdout("stale");

        HarnessJobException ex = assertThrows(HarnessJobException.class,
                () -> service.read(USER_ID, JOB_ID, "stdout", 0L, 1024));
        assertEquals(HttpStatus.GONE, ex.getStatus());
        assertEquals("OUTPUT_EXPIRED", ex.getReasonCode());
    }

    @Test
    @DisplayName("UTF-8 边界：max_bytes=4 不切断「中」（3 字节），next_cursor=3")
    void chineseBoundary() throws IOException {
        stubJob("running", null, "1/2/" + JOB_ID);
        writeStdout("中文abc");

        JobOutputData first = service.read(USER_ID, JOB_ID, "stdout", 0L, 4);
        assertEquals("中", first.chunk());
        assertEquals(3L, first.nextCursor());
        assertEquals(9L, first.totalBytes());
        assertFalse(first.eof());

        JobOutputData second = service.read(USER_ID, JOB_ID, "stdout", 3L, 4);
        assertEquals("文a", second.chunk());
        assertEquals(7L, second.nextCursor());
        assertFalse(second.eof());

        writeStdout("中文abc");
        JobOutputData third = service.read(USER_ID, JOB_ID, "stdout", 7L, 4);
        assertEquals("bc", third.chunk());
        assertEquals(9L, third.nextCursor());
        assertFalse(third.eof(), "Job 非终态时即使读到末尾也不能 eof");
    }

    @Test
    @DisplayName("emoji（4 字节）：max_bytes=2 时为防卡死返回完整字符（next_cursor=4）")
    void emojiBoundary_progressGuaranteed() throws IOException {
        stubJob("running", null, "1/2/" + JOB_ID);
        writeStdout("🙂x");

        JobOutputData data = service.read(USER_ID, JOB_ID, "stdout", 0L, 2);
        assertEquals("🙂", data.chunk());
        assertEquals(4L, data.nextCursor());
        assertEquals(5L, data.totalBytes());
    }

    @Test
    @DisplayName("终态读完 → eof=true；running 读完 → eof=false")
    void eofOnlyWhenTerminal() throws IOException {
        writeStdout("abc");
        stubJob("running", null, "1/2/" + JOB_ID);
        assertFalse(service.read(USER_ID, JOB_ID, "stdout", 0L, 1024).eof());

        stubJob("succeeded", LocalDateTime.now().plusHours(1), "1/2/" + JOB_ID);
        JobOutputData terminal = service.read(USER_ID, JOB_ID, "stdout", 0L, 1024);
        assertEquals("abc", terminal.chunk());
        assertTrue(terminal.eof());
    }

    @Test
    @DisplayName("cursor 超过 EOF：空 chunk，next_cursor 钳到文件末尾")
    void cursorBeyondEof_emptyChunk() throws IOException {
        writeStdout("abc");
        stubJob("succeeded", LocalDateTime.now().plusHours(1), "1/2/" + JOB_ID);
        JobOutputData data = service.read(USER_ID, JOB_ID, "stdout", 99L, 1024);
        assertEquals("", data.chunk());
        assertEquals(3L, data.nextCursor());
        assertTrue(data.eof());
    }

    @Test
    @DisplayName("max_bytes 越界（0/65537）→ 400；非法 stream → 400")
    void invalidArguments_400() {
        stubJob("running", null, "1/2/" + JOB_ID);
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(HarnessJobException.class,
                () -> service.read(USER_ID, JOB_ID, "stdout", 0L, 0)).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(HarnessJobException.class,
                () -> service.read(USER_ID, JOB_ID, "stdout", 0L, 65537)).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(HarnessJobException.class,
                () -> service.read(USER_ID, JOB_ID, "stderr2", 0L, 16)).getStatus());
        assertEquals(HttpStatus.BAD_REQUEST, assertThrows(HarnessJobException.class,
                () -> service.read(USER_ID, JOB_ID, "stdout", -1L, 16)).getStatus());
    }

    @Test
    @DisplayName("adjustToUtf8Boundary：ASCII/完整中文/截断中文")
    void adjustBoundaryCases() {
        byte[] ascii = "abc".getBytes(StandardCharsets.UTF_8);
        assertEquals(3, HarnessJobOutputService.adjustToUtf8Boundary(ascii, 3));

        byte[] chinese = "中".getBytes(StandardCharsets.UTF_8);
        assertEquals(3, HarnessJobOutputService.adjustToUtf8Boundary(chinese, 3));

        byte[] cut = new byte[]{chinese[0], chinese[1]};
        assertEquals(0, HarnessJobOutputService.adjustToUtf8Boundary(cut, 2));

        byte[] mixed = new byte[]{'a', chinese[0], chinese[1]};
        assertEquals(1, HarnessJobOutputService.adjustToUtf8Boundary(mixed, 3));
    }

    // ------------------------------------------------------------------

    private void stubJob(String state, LocalDateTime retention, String spoolRef) {
        HarnessJob job = new HarnessJob();
        job.setJobId(JOB_ID);
        job.setUserId(USER_ID);
        job.setTaskId(TASK_ID);
        job.setState(state);
        job.setSpoolRef(spoolRef);
        job.setTruncated(Boolean.FALSE);
        job.setOutputRetentionUntil(retention);
        when(jobService.requireOwned(USER_ID, JOB_ID)).thenReturn(job);
    }

    private void writeStdout(String content) throws IOException {
        Path file = spool.streamFile(USER_ID, TASK_ID, JOB_ID, "stdout");
        Files.createDirectories(file.getParent());
        Files.write(file, content.getBytes(StandardCharsets.UTF_8));
    }
}