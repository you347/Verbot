package com.verbot.file.service;

import com.verbot.file.dto.response.FileUploadData;

import org.springframework.web.multipart.MultipartFile;

/**
 * 文件上传服务，路径与 {@code contracts/openapi/java-api.yaml}「十七、文件上传接口」一致。
 *
 * <p>职责：把用户上传的附件落盘到本地可配置目录并登记 {@code uploaded_files} 表，
 * 返回服务端绝对路径供任务附件引用。多用户隔离：按 {@code user_id} 分子目录并写入归属。</p>
 */
public interface FileService {

    /**
     * 为当前登录用户保存上传文件。
     *
     * <p>文件为空 → 40001；落盘失败 → 50001。成功返回 {@link FileUploadData}
     * （含 uploaded_files.id 与服务端绝对路径）。</p>
     */
    FileUploadData upload(MultipartFile file);
}