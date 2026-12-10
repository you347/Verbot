package com.verbot.site.service;

import com.verbot.site.dto.request.SiteCreateRequest;
import com.verbot.site.dto.response.SiteItem;
import com.verbot.site.entity.DeployedSite;

import java.util.List;

/**
 * 工作区静态站点发布服务。
 *
 * <p>边界：不复制文件；只登记 token 与工作区路径的只读映射。公开访问由
 * {@code PublicSiteController} 按 token 读取，路径校验复用 {@code WorkspaceFileAccess}。</p>
 */
public interface SiteService {

    /** 发布当前用户某个任务的工作区目录。 */
    SiteItem create(SiteCreateRequest request);

    /** 列出当前用户的站点（可按任务过滤）。 */
    List<SiteItem> list(Long taskId);

    /** 软删除站点（owner-only；不存在/越权 40401）。 */
    void delete(long siteId);

    /** 公开访问按 token 查找（active + 未删除）；不存在 40401。 */
    DeployedSite requireByToken(String token);
}
