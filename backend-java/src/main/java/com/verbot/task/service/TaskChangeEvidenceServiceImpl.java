package com.verbot.task.service;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import com.verbot.agent.client.PythonInternalClient;
import com.verbot.agent.client.dto.PythonSnapshotCheckpoint;
import com.verbot.agent.client.dto.PythonSnapshotCounts;
import com.verbot.agent.client.dto.PythonSnapshotFile;
import com.verbot.agent.client.dto.PythonTaskSnapshotData;
import com.verbot.agent.client.dto.PythonTaskSnapshotsData;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.dto.response.ChangeCheckpointData;
import com.verbot.task.dto.response.ChangeCountsData;
import com.verbot.task.dto.response.ChangeFileData;
import com.verbot.task.dto.response.TaskChangeSetData;
import com.verbot.task.dto.response.TaskChangesSummaryData;
import com.verbot.task.dto.response.TouchedFileData;
import com.verbot.task.entity.Task;
import com.verbot.task.entity.TaskStep;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.mapper.TaskStepMapper;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Service;
import org.springframework.util.StringUtils;

import tools.jackson.databind.ObjectMapper;

import java.nio.file.InvalidPathException;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;

/**
 * 任务变更证据实现（Wave 2，只读）。
 *
 * <p>口径（契约 {@code java-api.yaml} 七·补充）：</p>
 * <ul>
 *   <li>优先 Python AG-4 快照 checkpoint：{@code source=snapshot}、{@code diff_available=true}；</li>
 *   <li>快照不可用（AG-4 未启用 / 无 checkpoint）时降级查 {@code task_steps} 写工具触碰文件：
 *       {@code source=steps}、{@code diff_available=false}，不伪造 Diff；</li>
 *   <li>都没有：{@code source=none}、{@code available=false}；</li>
 *   <li>Python 快照服务不可达 / 5xx：{@link com.verbot.common.exception.ServiceUnavailableException}
 *       （对外 503 + 50001），不伪装成「没有变更」。</li>
 * </ul>
 *
 * <p>owner-only：任务不存在 / 越权 / 已软删一律 404（40401，不枚举）。</p>
 */
@Service
public class TaskChangeEvidenceServiceImpl implements TaskChangeEvidenceService {

    private static final Logger log = LoggerFactory.getLogger(TaskChangeEvidenceServiceImpl.class);

    /** 视为“写文件”的原子工具；只有这些步骤会进入触碰文件降级证据。 */
    private static final Set<String> WRITE_TOOLS = Set.of("file_write", "file_edit", "apply_patch");

    private static final int DEFAULT_LIMIT = 20;

    private static final int MAX_LIMIT = 50;

    private static final int DEFAULT_CONTEXT_LINES = 3;

    private static final int MAX_CONTEXT_LINES = 10;

    private static final int DEFAULT_MAX_CHARS = 200_000;

    private static final int MAX_MAX_CHARS = 500_000;

    private static final int MAX_PATH_LENGTH = 1000;

    private static final String SOURCE_SNAPSHOT = "snapshot";

    private static final String SOURCE_STEPS = "steps";

    private static final String SOURCE_NONE = "none";

    private static final String REASON_SNAPSHOT_DISABLED = "snapshot_disabled";

    private static final String REASON_NO_CHECKPOINT = "no_checkpoint";

    private static final String REASON_NO_WRITE_STEPS = "no_write_steps";

    private static final Pattern CHECKPOINT_ID_PATTERN =
            Pattern.compile("^cp_[0-9A-Za-z_-]{8,64}$");

    private static final Pattern DRIVE_PATH_PATTERN = Pattern.compile("^[A-Za-z]:/.*");

    private static final boolean WINDOWS =
            System.getProperty("os.name", "").toLowerCase(Locale.ROOT).contains("win");

    private final TaskMapper taskMapper;

    private final TaskStepMapper taskStepMapper;

    private final PythonInternalClient pythonInternalClient;

    private final ObjectMapper objectMapper;

    public TaskChangeEvidenceServiceImpl(TaskMapper taskMapper,
                                         TaskStepMapper taskStepMapper,
                                         PythonInternalClient pythonInternalClient,
                                         ObjectMapper objectMapper) {
        this.taskMapper = taskMapper;
        this.taskStepMapper = taskStepMapper;
        this.pythonInternalClient = pythonInternalClient;
        this.objectMapper = objectMapper;
    }

    @Override
    public TaskChangesSummaryData listChanges(long taskId, Integer limit, String runId) {
        return listChanges(requireLoginUserId(), taskId, limit, runId);
    }

