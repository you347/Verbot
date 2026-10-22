package com.verbot.file.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.file.dto.response.FileBrowseData;
import com.verbot.file.dto.response.FileUploadData;
import com.verbot.file.service.FileService;

import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RequestPart;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;

/**
 * 文件模块接口，路径与 {@code contracts/openapi/java-api.yaml}「十七、文件上传接口」严格一致。
 *
 * <p>鉴权：需登录（{@code SaTokenConfig} 仅放行 {@code /api/v1/auth/**} 等）；
 * 未登录返回 40101。</p>
 */
@RestController
@RequestMapping("/api/v1/files")
public class FileController {

    private final FileService fileService;

    public FileController(FileService fileService) {
        this.fileService = fileService;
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
}