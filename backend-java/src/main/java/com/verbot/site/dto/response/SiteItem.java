package com.verbot.site.dto.response;

import java.time.LocalDateTime;

/**
 * 已发布站点（列表/创建响应）。
 *
 * @param id         站点 ID
 * @param taskId     来源任务 ID
 * @param name       站点名称
 * @param entryPath  入口相对路径
 * @param url        同源访问路径（{@code /api/v1/public-sites/{token}/}）
 * @param status     active / paused
 * @param createdAt  创建时间
 */
public record SiteItem(
        Long id,
        Long taskId,
        String name,
        String entryPath,
        String url,
        String status,
        LocalDateTime createdAt) {
}
