package com.verbot.model.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.model.entity.Model;

/**
 * 模型数据访问，表 {@code models}。
 *
 * <p>查询一律由 Service 层以 {@code user_id} 过滤（多用户隔离）；由
 * {@code @MapperScan("com.verbot.**.mapper")} 统一扫描注册。</p>
 */
public interface ModelMapper extends BaseMapper<Model> {
}
