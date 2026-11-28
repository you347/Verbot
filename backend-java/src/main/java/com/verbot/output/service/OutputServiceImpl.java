package com.verbot.output.service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.verbot.callback.entity.Output;
import com.verbot.callback.mapper.OutputMapper;
import com.verbot.common.api.PageResult;
import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.output.dto.request.OutputUpdateRequest;
import com.verbot.output.dto.response.OutputContentData;
import com.verbot.output.dto.response.OutputDeleteData;
import com.verbot.output.dto.response.OutputDetail;
import com.verbot.output.dto.response.OutputDownload;
import com.verbot.output.dto.response.OutputListItem;
import com.verbot.output.dto.response.OutputPreviewData;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;
import com.verbot.task.service.WorkspacePathGuard;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import tools.jackson.databind.ObjectMapper;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.util.StringUtils;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * 产出服务实现。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：一切查询/更新强制带 {@code user_id}；越权访问一律 40401；</li>
 *   <li>软删除：仅置 {@code is_deleted=1}，磁盘文件不动（ADR D16 产出落盘于 {@code output/}）；</li>
 *   <li>{@code tags} 在库中为 JSON 数组字符串，进出双向转换；解析失败降级为 {@code null}（不伪造）；</li>
 *   <li>列表默认排除已软删记录，按 {@code created_at} 倒序；分页手工 {@code LIMIT/OFFSET}。</li>
 * </ul>
 */
@Service
public class OutputServiceImpl implements OutputService {

    private static final Logger log = LoggerFactory.getLogger(OutputServiceImpl.class);

    private static final int DEFAULT_PAGE_SIZE = 20;

    private static final int MAX_PAGE_SIZE = 100;

    /** 预览/对比允许的最大读取字节数：超过则截断并标记，避免一次拉爆浏览器。 */
    private static final int MAX_CONTENT_BYTES = 512 * 1024;

    /**
     * 可读取内容的文本类扩展名白名单。
     *
     * <p>为什么用白名单而不是黑名单：产出可能包含任意文件，二进制按文本解码会得到乱码，
     * 与其猜不如明确拒绝 —— 拒绝时前端走下载，用户仍拿得到文件。</p>
     */
    private static final Set<String> TEXT_TYPES = Set.of(
            "txt", "md", "markdown", "json", "jsonl", "csv", "tsv", "log",
            "py", "js", "ts", "tsx", "jsx", "vue", "java", "kt", "go", "rs",
            "c", "h", "cpp", "hpp", "cs", "rb", "php", "sh", "ps1", "bat",
            "sql", "yaml", "yml", "toml", "ini", "conf", "properties",
            "html", "htm", "css", "scss", "xml", "svg", "diff", "patch");

