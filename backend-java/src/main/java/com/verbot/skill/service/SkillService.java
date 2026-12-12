package com.verbot.skill.service;

import com.verbot.skill.dto.response.SkillDetail;
import com.verbot.skill.dto.response.SkillListItem;

import org.springframework.web.multipart.MultipartFile;

import java.util.List;

/**
 * Skill 服务接口（目录 + 用户上传/删除）。
 *
 * <p>用途：内置 Skill 列表与参数定义的查询，对应表 {@code skills}（{@code seed.sql} 预置），
 * 以及 2026-12-12 追加的技能上架/下架（{@code POST/DELETE /api/v1/skills}）。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} 第六节（tag: skill）。</p>
 *
 * <p>说明：技能为全局目录，不区分用户，故查询不带 {@code user_id} 过滤。</p>
 */
public interface SkillService {

    /** 内置 Skill 列表。 */
    List<SkillListItem> list();

    /** 单个 Skill 详情（含 parameters 参数定义）；不存在抛 40401。 */
    SkillDetail getDetail(long skillId);

    /**
     * 上传技能（{@code .md}/{@code .skill} 文本或含根级 SKILL.md 的 {@code .zip}）。
     *
     * <p>解析 YAML frontmatter（name/description/trigger/constraints/tools），正文作为 workflow；
     * skill_code 由名称 slug 化并唯一化。文件不落盘，只入库 skills 表。</p>
     */
    SkillDetail createFromUpload(MultipartFile file);

    /** 删除技能（同时解绑 {@code agent_skills}）；不存在抛 40401。 */
    void delete(long skillId);
}
