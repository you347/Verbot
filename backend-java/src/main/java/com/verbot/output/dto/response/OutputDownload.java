package com.verbot.output.dto.response;

import java.nio.file.Path;

/**
 * 下载准备结果（内部传输用，对应 {@code GET /api/v1/outputs/{output_id}/download}）。
 *
 * <p>文件解析规则与文本预览共用：快照优先，否则用登记时的绝对路径。</p>
 *
 * @param path 实际要读取的文件路径
 * @param fileName 对外下载文件名（库中 file_name，缺失时退回磁盘文件名）
 * @param contentType MIME 类型（未知为 application/octet-stream）
 * @param size 文件字节数
 * @param fromSnapshot 是否来自版本快照
 */
public record OutputDownload(
        Path path,
        String fileName,
        String contentType,
        long size,
        boolean fromSnapshot) {
}
