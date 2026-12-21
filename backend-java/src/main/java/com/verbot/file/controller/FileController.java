package com.verbot.file.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.file.dto.response.FileBrowseData;
import com.verbot.file.dto.response.FileUploadData;
import com.verbot.file.dto.response.WorkspaceFileContentData;
import com.verbot.file.dto.response.WorkspaceFileListData;
import com.verbot.file.dto.response.WorkspaceFilePreviewData;
import com.verbot.file.dto.response.WorkspaceFileTicketData;
import com.verbot.file.service.FileService;
import com.verbot.file.service.WorkspacePreviewTokenService;
import com.verbot.file.service.WorkspaceRawFile;
import com.verbot.file.support.FileTypePolicy;

import cn.dev33.satoken.exception.NotLoginException;
import cn.dev33.satoken.stp.StpUtil;

import org.springframework.core.io.FileSystemResource;
import org.springframework.core.io.Resource;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RequestPart;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.web.util.UriUtils;

import java.nio.charset.StandardCharsets;

/**
 * 文件模块接口，路径与 {@code contracts/openapi/java-api.yaml}「十七、文件上传接口」一致。
 *
 * <p>鉴权：需登录（{@code SaTokenConfig} 仅放行 {@code /api/v1/auth/**} 等）；
 * 未登录返回 40101。</p>
 *
 * <p>2026-12-10 新增（右侧栏文件标签）：工作区目录浏览 / 文本读取 / 原始字节 /
 * Office 预览 / iframe 预览票据。归属校验统一在 {@code WorkspaceFileAccess}。</p>
 */
@RestController
@RequestMapping("/api/v1/files")
public class FileController {

    private final FileService fileService;

    private final WorkspacePreviewTokenService previewTokenService;

    public FileController(FileService fileService,
                          WorkspacePreviewTokenService previewTokenService) {
        this.fileService = fileService;
        this.previewTokenService = previewTokenService;
    }

    /**
     * 上传任务附件（multipart/form-data，字段名 {@code file}）。
     *
     * <p>文件为空 → 40001；超出大小限制 → 40001（由 {@code GlobalExceptionHandler} 兜底）；
     * 成功返回 uploaded_files.id 与服务端绝对路径。</p>
     */
    @PostMapping(value = "/upload", consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ApiResponse<FileUploadData> upload(@RequestPart("file") MultipartFile file) {
        return ApiResponse.ok(fileService.upload(file));
    }

    /**
     * 浏览服务端本地目录（**仅返回子目录**），供前端「工作区路径选择器」使用。
     *
     * <p>{@code path} 省略或为空 → 返回根列表（Windows 盘符 / Unix {@code /}）。
     * 路径不存在或不是目录 → 40001。</p>
     */
    @GetMapping("/browse")
    public ApiResponse<FileBrowseData> browse(
            @RequestParam(value = "path", required = false) String path) {
        return ApiResponse.ok(fileService.browse(path));
    }

    /** 列出任务工作区目录（文件 + 目录；相对路径）。 */
    @GetMapping("/workspace/list")
    public ApiResponse<WorkspaceFileListData> listWorkspace(
            @RequestParam("task_id") long taskId,
            @RequestParam(value = "path", required = false) String path) {
        return ApiResponse.ok(fileService.listWorkspaceFiles(taskId, path));
    }

    /** 读取工作区文本文件（512KB 上限；二进制返回 binary=true）。 */
    @GetMapping("/workspace/content")
    public ApiResponse<WorkspaceFileContentData> workspaceContent(
            @RequestParam("task_id") long taskId,
            @RequestParam("path") String path) {
        return ApiResponse.ok(fileService.readWorkspaceContent(taskId, path));
    }

    /** 工作区文件原始字节（图片/PDF/下载；前端可用 blob 或公开票据 URL）。 */
    @GetMapping("/workspace/raw")
    public ResponseEntity<Resource> workspaceRaw(
            @RequestParam("task_id") long taskId,
            @RequestParam("path") String path,
            @RequestParam(value = "download", required = false) String download) {
        WorkspaceRawFile raw = fileService.resolveWorkspaceRaw(taskId, path);
        // P1（L-03）：白名单外的类型（html/svg/未知二进制…）一律按附件下载，
        // 不允许在 API 源上 inline 渲染；白名单内也要显式声明 octet-stream 以外的类型。
        boolean inlineSafe = FileTypePolicy.inlineAllowed(raw.contentType());
        boolean attachment = "1".equals(download) || !inlineSafe;
        String disposition = (attachment ? "attachment" : "inline")
                + "; filename*=UTF-8''" + UriUtils.encode(raw.fileName(), StandardCharsets.UTF_8);
        return ResponseEntity.ok()
                .contentType(MediaType.parseMediaType(attachment
                        ? MediaType.APPLICATION_OCTET_STREAM_VALUE : raw.contentType()))
                .header(HttpHeaders.CONTENT_DISPOSITION, disposition)
                .header("X-Content-Type-Options", "nosniff")
                .cacheControl(CacheControl.noStore())
                .body(new FileSystemResource(raw.path()));
    }

    /** docx/xlsx 结构化预览（其它类型 40001）。 */
    @GetMapping("/workspace/preview")
    public ApiResponse<WorkspaceFilePreviewData> workspacePreview(
            @RequestParam("task_id") long taskId,
            @RequestParam("path") String path) {
        return ApiResponse.ok(fileService.previewWorkspaceOffice(taskId, path));
    }

    /**
     * 换取工作区预览票据（iframe 无法带 Bearer 头，用票据走公开渲染入口）。
     *
     * <p>票据绑定当前用户与任务，默认 30 分钟有效（前端到期前自动换票）；
     * HTML 的相对资源可直接加载。</p>
     */
    @GetMapping("/workspace/ticket")
    public ApiResponse<WorkspaceFileTicketData> workspaceTicket(
            @RequestParam("task_id") long taskId) {
        long userId = requireLoginUserId();
        // 校验任务归属（不存在/越权 40401），再签发
        fileService.listWorkspaceFiles(taskId, "");
        return ApiResponse.ok(previewTokenService.issue(userId, taskId));
    }

    private long requireLoginUserId() {
        try {
            return StpUtil.getLoginIdAsLong();
        } catch (NotLoginException e) {
            throw new com.verbot.common.exception.BusinessException(
                    com.verbot.common.api.ResultCode.UNAUTHORIZED);
        }
    }
}