    @Override
    public TaskChangeSetData getChangeSet(long taskId, String checkpointId, String path,
                                          Integer contextLines, Integer maxChars) {
        return getChangeSet(requireLoginUserId(), taskId, checkpointId, path, contextLines, maxChars);
    }

    /** 包级可见：单测直接传 userId，避免依赖 Sa-Token 线程上下文。 */
    TaskChangesSummaryData listChanges(long userId, long taskId, Integer limit, String runId) {
        requirePositiveTaskId(taskId);
        int resolvedLimit = resolveInt(limit, DEFAULT_LIMIT, 1, MAX_LIMIT, "limit");
        String normalizedRunId = normalizeRunId(runId);

        Task task = findOwnedTask(userId, taskId);

        PythonTaskSnapshotsData snapshots = null;
        String workspacePath = task.getWorkspacePath();
        if (StringUtils.hasText(workspacePath)) {
            try {
                snapshots = pythonInternalClient.listTaskSnapshots(taskId, workspacePath, resolvedLimit);
            } catch (BusinessException e) {
                // Python 4xx（任务目录不存在/workspace 不一致）：快照不可用，降级到 steps。
                log.warn("Python 快照列表不可用（{}），降级 task_steps 证据：task_id={}",
                        e.getMessage(), taskId);
                snapshots = null;
            }
        }

        if (snapshots != null && snapshots.isAvailable()) {
            List<ChangeCheckpointData> checkpoints =
                    mapCheckpoints(snapshots.getCheckpoints(), normalizedRunId);
            TaskChangesSummaryData summary = baseSummary(taskId);
            summary.setSnapshotEnabled(snapshots.isSnapshotEnabled());
            summary.setSource(SOURCE_SNAPSHOT);
            summary.setCheckpoints(checkpoints);
            summary.setTouchedFiles(List.of());
            summary.setTruncated(snapshots.isTruncated());
            boolean available = !checkpoints.isEmpty();
            summary.setAvailable(available);
            summary.setDiffAvailable(available);
            summary.setReasonCode(available ? null : REASON_NO_CHECKPOINT);
            return summary;
        }

        return degradeToSteps(task, snapshots);
    }

    TaskChangeSetData getChangeSet(long userId, long taskId, String checkpointId, String path,
                                   Integer contextLines, Integer maxChars) {
        requirePositiveTaskId(taskId);
        String normalizedCheckpointId = normalizeCheckpointId(checkpointId);
        String normalizedPath = normalizeRelativePath(path);
        int resolvedContextLines = resolveInt(contextLines, DEFAULT_CONTEXT_LINES,
                0, MAX_CONTEXT_LINES, "context_lines");
        int resolvedMaxChars = resolveInt(maxChars, DEFAULT_MAX_CHARS,
                1, MAX_MAX_CHARS, "max_chars");

        Task task = findOwnedTask(userId, taskId);
        String workspacePath = task.getWorkspacePath();
        if (!StringUtils.hasText(workspacePath)) {
            // 无工作区即不存在可读 checkpoint：按资源不存在处理（不枚举内部原因）。
            throw new BusinessException(ResultCode.NOT_FOUND);
        }

        PythonTaskSnapshotData snapshot = pythonInternalClient.getTaskSnapshot(
                taskId, normalizedCheckpointId, workspacePath, normalizedPath,
                resolvedContextLines, resolvedMaxChars);
        return mapChangeSet(taskId, normalizedCheckpointId, snapshot);
    }

    // ---------------------------------------------------------------------
    // 降级：task_steps 写工具触碰文件
    // ---------------------------------------------------------------------

    private TaskChangesSummaryData degradeToSteps(Task task, PythonTaskSnapshotsData snapshots) {
        String reason = resolveReasonCode(snapshots);
        boolean snapshotEnabled = snapshots != null && snapshots.isSnapshotEnabled();
        List<TouchedFileData> touchedFiles = loadTouchedFiles(task);

        TaskChangesSummaryData summary = baseSummary(task.getId());
        summary.setSnapshotEnabled(snapshotEnabled);
        summary.setCheckpoints(List.of());
        summary.setTouchedFiles(touchedFiles);
        summary.setTruncated(false);
        if (!touchedFiles.isEmpty()) {
            summary.setSource(SOURCE_STEPS);
            summary.setAvailable(true);
            summary.setDiffAvailable(false);
            summary.setReasonCode(reason);
        } else {
            summary.setSource(SOURCE_NONE);
            summary.setAvailable(false);
            summary.setDiffAvailable(false);
            // snapshot_disabled 比 no_write_steps 更能解释「为什么没有快照」，保留它。
            summary.setReasonCode(REASON_SNAPSHOT_DISABLED.equals(reason)
                    ? REASON_SNAPSHOT_DISABLED : REASON_NO_WRITE_STEPS);
        }
        return summary;
    }

