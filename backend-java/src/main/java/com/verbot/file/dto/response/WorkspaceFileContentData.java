package com.verbot.file.dto.response;

/**
 * 工作区文本文件内容（GET /api/v1/files/workspace/content）。
 *
 * @param path       相对路径
 * @param name       文件名
 * @param sizeBytes  实际字节数
 * @param content    文本内容（{@code binary=true} 时为空串）
 * @param truncated  是否因字节上限被截断
 * @param binary     是否判定为二进制（不返回内容，前端改用 raw/预览）
 */
public record WorkspaceFileContentData(
        String path,
        String name,
        Long sizeBytes,
        String content,
        Boolean truncated,
        Boolean binary) {
}
