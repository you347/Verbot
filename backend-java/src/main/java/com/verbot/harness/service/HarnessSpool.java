package com.verbot.harness.service;

import jakarta.annotation.PostConstruct;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.regex.Pattern;

/**
 * 共享 spool 根解析与路径构造（H3A-J · R-Batch3A-规划 §3.7 / A1 / A2）。
 *
 * <p><b>路径只由数字 + UUID 构造</b>：{@code {root}/{user_id}/{task_id}/{job_id}/{stream}.log}。
 * {@code user_id/task_id} 必须是正整数、{@code job_id} 必须是 UUID 形态；任何不满足的输入
 * 直接 404（Job 数据来自 DB，不会出现非法 ID，属防御）。<b>禁止 {@code ..}</b>：不使用
 * 调用方传入的任意路径，{@code spool_ref} 只做等值校验，不参与路径拼接。</p>
 *
 * <p><b>fail-closed</b>：启动时创建并探测根目录；不可创建/不可写时 {@link #isReady()} 为 false，
 * 创建 Job 返回 503（不静默降级为「无输出」）。启动日志打印 resolved 绝对路径（仅供运维核对
 * Java/Python 是否指向同一目录；不进入任何用户可见响应）。</p>
 */
@Component
public class HarnessSpool {

    private static final Logger log = LoggerFactory.getLogger(HarnessSpool.class);

    /** Job ID 必须是 UUID（36 字符，8-4-4-4-12，十六进制）。 */
    private static final Pattern UUID_PATTERN = Pattern.compile(
            "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$");

    public static final String STREAM_STDOUT = "stdout";

    public static final String STREAM_STDERR = "stderr";

    private final Path root;

    private volatile boolean ready;

    private volatile String unavailableReason = "spool 尚未初始化";

    public HarnessSpool(@Value("${verbot.harness.output.spool-dir:../.run/harness-spool}") String spoolDir) {
        this.root = Paths.get(spoolDir == null || spoolDir.isBlank()
                ? "../.run/harness-spool" : spoolDir).toAbsolutePath().normalize();
    }

    /**
     * 创建/探测 spool 根。失败不抛异常（应用仍可启动：Job 创建会 503，其它功能不受影响）。
     */
    @PostConstruct
    public void initialize() {
        try {
            Files.createDirectories(root);
            Path probe = Files.createTempFile(root, ".spool-probe-", ".tmp");
            Files.deleteIfExists(probe);
            ready = Files.isDirectory(root) && Files.isWritable(root);
            unavailableReason = ready ? "" : "spool 根不可写";
        } catch (IOException | RuntimeException e) {
            ready = false;
            unavailableReason = e.getClass().getSimpleName() + ": " + e.getMessage();
        }
        if (ready) {
            log.info("Harness spool 根已解析（Java/Python 必须一致）：{}", root);
        } else {
            log.error("Harness spool 根不可用（创建 Job 将 503）：{}；原因：{}", root, unavailableReason);
        }
    }

    public boolean isReady() {
        return ready;
    }

    public String unavailableReason() {
        return unavailableReason;
    }

    /** resolved 绝对路径（仅日志/诊断；不得返回给用户）。 */
    public Path root() {
        return root;
    }

    public static boolean isValidStream(String stream) {
        return STREAM_STDOUT.equals(stream) || STREAM_STDERR.equals(stream);
    }

    public static boolean isValidJobId(String jobId) {
        return jobId != null && UUID_PATTERN.matcher(jobId).matches();
    }

    /**
     * 输出文件路径：{@code {root}/{user_id}/{task_id}/{job_id}/{stream}.log}。
     *
     * @throws HarnessJobException 非法 stream / 非正数字 id / 非 UUID job_id → 404（不探测存在性）
     */
    public Path streamFile(long userId, long taskId, String jobId, String stream) {
        if (!isValidStream(stream)) {
            throw HarnessJobException.notFound();
        }
        if (userId <= 0 || taskId <= 0 || !isValidJobId(jobId)) {
            throw HarnessJobException.notFound();
        }
        return jobDir(userId, taskId, jobId).resolve(stream + ".log");
    }

    /** Job 目录（含 meta.json 等由 Python 写入）。 */
    public Path jobDir(long userId, long taskId, String jobId) {
        if (userId <= 0 || taskId <= 0 || !isValidJobId(jobId)) {
            throw HarnessJobException.notFound();
        }
        return root.resolve(Long.toString(userId))
                .resolve(Long.toString(taskId))
                .resolve(jobId);
    }

    /** 标准 spool 相对引用：{@code {user_id}/{task_id}/{job_id}}（写入 harness_jobs.spool_ref）。 */
    public static String canonicalRef(long userId, long taskId, String jobId) {
        return userId + "/" + taskId + "/" + jobId;
    }

    /** 只接受标准形态（允许末尾 {@code /}）；其它一律拒绝，杜绝任意路径注入。 */
    public static boolean isCanonicalRef(String ref, long userId, long taskId, String jobId) {
        if (ref == null) {
            return false;
        }
        String normalized = ref.endsWith("/") ? ref.substring(0, ref.length() - 1) : ref;
        return canonicalRef(userId, taskId, jobId).equals(normalized);
    }
}