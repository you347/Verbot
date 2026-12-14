package com.verbot.site.controller;

import com.verbot.common.exception.BusinessException;
import com.verbot.file.service.WorkspaceFileAccess;
import com.verbot.site.entity.DeployedSite;
import com.verbot.site.service.SiteService;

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
 * 已发布站点的公开访问入口（无登录；token 即凭据）。
 *
 * <p>只读服务站点工作区目录：根路径回落到发布时的入口文件，目录回落到 index.html；
 * 路径穿越/符号链接越界沿用 {@link WorkspaceFileAccess} 的校验。</p>
 */
@RestController
public class PublicSiteController {

    private static final String PREFIX = "/api/v1/public-sites/";

    /**
     * Agent 生成 HTML 的沙箱 CSP：允许脚本/表单/弹窗运行，但不授予同源身份
     * （无 allow-same-origin），页面处于不透明源，无法读取主站 Cookie/存储或借同源凭证调用 API。
     */
    private static final String SANDBOX_CSP =
            "sandbox allow-scripts allow-forms allow-modals allow-popups allow-downloads";

    private final SiteService siteService;

    private final WorkspaceFileAccess fileAccess;

    public PublicSiteController(SiteService siteService, WorkspaceFileAccess fileAccess) {
        this.siteService = siteService;
        this.fileAccess = fileAccess;
    }

    @GetMapping({"/api/v1/public-sites/{token}", "/api/v1/public-sites/{token}/**"})
    public ResponseEntity<Resource> serve(@PathVariable String token,
                                          HttpServletRequest request) {
        DeployedSite site;
        Path root;
        try {
            site = siteService.requireByToken(token);
            root = fileAccess.requireDirectory(site.getWorkspacePath());
        } catch (BusinessException e) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, e.getMessage());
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
        if (relative.isEmpty()) {
            relative = site.getEntryPath();
        }

        Path file;
        try {
            Path candidate = fileAccess.resolve(root, relative, false);
            file = Files.isDirectory(candidate) ? indexOrNull(candidate) : candidate;
        } catch (BusinessException e) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, e.getMessage());
        }
        if (file == null) {
            throw new ResponseStatusException(HttpStatus.NOT_FOUND, "未找到 index.html");
        }

        boolean download = "1".equals(request.getParameter("download"));
        String contentType = download
                ? MediaType.APPLICATION_OCTET_STREAM_VALUE
                : fileAccess.contentType(file);
        String fileName = file.getFileName() == null ? "file" : file.getFileName().toString();
        String disposition = (download ? "attachment" : "inline")
                + "; filename*=UTF-8''" + UriUtils.encode(fileName, StandardCharsets.UTF_8);

        return ResponseEntity.ok()
                .contentType(MediaType.parseMediaType(contentType))
                .header(HttpHeaders.CONTENT_DISPOSITION, disposition)
                .header("X-Content-Type-Options", "nosniff")
                .header("Content-Security-Policy", SANDBOX_CSP)
                .cacheControl(CacheControl.noStore())
                .body(new FileSystemResource(file));
    }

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
