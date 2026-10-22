package com.verbot.file.service;

import com.verbot.common.api.ResultCode;
import com.verbot.common.exception.BusinessException;
import com.verbot.file.dto.response.FileBrowseData;
import com.verbot.file.dto.response.FileBrowseEntry;
import com.verbot.file.dto.response.FileUploadData;
import com.verbot.file.entity.UploadedFile;
import com.verbot.file.mapper.UploadedFileMapper;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.web.multipart.MultipartFile;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.DirectoryStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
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

    private final UploadedFileMapper uploadedFileMapper;

    /** 上传落盘根目录（绝对化 + 归一化，已去除结尾分隔符）。 */
    private final Path uploadRoot;

    public FileServiceImpl(UploadedFileMapper uploadedFileMapper,
                           @Value("${verbot.file.upload-dir}") String uploadDir) {
        this.uploadedFileMapper = uploadedFileMapper;
        this.uploadRoot = Paths.get(uploadDir).toAbsolutePath().normalize();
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
        entity.setMimeType(file.getContentType());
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

        Path dir;
        try {
            dir = Paths.get(path.trim()).toAbsolutePath().normalize();
        } catch (RuntimeException e) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "路径非法");
        }
        if (!Files.exists(dir)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "路径不存在");
        }
        if (!Files.isDirectory(dir)) {
            throw new BusinessException(ResultCode.PARAM_INVALID, "路径不是目录");
        }

        List<FileBrowseEntry> entries = new ArrayList<>();
        boolean truncated = false;
        try (DirectoryStream<Path> stream = Files.newDirectoryStream(dir)) {
            List<Path> dirs = new ArrayList<>();
            for (Path child : stream) {
                try {
                    if (!Files.isDirectory(child)) {
                        continue;
                    }
                } catch (SecurityException ignored) {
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

        Path parent = dir.getParent();
        return new FileBrowseData(
                dir.toString(),
                parent == null ? null : parent.toString(),
                entries,
                truncated);
    }

    /** 根列表：Windows 返回就绪盘符；Unix 返回 {@code /}。 */
    private FileBrowseData listRoots() {
        List<FileBrowseEntry> entries = new ArrayList<>();
        File[] roots = File.listRoots();
        if (roots != null) {
            for (File root : roots) {
                if (!root.exists()) {
                    continue;
                }
                String name = root.getPath();
                // 去掉结尾分隔符，展示更干净（C:\ -> C:）
                String display = name.length() > 1 && (name.endsWith("\\") || name.endsWith("/"))
                        ? name.substring(0, name.length() - 1)
                        : name;
                entries.add(new FileBrowseEntry(display, root.getAbsolutePath(), true));
            }
        }
        entries.sort(Comparator.comparing(FileBrowseEntry::getPath));
        return new FileBrowseData("", null, entries, false);
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new BusinessException(ResultCode.UNAUTHORIZED);
        }
    }
}