    /**
     * 下载用的 MIME 映射。
     *
     * <p>不依赖 {@code MediaTypeFactory}：它在部分 Spring 版本里不认识 {@code .md}
     * 等常见产出类型，会一律回落成 octet-stream，导致浏览器用错误的方式处理文件。</p>
     */
    private static final Map<String, String> CONTENT_TYPES = Map.ofEntries(
            Map.entry("txt", "text/plain"),
            Map.entry("md", "text/markdown"),
            Map.entry("markdown", "text/markdown"),
            Map.entry("json", "application/json"),
            Map.entry("jsonl", "application/x-ndjson"),
            Map.entry("csv", "text/csv"),
            Map.entry("tsv", "text/tab-separated-values"),
            Map.entry("log", "text/plain"),
            Map.entry("html", "text/html"),
            Map.entry("htm", "text/html"),
            Map.entry("xml", "application/xml"),
            Map.entry("yaml", "application/yaml"),
            Map.entry("yml", "application/yaml"),
            Map.entry("pdf", "application/pdf"),
            Map.entry("doc", "application/msword"),
            Map.entry("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
            Map.entry("xls", "application/vnd.ms-excel"),
            Map.entry("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            Map.entry("ppt", "application/vnd.ms-powerpoint"),
            Map.entry("pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
            Map.entry("png", "image/png"),
            Map.entry("jpg", "image/jpeg"),
            Map.entry("jpeg", "image/jpeg"),
            Map.entry("gif", "image/gif"),
            Map.entry("webp", "image/webp"),
            Map.entry("svg", "image/svg+xml"),
            Map.entry("zip", "application/zip"),
            Map.entry("gz", "application/gzip"),
            Map.entry("mp3", "audio/mpeg"),
            Map.entry("wav", "audio/wav"),
            Map.entry("mp4", "video/mp4"),
            Map.entry("mov", "video/quicktime"));

    private final OutputMapper outputMapper;

    private final ObjectMapper objectMapper;

    private final OutputSnapshotStore snapshotStore;

    /** 绑定的任务（V2-A2 读取复核）：旧行 task_id 为空时保持兼容。 */
    private final TaskMapper taskMapper;

    /** 工作区/产出根边界（V2-A2）。 */
    private final WorkspacePathGuard workspacePathGuard;

    @org.springframework.beans.factory.annotation.Autowired
    public OutputServiceImpl(OutputMapper outputMapper,
                             ObjectMapper objectMapper,
                             OutputSnapshotStore snapshotStore,
                             TaskMapper taskMapper,
                             WorkspacePathGuard workspacePathGuard) {
        this.outputMapper = outputMapper;
        this.objectMapper = objectMapper;
        this.snapshotStore = snapshotStore;
        this.taskMapper = taskMapper;
        this.workspacePathGuard = workspacePathGuard;
    }

    /** 兼容既有单测的构造器：无 task 归属复核，仅做绝对/常规文件/非链接校验。 */
    public OutputServiceImpl(OutputMapper outputMapper,
                             ObjectMapper objectMapper,
                             OutputSnapshotStore snapshotStore) {
        this(outputMapper, objectMapper, snapshotStore, null, WorkspacePathGuard.defaults());
    }

    @Override
    public PageResult<OutputListItem> list(int page, int size, Long agentId, String fileType, Long taskId) {
        long userId = requireLoginUserId();
        int p = page < 1 ? 1 : page;
        int s = size < 1 ? DEFAULT_PAGE_SIZE : Math.min(size, MAX_PAGE_SIZE);

        // R-07：task_id 过滤必须先做归属校验（否则只按 task_id 查会 IDOR）；越权与不存在同为 40401
        if (taskId != null) {
            requireOwnedTask(userId, taskId);
        }

        LambdaQueryWrapper<Output> wrapper = Wrappers.<Output>lambdaQuery()
                .eq(Output::getUserId, userId)
                .eq(Output::getIsDeleted, false);
        if (agentId != null) {
            wrapper.eq(Output::getAgentId, agentId);
        }
        if (StringUtils.hasText(fileType)) {
            wrapper.eq(Output::getFileType, fileType);
        }
        if (taskId != null) {
            wrapper.eq(Output::getTaskId, taskId);
        }
        long total = outputMapper.selectCount(wrapper);
        wrapper.orderByDesc(Output::getCreatedAt).orderByDesc(Output::getId);
        List<OutputListItem> records = outputMapper
                .selectList(wrapper.last("LIMIT " + s + " OFFSET " + (long) (p - 1) * s))
                .stream().map(this::toListItem).toList();
        return PageResult.of(records, total, p, s);
    }

    /** task_id 过滤的归属校验：任务存在、未删除且属于当前用户；否则 40401。 */
    private void requireOwnedTask(long userId, long taskId) {
        if (taskMapper == null) {
            // 兼容旧 3 参构造器（无 task 归属依赖）；生产注入的构造器不会走到这里
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "产出过滤缺少任务归属校验依赖");
        }
        Task task = taskMapper.selectOne(Wrappers.<Task>lambdaQuery()
                .eq(Task::getId, taskId)
                .eq(Task::getUserId, userId)
                .eq(Task::getIsDeleted, 0)
                .last("LIMIT 1"));
        if (task == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "任务不存在或不属于当前用户");
        }
    }

    @Override
    public OutputDetail getDetail(long outputId) {
        return toDetail(findOwnedOutput(requireLoginUserId(), outputId));
    }

    @Override
    @Transactional
    public OutputDetail update(long outputId, OutputUpdateRequest request) {
        long userId = requireLoginUserId();
        findOwnedOutput(userId, outputId);

        Output update = new Output();
        update.setId(outputId);
        boolean changed = false;
        if (request.getFileName() != null) {
            update.setFileName(request.getFileName().trim());
            changed = true;
        }
        if (request.getTags() != null) {
            update.setTags(serializeTags(request.getTags()));
            changed = true;
        }
        if (changed) {
            outputMapper.updateById(update);
        }
        return toDetail(findOwnedOutput(userId, outputId));
    }

    @Override
    @Transactional
    public OutputDeleteData delete(long outputId) {
        long userId = requireLoginUserId();
        findOwnedOutput(userId, outputId);
        outputMapper.update(null, Wrappers.<Output>lambdaUpdate()
                .eq(Output::getId, outputId)
                .eq(Output::getUserId, userId)
                .set(Output::getIsDeleted, true));
        return new OutputDeleteData(outputId, Boolean.TRUE);
    }

    @Override
    public OutputContentData readContent(long outputId) {
        Output output = findOwnedOutput(requireLoginUserId(), outputId);

        String type = normalizeType(output.getFileType(), output.getFileName());
        if (!TEXT_TYPES.contains(type)) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "该文件类型不支持文本预览：" + (type.isEmpty() ? "未知" : type));
        }

