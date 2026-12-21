package com.verbot.file.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.file.dto.response.FileBrowseData;
import com.verbot.file.dto.response.FileBrowseEntry;
import com.verbot.file.dto.response.FileUploadData;
import com.verbot.file.dto.response.WorkspaceFileContentData;
import com.verbot.file.dto.response.WorkspaceFileEntry;
import com.verbot.file.dto.response.WorkspaceFileListData;
import com.verbot.file.dto.response.WorkspaceFilePreviewData;
import com.verbot.file.entity.UploadedFile;
import com.verbot.file.mapper.UploadedFileMapper;
import com.verbot.file.support.FileTypePolicy;
import com.verbot.output.dto.response.OutputPreviewData;
import com.verbot.output.service.OfficePreviewParser;
import com.verbot.task.entity.Task;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.multipart.MultipartFile;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.ByteBuffer;
import java.nio.charset.CharacterCodingException;
import java.nio.charset.Charset;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.nio.file.DirectoryStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.nio.file.attribute.FileTime;
import java.time.LocalDateTime;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

/**
 * 文件上传服务实现。
 *
 * <p>实现要点：</p>
 * <ul>
 *   <li>多用户隔离：落盘目录按 {@code user_id} 分子目录，DB 记录带 {@code user_id}；</li>
 *   <li>安全落盘：只使用服务端生成的 {@code stored_name}（UUID），原始文件名仅作展示，
 *       并做 basename 净化防目录穿越（{@code ../}）；最终路径强制落在上传根目录内；</li>
 *   <li>错误码仅复用冻结的 {@link ResultCode}，未新增码值。</li>
 * </ul>
 */
@Service
public class FileServiceImpl implements FileService {

    private static final Logger log = LoggerFactory.getLogger(FileServiceImpl.class);

    /** 原始文件名入库上限（对齐 uploaded_files.original_name VARCHAR(255)）。 */
    private static final int MAX_NAME_LENGTH = 255;

    /** 目录浏览单层返回上限（超出置 truncated，防大目录刷爆前端）。 */
    private static final int BROWSE_MAX_ENTRIES = 500;

    /** 工作区目录浏览单层上限（文件 + 目录）。 */
    private static final int WORKSPACE_LIST_MAX_ENTRIES = 1000;

    /** 工作区文本预览字节上限（与产出一致：512KB）。 */
    private static final int WORKSPACE_CONTENT_MAX_BYTES = 512 * 1024;

    private final UploadedFileMapper uploadedFileMapper;

    /** 工作区文件安全访问（任务归属 + 路径校验）。 */
    private final WorkspaceFileAccess workspaceFileAccess;

    /** 上传落盘根目录（绝对化 + 归一化，已去除结尾分隔符）。 */
    private final Path uploadRoot;

    /**
     * 目录浏览允许根白名单（canonical 路径）。
     *
     * <p>多用户/公网部署收敛（2026-12-21）：默认**不再**自动暴露服务端 {@code user.home}；
     * 仅当显式配置 {@code verbot.file.browse-roots}（或继承 {@code verbot.workspace.allowed-roots}）
     * 或显式开启 {@code verbot.file.browse-allow-home=true} 时才允许浏览。</p>
     */
    private final List<Path> browseAllowedRoots;

    @Autowired
    public FileServiceImpl(UploadedFileMapper uploadedFileMapper,
                           WorkspaceFileAccess workspaceFileAccess,
                           @Value("${verbot.file.upload-dir}") String uploadDir,
                           @Value("${verbot.file.browse-roots:${verbot.workspace.allowed-roots:}}")
                           String browseRoots,
                           @Value("${verbot.file.browse-allow-home:false}") boolean browseAllowHome) {
        this.uploadedFileMapper = uploadedFileMapper;
        this.workspaceFileAccess = workspaceFileAccess;
        this.uploadRoot = Paths.get(uploadDir).toAbsolutePath().normalize();
        this.browseAllowedRoots = parseBrowseRoots(browseRoots, browseAllowHome);
    }

    /** 兼容既有单测（不使用工作区能力时 workspace 访问器可为 null）。 */
    public FileServiceImpl(UploadedFileMapper uploadedFileMapper, String uploadDir) {
        this(uploadedFileMapper, null, uploadDir, uploadDir, false);
    }

