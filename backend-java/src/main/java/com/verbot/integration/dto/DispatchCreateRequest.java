package com.verbot.integration.dto;

/**
 * 派发请求（POST /api/v1/integrations/dispatch）。
 *
 * @param taskId  来源任务 ID（必须属于当前用户）
 * @param target  kwey / daymind
 * @param title   派发标题（1~80 字）
 * @param content 内容摘要（≤4000 字，可空）
 */
public record DispatchCreateRequest(
        Long taskId,
        String target,
        String title,
        String content) {
}
