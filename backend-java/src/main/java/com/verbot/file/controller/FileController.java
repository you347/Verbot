package com.verbot.file.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.file.dto.response.FileUploadData;
import com.verbot.file.service.FileService;

import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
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
}