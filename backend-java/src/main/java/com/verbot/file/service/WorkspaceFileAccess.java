package com.verbot.file.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.task.entity.Task;
import com.verbot.task.mapper.TaskMapper;

import org.springframework.stereotype.Component;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.InvalidPathException;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

/**
 * 工作区文件访问的唯一安全入口（用户侧接口与公开站点共用）。
 *
 * <p>安全口径：</p>
 * <ol>
 *   <li>任务归属：用户侧接口必须校验 {@code tasks.user_id}；公开票据由签名保证；</li>
 *   <li>路径穿越：相对路径拒绝绝对路径/盘符/UNC/{@code ..}，最终路径必须落在工作区内；</li>
 *   <li>符号链接：存在文件用 {@link Path#toRealPath()} 再校验一次，防链接跳出工作区；</li>
 *   <li>不存在/不是目录按 40401 处理，不泄露其它信息。</li>
 * </ol>
 */
@Component
public class WorkspaceFileAccess {

    private static final Set<String> TEXT_EXTENSIONS = Set.of(
            "txt", "md", "markdown", "json", "csv", "log", "yaml", "yml", "toml", "ini",
            "conf", "cfg", "properties", "html", "htm", "css", "js", "mjs", "cjs", "ts",
            "tsx", "jsx", "vue", "py", "java", "kt", "rs", "go", "c", "h", "cpp", "hpp",
            "cc", "cs", "php", "rb", "sh", "bash", "zsh", "ps1", "bat", "cmd", "sql",
            "xml", "svg", "env", "gitignore", "dockerfile", "makefile", "gradle", "lock");

