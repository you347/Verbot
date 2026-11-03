package com.verbot.session.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.session.entity.Session;

/**
 * 会话数据访问，表 {@code sessions}（P4.5）。
 *
 * <p>查询一律由 Service 层以 {@code user_id} 过滤；软删字段未启用全局逻辑删除，
 * 由各查询显式带 {@code is_deleted = 0}。</p>
 */
public interface SessionMapper extends BaseMapper<Session> {
}