    private static List<Path> parseBrowseRoots(String raw, boolean allowHome) {
        List<String> tokens = new ArrayList<>();
        if (raw != null && !raw.isBlank()) {
            for (String token : raw.split("[;,\\r\\n]")) {
                String trimmed = token.trim();
                if (!trimmed.isEmpty()) {
                    tokens.add(trimmed);
                }
            }
        }
        if (allowHome) {
            String home = System.getProperty("user.home");
            if (home != null && !home.isBlank()) {
                tokens.add(home);
            }
        }
        List<Path> roots = new ArrayList<>();
        for (String token : tokens) {
            try {
                Path path = Paths.get(token).toAbsolutePath().normalize();
                if (!Files.isDirectory(path)) {
                    log.warn("忽略不存在/非目录的浏览允许根配置：{}", token);
                    continue;
                }
                Path real = path.toRealPath();
                if (!roots.contains(real)) {
                    roots.add(real);
                }
            } catch (IOException | RuntimeException e) {
                log.warn("忽略非法的浏览允许根配置：{}", token);
            }
        }
        return List.copyOf(roots);
    }

    private boolean isWithinBrowseRoots(Path realPath) {
        for (Path root : browseAllowedRoots) {
            if (realPath.startsWith(root)) {
                return true;
            }
        }
        return false;
    }

    @Override
    @Transactional
    public FileUploadData upload(MultipartFile file) {
        long userId = requireLoginUserId();
        if (file == null || file.isEmpty()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "上传文件不能为空");
        }

        String originalName = sanitizeOriginalName(file.getOriginalFilename());
        String storedName = generateStoredName(originalName);