    private List<TouchedFileData> loadTouchedFiles(Task task) {
        List<TaskStep> steps = taskStepMapper.selectList(Wrappers.<TaskStep>query()
                .eq("task_id", task.getId())
                .in("tool_used", WRITE_TOOLS)
                .orderByAsc("step_order")
                .orderByAsc("id"));
        if (steps == null || steps.isEmpty()) {
            return List.of();
        }
        String workspacePath = task.getWorkspacePath();
        // 同一文件被多次触碰时只保留首次（step_order 最小）证据，路径去重。
        Map<String, TouchedFileData> byPath = new LinkedHashMap<>();
        for (TaskStep step : steps) {
            String relative = relativizeToWorkspace(extractPath(step.getInputParams()), workspacePath);
            if (relative == null) {
                continue;
            }
            byPath.putIfAbsent(relative, toTouchedFile(relative, step));
        }
        return List.copyOf(byPath.values());
    }

    private String extractPath(String inputParamsJson) {
        if (!StringUtils.hasText(inputParamsJson)) {
            return null;
        }
        try {
            Map<?, ?> params = objectMapper.readValue(inputParamsJson, Map.class);
            Object value = params == null ? null : params.get("path");
            return value instanceof String text ? text : null;
        } catch (RuntimeException e) {
            log.warn("task_steps.input_params 解析失败，跳过该步骤的触碰文件");
            return null;
        }
    }

    private static TouchedFileData toTouchedFile(String relativePath, TaskStep step) {
        TouchedFileData data = new TouchedFileData();
        data.setPath(relativePath);
        data.setTool(step.getToolUsed());
        data.setStepOrder(step.getStepOrder());
        data.setStatus(step.getStatus());
        data.setEvidence("step");
        return data;
    }

    /**
     * 把步骤入参里的路径规范化为「相对工作区、POSIX 风格」。
     *
     * <p>支持 {@code /workspace/...} 沙箱别名与绝对路径；越界（工作区之外、含 {@code ..}
     * 逃逸、{@code ~}、UNC）一律返回 {@code null} 被过滤，不泄露宿主路径。</p>
     */
    static String relativizeToWorkspace(String raw, String workspacePath) {
        if (!StringUtils.hasText(raw)) {
            return null;
        }
        String normalized = raw.trim().replace('\\', '/');
        if (normalized.isEmpty() || normalized.startsWith("~")
                || normalized.startsWith("//")) {
            return null;
        }
        // Windows 盘符路径按文本比较：Java 可能跑在 Linux 容器里，而 task_steps
        // 里的路径来自 Windows 宿主；Path/Paths 在 Linux 上无法正确 relativize C:\…。
        if (DRIVE_PATH_PATTERN.matcher(normalized).matches()) {
            String workspacePosix = workspacePath == null
                    ? "" : workspacePath.trim().replace('\\', '/');
            while (workspacePosix.endsWith("/")) {
                workspacePosix = workspacePosix.substring(0, workspacePosix.length() - 1);
            }
            if (!DRIVE_PATH_PATTERN.matcher(workspacePosix).matches()) {
                return null;
            }
            if (normalized.equalsIgnoreCase(workspacePosix)) {
                return null;
            }
            if (normalized.length() > workspacePosix.length()
                    && normalized.regionMatches(true, 0, workspacePosix, 0, workspacePosix.length())
                    && normalized.charAt(workspacePosix.length()) == '/') {
                return toPosix(Paths.get(normalized.substring(workspacePosix.length() + 1)));
            }
            return null;
        }
        Path workspace = parseWorkspace(workspacePath);
        if (normalized.equals("/workspace") || normalized.startsWith("/workspace/")) {
            if (workspace == null) {
                return null;
            }
            normalized = toPosix(workspace) + normalized.substring("/workspace".length());
        } else if (normalized.startsWith("/") && WINDOWS) {
            // Windows 上 "/output/x" 是「当前盘根相对」路径，Paths 不视为绝对；先补盘符再看越界。
            Path root = workspace == null ? null : workspace.getRoot();
            if (root == null) {
                return null;
            }
            normalized = root.toString().replace('\\', '/') + normalized.substring(1);
        }
        Path candidate;
        try {
            candidate = Paths.get(normalized);
        } catch (InvalidPathException e) {
            return null;
        }
        if (candidate.isAbsolute() || DRIVE_PATH_PATTERN.matcher(normalized).matches()) {
            if (workspace == null) {
                return null;
            }
            Path relative = relativize(candidate.normalize(), workspace);
            return relative == null ? null : toPosix(relative);
        }
        Path relative = candidate.normalize();
        if (relative.isAbsolute() || relative.startsWith("..")) {
            return null;
        }
        return toPosix(relative);
    }

