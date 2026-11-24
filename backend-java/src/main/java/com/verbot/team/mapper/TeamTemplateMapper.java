package com.verbot.team.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.team.entity.TeamTemplate;

/**
 * 团队模板数据访问，表 {@code team_templates}（WB-19）。
 *
 * <p>查询一律由 Service 层以 {@code user_id} + {@code is_deleted=0} 过滤（owner-only）。</p>
 */
public interface TeamTemplateMapper extends BaseMapper<TeamTemplate> {
}