        Path userDir = uploadRoot.resolve(String.valueOf(userId)).normalize();
        if (!userDir.startsWith(uploadRoot)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "非法的上传路径");
        }
        Path target = userDir.resolve(storedName).normalize();
        if (!target.startsWith(userDir)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "非法的上传路径");
        }

        try {
            Files.createDirectories(userDir);
            try (InputStream in = file.getInputStream()) {
                Files.copy(in, target, StandardCopyOption.REPLACE_EXISTING);
            }
        } catch (IOException e) {
            log.error("文件落盘失败: user_id={}, stored_name={}", userId, storedName, e);
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "文件保存失败");
        }

        UploadedFile entity = new UploadedFile();
        entity.setUserId(userId);
        entity.setOriginalName(originalName);
        entity.setStoredName(storedName);
        entity.setFilePath(target.toString());
        entity.setFileSize(file.getSize());
        // P1（L-03）：不再信任客户端声明的 Content-Type，由服务端按扩展名 + 魔数判定；
        // 白名单外的类型统一 octet-stream，下载时因此强制 attachment。
        entity.setMimeType(FileTypePolicy.detect(target, originalName));
        entity.setIsDeleted(false);
        uploadedFileMapper.insert(entity);
        return toData(entity);
    }

    // ---------------------------------------------------------------------
    // 内部工具
    // ---------------------------------------------------------------------

    /** 仅保留 basename 并做长度裁剪；空名回落为 unnamed。 */
    private String sanitizeOriginalName(String raw) {
        String name = raw == null ? "" : raw.trim();
        int slash = Math.max(name.lastIndexOf('/'), name.lastIndexOf('\\'));
        if (slash >= 0) {
            name = name.substring(slash + 1);
        }
        name = name.replace("\u0000", "");
        if (name.isBlank() || ".".equals(name) || "..".equals(name)) {
            return "unnamed";
        }
        if (name.length() > MAX_NAME_LENGTH) {
            String ext = extensionOf(name);
            int keep = MAX_NAME_LENGTH - ext.length();
            if (keep < 1) {
                return name.substring(0, MAX_NAME_LENGTH);
            }
            return name.substring(0, keep) + ext;
        }
        return name;
    }

    /** 服务端生成唯一落盘名：UUID + 原扩展名（与用户输入无关，杜绝路径注入）。 */
    private String generateStoredName(String originalName) {
        return UUID.randomUUID().toString().replace("-", "") + extensionOf(originalName);
    }

    private String extensionOf(String name) {
        int dot = name.lastIndexOf('.');
        if (dot < 0 || dot >= name.length() - 1) {
            return "";
        }
        String ext = name.substring(dot);
        return ext.length() > 32 ? "" : ext;
    }

    private FileUploadData toData(UploadedFile entity) {
        FileUploadData data = new FileUploadData();
        data.setFileId(entity.getId());
        data.setFileName(entity.getOriginalName());
        data.setFilePath(entity.getFilePath());
        data.setFileSize(entity.getFileSize());
        data.setMimeType(entity.getMimeType());
        return data;
    }

    /* ------------------------------------------------------------------ */
    /* 目录浏览（工作区路径选择器）                                        */
    /* ------------------------------------------------------------------ */

    /**
     * 浏览本地目录：**只返回子目录**，不返回文件列表与文件内容。
     *
     * <p>安全约束：</p>
     * <ul>
     *   <li>无权限/不存在的子目录**静默跳过**，不暴露其存在性；</li>
     *   <li>单层最多 {@value #BROWSE_MAX_ENTRIES} 条，超出置 {@code truncated=true}；</li>
     *   <li>隐藏目录（以 {@code .} 开头）不返回，避免刷屏与误选。</li>
     * </ul>
     */
    @Override
    public FileBrowseData browse(String path) {
        // 显式校验登录态：该接口能列本机目录，必须确保调用者已登录
        requireLoginUserId();

        if (path == null || path.isBlank()) {
            return listRoots();
        }

        String trimmed = path.trim();
        if (trimmed.startsWith("\\\\") || trimmed.startsWith("//")) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "不支持 UNC/网络路径");
        }
        Path lexical;
        try {
            lexical = Paths.get(trimmed);
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "路径非法");
        }
        if (!lexical.isAbsolute()) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "路径必须是绝对路径");
        }
        lexical = lexical.normalize();
        if (!Files.exists(lexical)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "路径不存在");
        }
        if (!Files.isDirectory(lexical)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "路径不是目录");
        }
        Path dir;
        try {
            // realpath 防止通过符号链接/junction 逃逸出允许根
            dir = lexical.toRealPath();
        } catch (IOException e) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "目录不可访问");
        }
        if (!isWithinBrowseRoots(dir)) {
            log.warn("目录浏览越界，拒绝：{}", dir);
            throw new BusinessException(ResultCode.PARAM_INVALID, "目录不在允许浏览的根目录内");
        }

        List<FileBrowseEntry> entries = new ArrayList<>();
        boolean truncated = false;
        try (DirectoryStream<Path> stream = Files.newDirectoryStream(dir)) {
            List<Path> dirs = new ArrayList<>();
            for (Path child : stream) {
                try {
                    if (Files.isSymbolicLink(child) || !Files.isDirectory(child)) {
                        continue;
                    }
                    Path realChild = child.toRealPath();
                    if (!isWithinBrowseRoots(realChild)) {
                        continue;
                    }
                } catch (IOException | SecurityException ignored) {
                    continue;
                }
                String name = child.getFileName() == null ? "" : child.getFileName().toString();
                if (name.startsWith(".")) {
                    continue;
                }
                dirs.add(child);
            }
            dirs.sort(Comparator.comparing(
                    p -> p.getFileName() == null ? "" : p.getFileName().toString().toLowerCase(Locale.ROOT)));
            for (Path child : dirs) {
                if (entries.size() >= BROWSE_MAX_ENTRIES) {
                    truncated = true;
                    break;
                }
                String name = child.getFileName() == null ? "" : child.getFileName().toString();
                entries.add(new FileBrowseEntry(name, child.toAbsolutePath().normalize().toString(), false));
            }
        } catch (IOException | SecurityException e) {
            log.warn("浏览目录失败：path={} reason={}", path, e.getMessage());
            throw new BusinessException(ResultCode.PARAM_INVALID, "目录不可访问");
        }

        // 父路径不得越过允许根：到达允许根时隐藏上级路径
        Path parent = dir.getParent();
        String parentPath = parent != null && isWithinBrowseRoots(parent.normalize()) ? parent.toString() : null;
        return new FileBrowseData(
                dir.toString(),
                parentPath,
                entries,
                truncated);
    }

    /** 根列表：仅暴露配置的允许根（白名单），不枚举整机磁盘内容。 */
    private FileBrowseData listRoots() {
        List<FileBrowseEntry> entries = new ArrayList<>();
        for (Path root : browseAllowedRoots) {
            Path fileName = root.getFileName();
            String display = fileName == null ? root.toString() : fileName.toString();
            entries.add(new FileBrowseEntry(display, root.toString(), true));
        }
        entries.sort(Comparator.comparing(FileBrowseEntry::getPath));
        return new FileBrowseData("", null, entries, false);
    }

    /* ------------------------------------------------------------------ */
    /* 工作区文件（右栏「文件」标签 / 文件预览）                            */
    /* ------------------------------------------------------------------ */

    @Override
    public WorkspaceFileListData listWorkspaceFiles(long taskId, String path) {
        long userId = requireLoginUserId();
        WorkspaceFileAccess access = requireWorkspaceAccess();
        Task task = access.requireOwnedTask(taskId, userId);
        Path root = access.workspaceRoot(task);
        Path dir = access.resolve(root, path, true);

        String relative = access.relative(root, dir);
        List<WorkspaceFileEntry> entries = new ArrayList<>();
        boolean truncated = false;
        try (DirectoryStream<Path> stream = Files.newDirectoryStream(dir)) {
            List<Path> children = new ArrayList<>();
            for (Path child : stream) {
                children.add(child);
                if (children.size() > WORKSPACE_LIST_MAX_ENTRIES * 4L) {
                    truncated = true;
                    break;
                }
            }
            children.sort(Comparator
                    .comparing((Path p) -> !Files.isDirectory(p))
                    .thenComparing(p -> p.getFileName() == null
                            ? ""
                            : p.getFileName().toString().toLowerCase(Locale.ROOT)));
            for (Path child : children) {
                if (entries.size() >= WORKSPACE_LIST_MAX_ENTRIES) {
                    truncated = true;
                    break;
                }
                boolean isDir = Files.isDirectory(child);
                long size = -1L;
                LocalDateTime modified = null;
                try {
                    if (!isDir) {
                        size = Files.size(child);
                    }
                    FileTime time = Files.getLastModifiedTime(child);
                    modified = LocalDateTime.ofInstant(time.toInstant(), ZoneId.systemDefault());
                } catch (IOException | SecurityException ignored) {
                    // 单个条目读取失败不影响整个列表，字段保持缺失
                }
                String name = child.getFileName() == null ? "" : child.getFileName().toString();
                String childPath = relative.isEmpty() ? name : relative + "/" + name;
                entries.add(new WorkspaceFileEntry(
                        name, childPath, isDir, isDir ? null : Math.max(0L, size), modified));
            }
        } catch (IOException | SecurityException e) {
            log.warn("工作区目录浏览失败：task_id={} path={} reason={}", taskId, relative, e.getMessage());
            throw new BusinessException(ResultCode.PARAM_INVALID, "目录不可访问");
        }

        String parent = relative.isEmpty()
                ? null
                : relative.contains("/")
                        ? relative.substring(0, relative.lastIndexOf('/'))
                        : "";
        return new WorkspaceFileListData(relative, parent, entries, truncated);
    }

    @Override
    public WorkspaceFileContentData readWorkspaceContent(long taskId, String path) {
        long userId = requireLoginUserId();
        WorkspaceFileAccess access = requireWorkspaceAccess();
        Task task = access.requireOwnedTask(taskId, userId);
        Path root = access.workspaceRoot(task);
        Path file = access.resolve(root, path, false);
        if (Files.isDirectory(file)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "该路径是目录");
        }
        String relative = access.relative(root, file);
        String name = file.getFileName() == null ? "" : file.getFileName().toString();
        long size;
        try {
            size = Files.size(file);
        } catch (IOException e) {
            throw new BusinessException(ResultCode.NOT_FOUND, "文件不存在");
        }
        if (!access.isText(file)) {
            return new WorkspaceFileContentData(relative, name, size, "", false, true);
        }

        byte[] bytes;
        boolean truncated;
        try {
            try (InputStream in = Files.newInputStream(file)) {
                bytes = in.readNBytes(WORKSPACE_CONTENT_MAX_BYTES + 1);
            }
        } catch (IOException e) {
            throw new BusinessException(ResultCode.NOT_FOUND, "文件读取失败");
        }
        truncated = bytes.length > WORKSPACE_CONTENT_MAX_BYTES;
        if (truncated) {
            bytes = java.util.Arrays.copyOf(bytes, WORKSPACE_CONTENT_MAX_BYTES);
        }
        String content = decodeText(bytes);
        if (content == null) {
            return new WorkspaceFileContentData(relative, name, size, "", truncated, true);
        }
        return new WorkspaceFileContentData(relative, name, size, content, truncated, false);
    }

    @Override
    public WorkspaceRawFile resolveWorkspaceRaw(long taskId, String path) {
        long userId = requireLoginUserId();
        WorkspaceFileAccess access = requireWorkspaceAccess();
        Task task = access.requireOwnedTask(taskId, userId);
        Path root = access.workspaceRoot(task);
        Path file = access.resolve(root, path, false);
        if (Files.isDirectory(file)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "该路径是目录");
        }
        return new WorkspaceRawFile(file, access.contentType(file),
                file.getFileName() == null ? "file" : file.getFileName().toString());
    }

    @Override
    public WorkspaceFilePreviewData previewWorkspaceOffice(long taskId, String path) {
        long userId = requireLoginUserId();
        WorkspaceFileAccess access = requireWorkspaceAccess();
        Task task = access.requireOwnedTask(taskId, userId);
        Path root = access.workspaceRoot(task);
        Path file = access.resolve(root, path, false);
        String kind = access.officeKind(file);
        if (kind == null) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "仅支持 docx/xlsx 结构化预览");
        }
        long size;
        try {
            size = Files.size(file);
        } catch (IOException e) {
            throw new BusinessException(ResultCode.NOT_FOUND, "文件不存在");
        }
        OutputPreviewData.Limits limits = OfficePreviewParser.limits();
        if ("docx".equals(kind)) {
            OutputPreviewData.DocxPreview docx = OfficePreviewParser.parseDocx(file);
            return new WorkspaceFilePreviewData(
                    file.getFileName().toString(), "docx", kind, size,
                    Boolean.TRUE.equals(docx.truncated()), limits, docx, null);
        }
        OutputPreviewData.XlsxPreview xlsx = OfficePreviewParser.parseXlsx(file);
        return new WorkspaceFilePreviewData(
                file.getFileName().toString(), "xlsx", kind, size,
                Boolean.TRUE.equals(xlsx.truncated()), limits, null, xlsx);
    }

    private WorkspaceFileAccess requireWorkspaceAccess() {
        if (workspaceFileAccess == null) {
            throw new BusinessException(ResultCode.INTERNAL_ERROR, "工作区文件服务未初始化");
        }
        return workspaceFileAccess;
    }

    /**
     * 文本解码：UTF-8 严格（含 BOM）→ GB18030 兜底；都失败返回 null（按二进制处理）。
     * 截断点可能切在多字节字符中间，先最多回退 3 字节再解一次。
     */
    private static String decodeText(byte[] raw) {
        byte[] bytes = raw;
        if (bytes.length >= 3 && (bytes[0] & 0xFF) == 0xEF
                && (bytes[1] & 0xFF) == 0xBB && (bytes[2] & 0xFF) == 0xBF) {
            bytes = java.util.Arrays.copyOfRange(bytes, 3, bytes.length);
        }
        for (int trim = 0; trim <= 3 && trim < bytes.length; trim++) {
            byte[] candidate = trim == 0
                    ? bytes
                    : java.util.Arrays.copyOf(bytes, bytes.length - trim);
            try {
                return StandardCharsets.UTF_8.newDecoder()
                        .onMalformedInput(CodingErrorAction.REPORT)
                        .onUnmappableCharacter(CodingErrorAction.REPORT)
                        .decode(ByteBuffer.wrap(candidate))
                        .toString();
            } catch (CharacterCodingException ignored) {
                // 尝试下一个回退长度
            } catch (RuntimeException ignored) {
                break;
            }
        }
        try {
            return Charset.forName("GB18030").newDecoder()
                    .onMalformedInput(CodingErrorAction.REPLACE)
                    .onUnmappableCharacter(CodingErrorAction.REPLACE)
                    .decode(ByteBuffer.wrap(bytes))
                    .toString();
        } catch (CharacterCodingException | RuntimeException e) {
            return null;
        }
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}