    private static Path parseWorkspace(String workspacePath) {
        if (!StringUtils.hasText(workspacePath)) {
            return null;
        }
        try {
            return Paths.get(workspacePath.trim().replace('\\', '/')).toAbsolutePath().normalize();
        } catch (InvalidPathException e) {
            return null;
        }
    }

    /** 绝对路径 -> 工作区相对路径；不在工作区内返回 null（Windows 大小写不敏感）。 */
    private static Path relativize(Path absolute, Path workspace) {
        if (absolute.startsWith(workspace)) {
            return workspace.relativize(absolute);
        }
        if (!WINDOWS) {
            return null;
        }
        String absoluteText = absolute.toString().replace('\\', '/');
        String workspaceText = workspace.toString().replace('\\', '/');
        if (absoluteText.equalsIgnoreCase(workspaceText)) {
            return Paths.get("");
        }
        if (absoluteText.length() > workspaceText.length()
                && absoluteText.regionMatches(true, 0, workspaceText, 0, workspaceText.length())
                && absoluteText.charAt(workspaceText.length()) == '/') {
            try {
                return Paths.get(absoluteText.substring(workspaceText.length() + 1));
            } catch (InvalidPathException e) {
                return null;
            }
        }
        return null;
    }

    private static String toPosix(Path path) {
        String posix = path.toString().replace('\\', '/');
        while (posix.startsWith("./")) {
            posix = posix.substring(2);
        }
        if (posix.isEmpty() || ".".equals(posix)) {
            return null;
        }
        return posix;
    }

    private static String resolveReasonCode(PythonTaskSnapshotsData snapshots) {
        if (snapshots != null && StringUtils.hasText(snapshots.getReasonCode())) {
            return snapshots.getReasonCode();
        }
        return REASON_NO_CHECKPOINT;
    }

    // ---------------------------------------------------------------------
    // 映射
    // ---------------------------------------------------------------------

    private static TaskChangesSummaryData baseSummary(long taskId) {
        TaskChangesSummaryData summary = new TaskChangesSummaryData();
        summary.setTaskId(taskId);
        return summary;
    }

    private static List<ChangeCheckpointData> mapCheckpoints(List<PythonSnapshotCheckpoint> raw,
                                                             String runId) {
        if (raw == null || raw.isEmpty()) {
            return List.of();
        }
        List<ChangeCheckpointData> mapped = new ArrayList<>(raw.size());
        for (PythonSnapshotCheckpoint checkpoint : raw) {
            if (checkpoint == null) {
                continue;
            }
            ChangeCheckpointData data = new ChangeCheckpointData();
            data.setCheckpointId(checkpoint.getCheckpointId());
            data.setTurnId(checkpoint.getTurnId());
            // manifest 携带 run_id 时回填；缺失保持 null，不伪造；按 run 过滤时自然得到空列表。
            data.setRunId(checkpoint.getRunId());
            data.setCreatedAt(parseDateTime(checkpoint.getCreatedAt()));
            data.setStatus(checkpoint.getStatus());
            data.setFileCount(checkpoint.getFileCount());
            data.setChangeCounts(mapCounts(checkpoint.getChangeCounts()));
            data.setRevertedAt(parseDateTime(checkpoint.getRevertedAt()));
            data.setDiffAvailable(true);
            if (runId == null || runId.equalsIgnoreCase(data.getRunId())) {
                mapped.add(data);
            }
        }
        return mapped;
    }

    private static ChangeCountsData mapCounts(PythonSnapshotCounts counts) {
        if (counts == null) {
            return null;
        }
        ChangeCountsData data = new ChangeCountsData();
        data.setAdded(counts.getAdded());
        data.setModified(counts.getModified());
        data.setDeleted(counts.getDeleted());
        data.setUnchanged(counts.getUnchanged());
        return data;
    }

    private static TaskChangeSetData mapChangeSet(long taskId, String requestedCheckpointId,
                                                  PythonTaskSnapshotData snapshot) {
        TaskChangeSetData data = new TaskChangeSetData();
        data.setTaskId(taskId);
        data.setCheckpointId(StringUtils.hasText(snapshot.getCheckpointId())
                ? snapshot.getCheckpointId() : requestedCheckpointId);
        data.setTurnId(snapshot.getTurnId());
        data.setCreatedAt(parseDateTime(snapshot.getCreatedAt()));
        data.setFiles(mapFiles(snapshot.getFiles()));
        data.setDiff(snapshot.getDiff() == null ? "" : snapshot.getDiff());
        data.setTruncated(snapshot.isTruncated());
        return data;
    }