        ResolvedOutput resolved = resolveReadable(output);
        long size = resolved.size();

        boolean truncated = size > MAX_CONTENT_BYTES;
        String content;
        try {
            byte[] bytes = Files.readAllBytes(resolved.path());
            if (truncated) {
                bytes = java.util.Arrays.copyOf(bytes, MAX_CONTENT_BYTES);
            }
            content = new String(bytes, StandardCharsets.UTF_8);
            // UTF-8 解码遇到非法字节会得到替换符；去掉末尾可能被截断的半个字符
            if (truncated && content.endsWith("\uFFFD")) {
                content = content.substring(0, content.length() - 1);
            }
        } catch (IOException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "读取产出文件失败");
        }

        return new OutputContentData(
                output.getId(),
                output.getFileName(),
                type,
                content,
                size,
                truncated,
                resolved.fromSnapshot() ? "snapshot" : "live");
    }

    @Override
    public OutputDownload prepareDownload(long outputId) {
        Output output = findOwnedOutput(requireLoginUserId(), outputId);
        ResolvedOutput resolved = resolveReadable(output);

        String fileName = StringUtils.hasText(output.getFileName())
                ? output.getFileName().trim()
                : resolved.path().getFileName().toString();
        String contentType = CONTENT_TYPES.getOrDefault(
                normalizeType(output.getFileType(), fileName),
                MediaType.APPLICATION_OCTET_STREAM_VALUE);
        return new OutputDownload(
                resolved.path(), fileName, contentType, resolved.size(), resolved.fromSnapshot());
    }

    @Override
    public OutputPreviewData preview(long outputId) {
        Output output = findOwnedOutput(requireLoginUserId(), outputId);

        String type = normalizeType(output.getFileType(), output.getFileName());
        String kind = switch (type) {
            case "docx", "word" -> "docx";
            case "xlsx", "excel" -> "xlsx";
            default -> throw new BusinessException(ResultCode.PARAM_INVALID,
                    "该文件类型不支持 Office 预览：" + (type.isEmpty() ? "未知" : type)
                            + "；文本/图片/PDF 请走既有预览，其余请下载");
        };

        // file_type=word/excel 是 Python 回调的枚举；.doc/.xls 为旧版二进制格式，无法用 OOXML 解析
        String name = output.getFileName() == null ? "" : output.getFileName().toLowerCase(Locale.ROOT);
        if ("docx".equals(kind) && name.endsWith(".doc")) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "旧版 .doc 不支持在线预览，请下载后查看");
        }
        if ("xlsx".equals(kind) && name.endsWith(".xls")) {
            throw new BusinessException(ResultCode.PARAM_INVALID,
                    "旧版 .xls 不支持在线预览，请下载后查看");
        }

        ResolvedOutput resolved = resolveReadable(output);
        String fileName = StringUtils.hasText(output.getFileName())
                ? output.getFileName().trim()
                : resolved.path().getFileName().toString();

        // 与 content/download 同一解析结果：快照优先，无快照回退当前文件
        OutputPreviewData.DocxPreview docx = "docx".equals(kind)
                ? OfficePreviewParser.parseDocx(resolved.path()) : null;
        OutputPreviewData.XlsxPreview xlsx = "xlsx".equals(kind)
                ? OfficePreviewParser.parseXlsx(resolved.path()) : null;
        boolean truncated = docx != null
                ? Boolean.TRUE.equals(docx.truncated())
                : Boolean.TRUE.equals(xlsx.truncated());

        return new OutputPreviewData(
                output.getId(),
                fileName,
                type,
                kind,
                resolved.fromSnapshot() ? "snapshot" : "live",
                resolved.fromSnapshot(),
                resolved.size(),
                truncated,
                OfficePreviewParser.limits(),
                docx,
                xlsx);
    }

    /**
     * 文本预览与下载共用的文件解析：快照优先、绝对路径、常规文件。
     *
     * <p>V2-A2 读取复核：live 路径按记录绑定 task 的 workspace（或 output 允许根）再校验；
     * 快照只按 outputId 解析（不信任记录里的 file_path）。旧行/无 task 行保持可读，
     * 但不会因此扩大写入口。错误信息不拼接服务器绝对路径。</p>
     */
    private ResolvedOutput resolveReadable(Output output) {
        /*
         * 优先读登记时的快照：Agent 会就地改写同一路径，
         * 直接读磁盘只能拿到"当前内容"，历史版本早已被覆盖。
         * 快照路径由 outputId 构造，是独立信任域，不再按记录路径校验根。
         */
        boolean fromSnapshot = snapshotStore.exists(output.getId());
        if (fromSnapshot) {
            Path snapshot = snapshotStore.pathOf(output.getId());
            if (snapshot == null || !snapshot.isAbsolute() || !Files.isRegularFile(snapshot)) {
                throw new BusinessException(ResultCode.NOT_FOUND, "产出快照不可读");
            }
            return new ResolvedOutput(snapshot, sizeOf(snapshot), true);
        }

        String raw = output.getFilePath();
        if (!StringUtils.hasText(raw)) {
            throw new BusinessException(ResultCode.NOT_FOUND, "产出记录缺少文件路径");
        }

        Task task = output.getTaskId() == null || taskMapper == null
                ? null : taskMapper.selectById(output.getTaskId());
        String canonicalTaskWorkspace = null;
        if (task != null && StringUtils.hasText(task.getWorkspacePath())) {
            try {
                canonicalTaskWorkspace = workspacePathGuard.normalizeWorkspace(task.getWorkspacePath());
            } catch (BusinessException e) {
                // 旧任务 workspace 已不可用：按旧行兼容读取（写入口已在登记侧关闭）。
                log.warn("产出记录绑定的任务工作区不可用，按旧行兼容读取：output_id={}", output.getId());
            }
        }
        Path path = workspacePathGuard.resolveReadableOutput(
                raw, canonicalTaskWorkspace, canonicalTaskWorkspace != null);
        return new ResolvedOutput(path, sizeOf(path), false);
    }

    private long sizeOf(Path path) {
        try {
            return Files.size(path);
        } catch (IOException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "无法读取产出文件大小");
        }
    }

    private record ResolvedOutput(Path path, long size, boolean fromSnapshot) {
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    /**
     * 归一化扩展名：优先取库里的 file_type，缺失时退回文件名后缀。
     * 统一小写并去掉可能的前导点。
     */
    private String normalizeType(String fileType, String fileName) {
        String t = fileType == null ? "" : fileType.trim().toLowerCase(Locale.ROOT);
        if (t.startsWith(".")) {
            t = t.substring(1);
        }
        if (!t.isEmpty()) {
            return t;
        }
        if (fileName == null) {
            return "";
        }
        int dot = fileName.lastIndexOf('.');
        return dot >= 0 && dot < fileName.length() - 1
                ? fileName.substring(dot + 1).toLowerCase(Locale.ROOT)
                : "";
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }

    private Output findOwnedOutput(long userId, long outputId) {
        Output output = outputMapper.selectOne(Wrappers.<Output>lambdaQuery()
                .eq(Output::getId, outputId)
                .eq(Output::getUserId, userId)
                .eq(Output::getIsDeleted, false)
                .last("LIMIT 1"));
        if (output == null) {
            throw new BusinessException(ResultCode.NOT_FOUND, "产出文件不存在");
        }
        return output;
    }

    private OutputListItem toListItem(Output output) {
        OutputListItem item = new OutputListItem();
        item.setId(output.getId());
        item.setAgentId(output.getAgentId());
        item.setTaskId(output.getTaskId());
        item.setFileName(output.getFileName());
        item.setFileType(output.getFileType());
        item.setFilePath(output.getFilePath());
        item.setFileSize(output.getFileSize());
        // D1-2 lineage（旧行三字段为 null，前端显示「—」）
        item.setRunId(output.getRunId());
        item.setStepOrder(output.getStepOrder());
        item.setSourceTool(output.getSourceTool());
        item.setTags(parseTags(output.getTags()));
        item.setIsDeleted(output.getIsDeleted());
        item.setCreatedAt(output.getCreatedAt());
        return item;
    }

    private OutputDetail toDetail(Output output) {
        OutputDetail detail = new OutputDetail();
        detail.setId(output.getId());
        detail.setUserId(output.getUserId());
        detail.setAgentId(output.getAgentId());
        detail.setTaskId(output.getTaskId());
        detail.setFileName(output.getFileName());
        detail.setFileType(output.getFileType());
        detail.setFilePath(output.getFilePath());
        detail.setFileSize(output.getFileSize());
        // D1-2 lineage（旧行三字段为 null，前端显示「—」）
        detail.setRunId(output.getRunId());
        detail.setStepOrder(output.getStepOrder());
        detail.setSourceTool(output.getSourceTool());
        detail.setCloudUrl(output.getCloudUrl());
        detail.setIsCloudSynced(output.getIsCloudSynced());
        detail.setTags(parseTags(output.getTags()));
        detail.setCreatedAt(output.getCreatedAt());
        detail.setUpdatedAt(output.getUpdatedAt());
        return detail;
    }

    /** 解析 tags JSON 数组字符串；空值或解析失败返回 {@code null}（不伪造）。 */
    private List<String> parseTags(String json) {
        if (json == null || json.isBlank()) {
            return null;
        }
        try {
            String[] array = objectMapper.readValue(json, String[].class);
            return List.of(array);
        } catch (RuntimeException e) {
            return null;
        }
    }

    /** 序列化 tags 数组为 JSON 字符串。 */
    private String serializeTags(List<String> tags) {
        try {
            return objectMapper.writeValueAsString(tags);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "产出标签序列化失败");
        }
    }
}
