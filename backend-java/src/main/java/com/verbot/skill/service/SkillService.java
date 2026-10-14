package com.verbot.skill.service;

import com.verbot.skill.dto.response.SkillDetail;
import com.verbot.skill.dto.response.SkillListItem;

import java.util.List;

/**
 * Skill 服务接口（只读）。
 *
 * <p>用途：内置 Skill 列表与参数定义的查询，对应表 {@code skills}（{@code seed.sql} 预置）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第六节（tag: skill）。</p>
 *
 * <p>说明：技能为全局内置、只读，不区分用户，故查询不带 {@code user_id} 过滤；
 * 本模块不提供任何写入接口。</p>
 */
public interface SkillService {

    /** 内置 Skill 列表。 */
    List<SkillListItem> list();

    /** 单个 Skill 详情（含 parameters 参数定义）；不存在抛 40401。 */
    SkillDetail getDetail(long skillId);
}
