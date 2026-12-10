package com.verbot.file.dto.response;

import java.util.List;

/**
 * 工作区目录列表（GET /api/v1/files/workspace/list）。
 *
 * @param path        当前相对路径（根为空串）
 * @param parentPath  上一级相对路径；根为 null
 * @param entries     目录项（目录在前、名称升序）
 * @param truncated   是否因单层上限被截断
 */
public record WorkspaceFileListData(
        String path,
        String parentPath,
        List<WorkspaceFileEntry> entries,
        Boolean truncated) {
}
