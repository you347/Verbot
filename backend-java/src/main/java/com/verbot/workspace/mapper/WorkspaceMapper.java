package com.verbot.workspace.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.workspace.entity.Workspace;

/**
 * 工作区数据访问，表 {@code workspaces}。
 *
 * <p>说明：由 {@code VerbotApplication} 上的 {@code @MapperScan("com.verbot.**.mapper")}
 * 统一扫描注册，无需在接口上再加 {@code @Mapper}。</p>
 *
 * <p>查询一律由 Service 层以 {@code user_id} + {@code is_deleted} 过滤（多用户隔离）。</p>
 */
public interface WorkspaceMapper extends BaseMapper<Workspace> {
}