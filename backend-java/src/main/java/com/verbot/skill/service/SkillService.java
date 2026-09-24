package com.verbot.skill.service;

import org.springframework.stereotype.Service;

/**
 * Skill 模块服务（空骨架）。
 *
 * <p>用途：承载内置 Skill 的只读查询，对应表 {@code skills}（skill_code / name / description /
 * parameters / phase / is_active）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第六节（tag: skill）；
 * {@code database/schema.sql} skills 表。</p>
 *
 * <p>TODO(P1)：实现 list / getDetail。本模块只读，不提供任何写入接口。
 * 本文件为骨架，未包含任何方法或伪造数据。</p>
 */
@Service
public class SkillService {
}