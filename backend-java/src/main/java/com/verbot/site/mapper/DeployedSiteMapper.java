package com.verbot.site.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.site.entity.DeployedSite;

/**
 * 站点数据访问，表 {@code deployed_sites}。查询一律由 Service 层按 {@code user_id} 过滤。
 */
public interface DeployedSiteMapper extends BaseMapper<DeployedSite> {
}