    private static final Map<String, String> CONTENT_TYPES = Map.ofEntries(
            Map.entry("html", "text/html; charset=utf-8"),
            Map.entry("htm", "text/html; charset=utf-8"),
            Map.entry("css", "text/css; charset=utf-8"),
            Map.entry("js", "text/javascript; charset=utf-8"),
            Map.entry("mjs", "text/javascript; charset=utf-8"),
            Map.entry("json", "application/json; charset=utf-8"),
            Map.entry("md", "text/markdown; charset=utf-8"),
            Map.entry("txt", "text/plain; charset=utf-8"),
            Map.entry("csv", "text/csv; charset=utf-8"),
            Map.entry("xml", "application/xml; charset=utf-8"),
            Map.entry("svg", "image/svg+xml"),
            Map.entry("png", "image/png"),
            Map.entry("jpg", "image/jpeg"),
            Map.entry("jpeg", "image/jpeg"),
            Map.entry("gif", "image/gif"),
            Map.entry("webp", "image/webp"),
            Map.entry("bmp", "image/bmp"),
            Map.entry("ico", "image/x-icon"),
            Map.entry("pdf", "application/pdf"),
            Map.entry("mp4", "video/mp4"),
            Map.entry("webm", "video/webm"),
            Map.entry("mp3", "audio/mpeg"),
            Map.entry("wav", "audio/wav"),
            Map.entry("woff", "font/woff"),
            Map.entry("woff2", "font/woff2"),
            Map.entry("ttf", "font/ttf"),
            Map.entry("otf", "font/otf"),
            Map.entry("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
            Map.entry("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            Map.entry("pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
            Map.entry("zip", "application/zip"));

    private final TaskMapper taskMapper;

    public WorkspaceFileAccess(TaskMapper taskMapper) {
        this.taskMapper = taskMapper;
    }

    /** 按 ID 读取任务；不存在/已删除一律 40401（不区分，避免枚举）。 */
    public Task requireTask(long taskId) {
        Task task = taskMapper.selectById(taskId);
        if (task == null || Integer.valueOf(1).equals(task.getIsDeleted())) {
            throw new BusinessException(ResultCode.NOT_FOUND, "任务不存在");
        }
        return task;
    }

    /** 读取任务并校验归属当前用户。 */
    public Task requireOwnedTask(long taskId, long userId) {
        Task task = requireTask(taskId);
        if (task.getUserId() == null || task.getUserId() != userId) {
            throw new BusinessException(ResultCode.NOT_FOUND, "任务不存在");
        }
        return task;
    }

    /** 工作区根（真实路径）；未配置/不存在/非目录 → 40401。 */
    public Path workspaceRoot(Task task) {
        return requireDirectory(task.getWorkspacePath());
    }

    /** 绝对路径 → 真实目录（存在、非目录、IO 失败均 40401）。 */
    public Path requireDirectory(String rawPath) {
        if (rawPath == null || rawPath.isBlank()) {
            throw new BusinessException(ResultCode.NOT_FOUND, "任务未设置工作区");
        }
        try {
            Path root = Paths.get(rawPath).toAbsolutePath().normalize();
            if (!Files.isDirectory(root)) {
                throw new BusinessException(ResultCode.NOT_FOUND, "工作区目录不存在");
            }
            return root.toRealPath();
        } catch (InvalidPathException | IOException e) {
            throw new BusinessException(ResultCode.NOT_FOUND, "工作区目录不存在");
        }
    }

    /**
     * 把相对路径解析为工作区内的真实文件路径。
     *
     * @param root     工作区真实根（{@link #workspaceRoot(Task)}）
     * @param relative 相对路径；空串 = 根目录
     * @param wantDir  true = 必须是目录；false = 允许文件或目录
     */
    public Path resolve(Path root, String relative, boolean wantDir) {
        String rel = relative == null ? "" : relative.trim().replace('\\', '/');
        if (rel.startsWith("/") || rel.startsWith("//") || rel.contains("://")) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "路径必须是工作区内的相对路径");
        }
        if (rel.length() >= 2 && rel.charAt(1) == ':') {
            throw new BusinessException(ResultCode.PARAM_INVALID, "路径必须是工作区内的相对路径");
        }
        for (String segment : rel.split("/")) {
            if ("..".equals(segment)) {
                throw new BusinessException(ResultCode.PARAM_INVALID, "路径非法");
            }
        }
        Path candidate;
        try {
            candidate = root.resolve(rel).normalize();
        } catch (InvalidPathException e) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "路径非法");
        }
        if (!candidate.startsWith(root)) {
            throw new BusinessException(ResultCode.FORBIDDEN, "路径越界");
        }
        if (!Files.exists(candidate)) {
            throw new BusinessException(ResultCode.NOT_FOUND, "文件不存在");
        }
        if (wantDir && !Files.isDirectory(candidate)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "路径不是目录");
        }
        try {
            Path real = candidate.toRealPath();
            if (!real.startsWith(root)) {
                throw new BusinessException(ResultCode.FORBIDDEN, "路径越界");
            }
            return real;
        } catch (IOException e) {
            throw new BusinessException(ResultCode.NOT_FOUND, "文件不存在");
        }
    }

    /** 相对路径（正斜杠）；root 外抛 403。 */
    public String relative(Path root, Path file) {
        Path normalized = file.toAbsolutePath().normalize();
        if (!normalized.startsWith(root)) {
            throw new BusinessException(ResultCode.FORBIDDEN, "路径越界");
        }
        return root.relativize(normalized).toString().replace('\\', '/');
    }

    /** 是否文本扩展名（大小写不敏感）。 */
    public boolean isText(Path file) {
        return TEXT_EXTENSIONS.contains(extension(file));
    }

    /** 扩展名（小写、不含点）；无扩展名返回空串。 */
    public String extension(Path file) {
        String name = file.getFileName() == null ? "" : file.getFileName().toString();
        int dot = name.lastIndexOf('.');
        if (dot < 0 || dot == name.length() - 1) {
            return "";
        }
        return name.substring(dot + 1).toLowerCase(Locale.ROOT);
    }

    /** 内容类型：常见扩展名映射优先，失败回退 octet-stream（不抛错）。 */
    public String contentType(Path file) {
        String byExtension = CONTENT_TYPES.get(extension(file));
        if (byExtension != null) {
            return byExtension;
        }
        try {
            String probed = Files.probeContentType(file);
            if (probed != null && !probed.isBlank()) {
                return probed;
            }
        } catch (IOException ignored) {
            // 探测失败按二进制处理
        }
        return "application/octet-stream";
    }

    /** Office 预览种类：docx/xlsx；其它返回 null。 */
    public String officeKind(Path file) {
        String ext = extension(file);
        if ("docx".equals(ext)) {
            return "docx";
        }
        if ("xlsx".equals(ext)) {
            return "xlsx";
        }
        return null;
    }
}
