package com.verbot.integration.dto;

/**
 * 只读终端执行请求（POST /api/v1/terminal/exec）。
 *
 * <p>工作区由 {@code taskId} 在服务端解析（不信任前端传路径）。</p>
 *
 * @param taskId     任务 ID（必须属于当前用户）
 * @param command    命令（1~2000 字符）
 * @param timeoutS   超时秒数（1~120）
 */
public record TerminalExecRequest(
        Long taskId,
        String command,
        Integer timeoutS) {
}
