package com.verbot.harness.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.harness.config.HarnessProperties;
import com.verbot.harness.dto.JobOutputData;
import com.verbot.harness.entity.HarnessJob;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;

import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalDateTime;

/**
 * 公共输出游标（H3A-J · R-Batch3A-规划 §3.2「输出游标」/ §3.7 spool 布局）。
 *
 * <p><b>路径</b>：只按 {@code {spool_root}/{user_id}/{task_id}/{job_id}/{stream}.log} 构造，
 * 不接受调用方传入路径；归属与任务软删在 {@link HarnessJobService#requireOwned} 统一校验。</p>
 *
 * <p><b>UTF-8 边界</b>：按字节偏移读取，若 {@code max_bytes} 恰好切断多字节字符，结束偏移
 * 回退到最近的字符边界（最多回退 3 字节，即 UTF-8 最大尾随长度）；若单字符本身大于
 * {@code max_bytes}（如 max=1 + emoji），为防客户端游标卡死，返回该完整字符（唯一允许
 * 超过 max_bytes 的情形，仍 ≤4 字节）。</p>
 *
 * <p><b>eof/410</b>：{@code eof=true} 仅当 Job 终态且 {@code next_cursor >= total_bytes}；
 * 文件缺失且（{@code output_retention_until} 已过 或 {@code spool_ref} 为空）→ 410
 * {@code OUTPUT_EXPIRED}；非终态缺文件返回空 chunk（执行方可能尚未创建文件）。</p>
 */
@Service
public class HarnessJobOutputService {

    private static final Logger log = LoggerFactory.getLogger(HarnessJobOutputService.class);

    /** 契约硬上限：单次输出 ≤65536 字节（max_bytes 1..65536）。 */
    private static final int MAX_API_BYTES = 65536;

    private final HarnessJobService jobService;

    private final HarnessSpool spool;

    private final HarnessProperties properties;

    public HarnessJobOutputService(HarnessJobService jobService, HarnessSpool spool,
                                   HarnessProperties properties) {
        this.jobService = jobService;
        this.spool = spool;
        this.properties = properties;
    }

