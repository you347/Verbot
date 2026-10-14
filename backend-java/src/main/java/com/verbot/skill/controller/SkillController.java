package com.verbot.skill.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.skill.dto.response.SkillDetail;
import com.verbot.skill.dto.response.SkillListItem;
import com.verbot.skill.service.SkillService;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/**
 * Skill 模块接口（只读），路径与 {@code contracts/openapi/java-api.yaml} 第六节严格一致。
 *
 * <p>鉴权：需登录（{@code SaTokenConfig} 统一拦截 {@code /api/v1/**}）。</p>
 */
@RestController
@RequestMapping("/api/v1/skills")
public class SkillController {

    private final SkillService skillService;

    public SkillController(SkillService skillService) {
        this.skillService = skillService;
    }

    /** GET /api/v1/skills —— 内置 Skill 列表。 */
    @GetMapping
    public ApiResponse<List<SkillListItem>> list() {
        return ApiResponse.ok(skillService.list());
    }

    /** GET /api/v1/skills/{skill_id} —— Skill 详情（含参数定义）。 */
    @GetMapping("/{skill_id}")
    public ApiResponse<SkillDetail> getDetail(@PathVariable("skill_id") long skillId) {
        return ApiResponse.ok(skillService.getDetail(skillId));
    }
}
