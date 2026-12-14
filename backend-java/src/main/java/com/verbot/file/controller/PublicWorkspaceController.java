package com.verbot.file.controller;

import com.verbot.common.exception.BusinessException;
import com.verbot.file.service.WorkspaceFileAccess;
import com.verbot.file.service.WorkspacePreviewTokenService;
import com.verbot.task.entity.Task;

import jakarta.servlet.http.HttpServletRequest;

import org.springframework.core.io.FileSystemResource;
import org.springframework.core.io.Resource;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.web.util.UriUtils;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;

/**
 * 工作区文件公开渲染入口（iframe 用，无 Authorization 头）。
 *
 * <p>鉴权来自 {@link WorkspacePreviewTokenService} 的 HMAC 票据；只允许读取票据
 * 绑定任务的工作区，路径穿越/符号链接越界沿用 {@link WorkspaceFileAccess} 的校验。</p>
 *
 * <p>为什么不用 blob URL：HTML 里的相对 css/js/图片需要同目录解析，只有真实 URL
 * 才能让整套静态资源可用。</p>
 */
@RestController
public class PublicWorkspaceController {

    private static final String PREFIX = "/api/v1/public-workspace/";

    /**
     * Agent 生成 HTML 的沙箱 CSP：允许脚本/表单/弹窗运行，但不授予同源身份
     * （无 allow-same-origin），页面处于不透明源，无法读取主站 Cookie/存储或借同源凭证调用 API。
     */
    private static final String SANDBOX_CSP =
            "sandbox allow-scripts allow-forms allow-modals allow-popups allow-downloads";

    private final WorkspacePreviewTokenService tokenService;

    private final WorkspaceFileAccess fileAccess;

    public PublicWorkspaceController(WorkspacePreviewTokenService tokenService,
                                     WorkspaceFileAccess fileAccess) {
        this.tokenService = tokenService;
        this.fileAccess = fileAccess;
    }

    @GetMapping({"/api/v1/public-workspace/{token}", "/api/v1/public-workspace/{token}/**"})
    public ResponseEntity<Resource> serve(@PathVariable String token,
                                          HttpServletRequest request) {
        long[] claims;
        try {
            claims = tokenService.verify(token);
        } catch (BusinessException e) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN, e.getMessage());
        }
        long userId = claims[0];
        long taskId = claims[1];

        Task task;
        Path root;
        try {
            task = fileAccess.requireTask(taskId);
            if (task.getUserId() == null || task.getUserId() != userId) {
                throw new ResponseStatusException(HttpStatus.FORBIDDEN, "无权访问该工作区");
            }
            root = fileAccess.workspaceRoot(task);
        } catch (BusinessException e) {
            throw new ResponseStatusException(
                    e.getCode() == com.verbot.common.api.ResultCode.NOT_FOUND.getCode()
                            ? HttpStatus.NOT_FOUND : HttpStatus.FORBIDDEN,
                    e.getMessage());
        }

        String uri = request.getRequestURI();
        String prefix = PREFIX + token;
        String rest = uri.length() > prefix.length() ? uri.substring(prefix.length()) : "";
        String relative;
        try {
            relative = UriUtils.decode(rest, StandardCharsets.UTF_8);
        } catch (IllegalArgumentException e) {
            throw new ResponseStatusException(HttpStatus.BAD_REQUEST, "路径非法");
        }
        relative = relative.replace('\\', '/');
        while (relative.startsWith("/")) {
            relative = relative.substring(1);
        }

        Path file;
        try {
            if (relative.isEmpty()) {
                file = indexOrNull(root);
            } else {
                Path candidate = fileAccess.resolve(root, relative, false);
                file = Files.isDirectory(candidate) ? indexOrNull(candidate) : candidate;
            }
        } catch (BusinessException e) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, e.getMessage());
        }
        if (file == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "未找到可预览的 index.html");
        }

        boolean download = "1".equals(request.getParameter("download"));
        String contentType = download
                ? MediaType.APPLICATION_OCTET_STREAM_VALUE
                : fileAccess.contentType(file);
        String fileName = file.getFileName() == null ? "file" : file.getFileName().toString();
        String disposition = (download ? "attachment" : "inline")
                + "; filename*=UTF-8''"
                + UriUtils.encode(fileName, StandardCharsets.UTF_8);

        return ResponseEntity.ok()
                .contentType(MediaType.parseMediaType(contentType))
                .header(HttpHeaders.CONTENT_DISPOSITION, disposition)
                .header("X-Content-Type-Options", "nosniff")
                .header("Content-Security-Policy", SANDBOX_CSP)
                .cacheControl(CacheControl.noStore())
                .body(new FileSystemResource(file));
    }

    /** 目录默认入口：index.html；不存在返回 null（不伪造目录列表）。 */
    private Path indexOrNull(Path dir) {
        Path index = dir.resolve("index.html");
        if (!Files.isRegularFile(index)) {
            return null;
        }
        try {
            Path realIndex = index.toRealPath();
            if (realIndex.startsWith(dir.toRealPath())) {
                return realIndex;
            }
        } catch (Exception ignored) {
            return null;
        }
        return null;
    }
}
