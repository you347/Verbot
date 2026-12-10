package com.verbot.file.service;

import java.nio.file.Path;

/**
 * 工作区原始文件（二进制下载/内联渲染的解析结果）。
 *
 * @param path        工作区内真实路径
 * @param contentType 响应内容类型
 * @param fileName    文件名（下载时作为文件名）
 */
public record WorkspaceRawFile(Path path, String contentType, String fileName) {
}
