package com.verbot.auth.mapper;

import com.baomidou.mybatisplus.core.mapper.BaseMapper;
import com.verbot.auth.entity.User;

/**
 * 用户表 Mapper。
 *
 * <p>用途：users 表的 MyBatis-Plus 数据访问入口。</p>
 *
 * <p>说明：由 {@code VerbotApplication} 上的 {@code @MapperScan("com.verbot.**.mapper")} 统一扫描注册，
 * 无需在接口上再加 {@code @Mapper}。继承 {@link BaseMapper} 即获得参数化 CRUD 能力，
 * 复杂查询在对应模块用 Wrapper 或 XML 实现（禁止字符串拼接 SQL）。</p>
 *
 * <p>安全约束：所有查询必须带 user_id 条件做多用户隔离（doc/安全沙箱设计.md §六 多用户数据隔离）。</p>
 */
public interface UserMapper extends BaseMapper<User> {
}