    /**
     * 读取一段输出。
     *
     * @param userId   当前登录用户（归属校验）
     * @param jobId    Job ID
     * @param stream   stdout/stderr；缺省 stdout
     * @param cursor   字节偏移（≥0）
     * @param maxBytes 单次上限（1..65536，缺省 65536）
     */
    public JobOutputData read(long userId, String jobId, String stream, Long cursor, Integer maxBytes) {
        String normalizedStream = stream == null || stream.isBlank()
                ? HarnessSpool.STREAM_STDOUT : stream.trim();
        if (!HarnessSpool.isValidStream(normalizedStream)) {
            throw HarnessJobException.badRequest("stream 只允许 stdout|stderr");
        }
        long start = cursor == null ? 0L : cursor;
        if (start < 0) {
            throw HarnessJobException.badRequest("cursor 必须 ≥ 0");
        }
        int limit = maxBytes == null ? defaultMaxBytes() : maxBytes;
        if (limit < 1 || limit > MAX_API_BYTES) {
            throw HarnessJobException.badRequest("max_bytes 必须在 1.." + MAX_API_BYTES + " 之间");
        }
        HarnessJob job = jobService.requireOwned(userId, jobId);
        boolean terminal = HarnessJobState.isTerminal(job.getState());
        boolean truncated = Boolean.TRUE.equals(job.getTruncated());
        // H3B-J：终态且 spool_ref 为空 = 输出已被清理（或从未产生），统一 410，
        // 即使磁盘上仍有残留文件也不再对外可读。
        if (terminal && !hasSpoolRef(job)) {
            throw HarnessJobException.outputExpired();
        }
        if (!spool.isReady()) {
            throw HarnessJobException.unavailable("HARNESS_SPOOL_UNAVAILABLE", "spool 不可用");
        }
        Path file = spool.streamFile(job.getUserId(), job.getTaskId(), job.getJobId(),
                normalizedStream);
        if (!Files.isRegularFile(file)) {
            if (terminal && outputExpired(job, LocalDateTime.now())) {
                throw HarnessJobException.outputExpired();
            }
            // 非终态：执行方可能尚未创建文件/尚未 flush；返回空 chunk，客户端按 cursor 轮询
            return new JobOutputData(job.getJobId(), normalizedStream, "", start, terminal,
                    truncated, 0L);
        }
        long total;
        try {
            total = Files.size(file);
        } catch (IOException e) {
            log.warn("读取 spool 文件大小失败：job_id={} stream={}", job.getJobId(), normalizedStream, e);
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "输出读取失败");
        }
        if (start > total) {
            // 文件被截断/轮转：游标钳到文件末尾（不报错，客户端重新对齐）
            start = total;
        }
        long longStart = start;
        int want = (int) Math.min((long) limit, total - longStart);
        if (want <= 0) {
            return new JobOutputData(job.getJobId(), normalizedStream, "", longStart,
                    terminal, truncated, total);
        }
        byte[] bytes;
        try {
            bytes = readBytes(file, longStart, want);
        } catch (IOException e) {
            log.warn("读取 spool 文件失败：job_id={} stream={}", job.getJobId(), normalizedStream, e);
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "输出读取失败");
        }
        int keep = bytes.length;
        boolean fileContinues = longStart + keep < total;
        if (fileContinues && keep > 0) {
            keep = adjustToUtf8Boundary(bytes, keep);
            if (keep <= 0) {
                // 该字符大于 max_bytes：返回一个完整字符保证游标前进（≤4 字节）
                int need = utf8CharLength(bytes[0] & 0xFF);
                int take = (int) Math.min((long) need, total - longStart);
                bytes = readBytesQuietly(file, longStart, take);
                keep = bytes.length;
            }
        }
        String chunk = new String(bytes, 0, keep, StandardCharsets.UTF_8);
        long next = longStart + keep;
        boolean eof = terminal && next >= total;
        return new JobOutputData(job.getJobId(), normalizedStream, chunk, next, eof, truncated, total);
    }

    /** 终态且（保留期已过 或 spool_ref 为空）→ 不可读（410）。 */
    private static boolean outputExpired(HarnessJob job, LocalDateTime now) {
        LocalDateTime retention = job.getOutputRetentionUntil();
        boolean retentionPassed = retention != null && now.isAfter(retention);
        return retentionPassed || !hasSpoolRef(job);
    }

    private static boolean hasSpoolRef(HarnessJob job) {
        return job.getSpoolRef() != null && !job.getSpoolRef().isBlank();
    }

    /** 结束偏移回退到 UTF-8 字符边界，返回可安全解码的字节数。 */
    static int adjustToUtf8Boundary(byte[] bytes, int length) {
        int end = length;
        // 1) 尾随 continuation 字节（10xxxxxx）回退到其 lead 字节之后
        while (end > 0 && (bytes[end - 1] & 0xC0) == 0x80) {
            end--;
        }
        if (end == 0) {
            return 0;
        }
        int lead = bytes[end - 1] & 0xFF;
        int need = utf8CharLength(lead);
        if (end - 1 + need <= length) {
            // 最后一个字符完整：保留从 0 到该字符末尾（可能丢弃其后的不完整尾部）
            return end - 1 + need;
        }
        // 2) 最后一个字符被切断：丢掉其 lead 字节
        return end - 1;
    }

    /** UTF-8 首字节 → 该字符总字节数（非法首字节按 1 处理，避免死循环）。 */
    static int utf8CharLength(int lead) {
        if ((lead & 0x80) == 0) {
            return 1;
        }
        if ((lead & 0xE0) == 0xC0) {
            return 2;
        }
        if ((lead & 0xF0) == 0xE0) {
            return 3;
        }
        if ((lead & 0xF8) == 0xF0) {
            return 4;
        }
        return 1;
    }

    private int defaultMaxBytes() {
        int configured = properties.getOutput().getMaxApiBytes();
        if (configured <= 0) {
            return MAX_API_BYTES;
        }
        return Math.min(MAX_API_BYTES, configured);
    }

    private static byte[] readBytes(Path file, long offset, int length) throws IOException {
        byte[] buffer = new byte[length];
        try (RandomAccessFile raf = new RandomAccessFile(file.toFile(), "r")) {
            raf.seek(offset);
            int read = 0;
            while (read < length) {
                int n = raf.read(buffer, read, length - read);
                if (n < 0) {
                    break;
                }
                read += n;
            }
            if (read == length) {
                return buffer;
            }
            byte[] shorter = new byte[read];
            System.arraycopy(buffer, 0, shorter, 0, read);
            return shorter;
        }
    }

    private static byte[] readBytesQuietly(Path file, long offset, int length) {
        try {
            return readBytes(file, offset, length);
        } catch (IOException e) {
            return new byte[0];
        }
    }
}