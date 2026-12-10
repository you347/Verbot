package com.verbot.site.dto.request;

/**
 * 发布站点请求（POST /api/v1/sites）。
 *
 * @param taskId    来源任务 ID（必须属于当前用户）
 * @param name      站点名称（1~100 字；缺省用任务标题）
 * @param entryPath 入口相对路径；缺省 index.html
 */
public record SiteCreateRequest(
        Long taskId,
        String name,
        String entryPath) {
}