    private static List<ChangeFileData> mapFiles(List<PythonSnapshotFile> raw) {
        if (raw == null || raw.isEmpty()) {
            return List.of();
        }
        List<ChangeFileData> files = new ArrayList<>(raw.size());
        for (PythonSnapshotFile file : raw) {
            if (file == null) {
                continue;
            }
            ChangeFileData data = new ChangeFileData();
            data.setPath(file.getPath());
            data.setChangeType(file.getChangeType());
            data.setBinary(file.isBinary());
            data.setBeforeSize(file.getBeforeSize());
            data.setAfterSize(file.getAfterSize());
            data.setBeforeHash(file.getBeforeHash());
            data.setAfterHash(file.getAfterHash());
            data.setAdditions(file.getAdditions());
            data.setDeletions(file.getDeletions());
            data.setDiff(file.getDiff() == null ? "" : file.getDiff());
            data.setDiffTruncated(file.isDiffTruncated());
            files.add(data);
        }
        return List.copyOf(files);
    }

    // ---------------------------------------------------------------------
    // 校验与归属
    // ---------------------------------------------------------------------

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    private Task findOwnedTask(long userId, long taskId) {
        Task task = taskMapper.selectOne(Wrappers.<Task>query()
                .eq("id", taskId)
                .eq("user_id", userId)
                .eq("is_deleted", 0)
                .last("LIMIT 1"));
        if (task == null) {
            throw new BusinessException(ResultCode.NOT_FOUND);
        }
        return task;
    }

    private static void requirePositiveTaskId(long taskId) {
        if (taskId <= 0) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "task_id 必须为正整数");
        }
    }

    private static int resolveInt(Integer value, int defaultValue, int min, int max, String name) {
        if (value == null) {
            return defaultValue;
        }
        if (value < min || value > max) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    name + " 必须在 " + min + ".." + max + " 之间");
        }
        return value;
    }

    private static String normalizeRunId(String runId) {
        if (!StringUtils.hasText(runId)) {
            return null;
        }
        try {
            return UUID.fromString(runId.trim()).toString();
        } catch (IllegalArgumentException e) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "run_id 必须是合法 UUID");
        }
    }

    private static String normalizeCheckpointId(String checkpointId) {
        if (!StringUtils.hasText(checkpointId)
                || !CHECKPOINT_ID_PATTERN.matcher(checkpointId.trim()).matches()) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "checkpoint_id 非法（需 cp_ 前缀）");
        }
        return checkpointId.trim();
    }

    private static String normalizeRelativePath(String path) {
        if (!StringUtils.hasText(path)) {
            return null;
        }
        String trimmed = path.trim();
        if (trimmed.length() > MAX_PATH_LENGTH) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "path 长度不能超过 1000");
        }
        String posix = trimmed.replace('\\', '/');
        if (posix.startsWith("/") || posix.startsWith("~") || posix.startsWith("//")
                || DRIVE_PATH_PATTERN.matcher(posix).matches()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "path 必须是工作区相对路径");
        }
        try {
            Path candidate = Paths.get(posix).normalize();
            if (candidate.isAbsolute() || candidate.startsWith("..")) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "path 越界（不允许 .. 逃逸）");
            }
            String normalized = toPosix(candidate);
            if (normalized == null) {
                throw new BusinessException(ResultCode.PARAM_INVALID,
                        "path 必须是工作区内的具体文件路径");
            }
            return normalized;
        } catch (InvalidPathException e) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "path 非法");
        }
    }

    /** 快照时间容错解析：接受带时区（Z / +08:00）与本地 ISO 时间；失败置 null。 */
    static LocalDateTime parseDateTime(String raw) {
        if (!StringUtils.hasText(raw)) {
            return null;
        }
        String text = raw.trim();
        try {
            return OffsetDateTime.parse(text, DateTimeFormatter.ISO_OFFSET_DATE_TIME)
                    .toLocalDateTime();
        } catch (DateTimeParseException ignored) {
            // try next format
        }
        try {
            return LocalDateTime.parse(text, DateTimeFormatter.ISO_LOCAL_DATE_TIME);
        } catch (DateTimeParseException ignored) {
            // try next format
        }
        try {
            return Instant.parse(text).atZone(ZoneId.systemDefault()).toLocalDateTime();
        } catch (DateTimeParseException e) {
            log.warn("快照时间解析失败，按 null 处理");
            return null;
        }
    }
}