package com.verbot.project.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.project.entity.Project;

/**
 * 项目数据访问，表 {@code projects}（2026-12-11）。
 *
 * <p>软删由查询显式带 {@code deleted_at IS NULL}，不使用全局逻辑删除。</p>
 */
public interface ProjectMapper extends BaseMapper<Project> {
}
