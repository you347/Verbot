package com.verbot.file.dto.response;

/**
 * 工作区预览票据（GET /api/v1/files/workspace/ticket）。
 *
 * <p>前端把 {@code base_url} 交给 iframe 渲染 HTML（相对资源按同目录解析）；
 * token 为 HMAC 签名的短时票据，只允许读取该任务工作区内的文件。</p>
 *
 * @param token     票据
 * @param baseUrl   预览根路径（形如 {@code /api/v1/public-workspace/{token}}）
 * @param expiresAt 过期时间（ISO 8601）
 */
public record WorkspaceFileTicketData(
        String token,
        String baseUrl,
        String expiresAt) {
}
