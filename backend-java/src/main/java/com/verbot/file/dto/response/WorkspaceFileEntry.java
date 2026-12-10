package com.verbot.file.dto.response;

import java.time.LocalDateTime;

/**
 * 工作区文件项（右栏「文件」浏览）。
 *
 * @param name        文件名（不含目录）
 * @param path        相对工作区根的正斜杠路径
 * @param isDir       是否目录
 * @param sizeBytes   文件字节数；目录为 null
 * @param modifiedAt  最后修改时间；读取失败为 null
 */
public record WorkspaceFileEntry(
        String name,
        String path,
        Boolean isDir,
        Long sizeBytes,
        LocalDateTime modifiedAt) {
}
