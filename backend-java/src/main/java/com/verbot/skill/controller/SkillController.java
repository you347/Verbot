package com.verbot.skill.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.skill.dto.response.SkillDetail;
import com.verbot.skill.dto.response.SkillListItem;
import com.verbot.skill.service.SkillService;

import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestPart;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;

import java.util.List;

/**
 * Skill 模块接口，路径与 {@code contracts/openapi/java-api.yaml} 第六节一致。
 *
 * <p>鉴权：需登录（{@code SaTokenConfig} 统一拦截 {@code /api/v1/**}）。</p>
 *
 * <p>2026-12-12：新增 {@code POST /api/v1/skills}（multipart 上传 SKILL.md/.skill/.zip）
 * 与 {@code DELETE /api/v1/skills/{skill_id}}，供「插件市场 → 技能」上架/下架。</p>
 */
@RestController
@RequestMapping("/api/v1/skills")
public class SkillController {

    private final SkillService skillService;

    public SkillController(SkillService skillService) {
        this.skillService = skillService;
    }

    /** GET /api/v1/skills —— 技能列表。 */
    @GetMapping
    public ApiResponse<List<SkillListItem>> list() {
        return ApiResponse.ok(skillService.list());
    }

    /** GET /api/v1/skills/{skill_id} —— Skill 详情（含参数定义）。 */
    @GetMapping("/{skill_id}")
    public ApiResponse<SkillDetail> getDetail(@PathVariable("skill_id") long skillId) {
        return ApiResponse.ok(skillService.getDetail(skillId));
    }

    /**
     * POST /api/v1/skills —— 上传技能（multipart，字段名 {@code file}）。
     *
     * <p>接受 {@code .md}/{@code .skill} 或含根级 SKILL.md 的 {@code .zip}；
     * 解析失败/超限一律 40001，不落库。</p>
     */
    @PostMapping(consumes = MediaType.MULTIPART_FORM_DATA_VALUE)
    public ApiResponse<SkillDetail> create(@RequestPart("file") MultipartFile file) {
        return ApiResponse.ok(skillService.createFromUpload(file));
    }

    /** DELETE /api/v1/skills/{skill_id} —— 删除技能并解绑所有 Agent。 */
    @DeleteMapping("/{skill_id}")
    public ApiResponse<Void> delete(@PathVariable("skill_id") long skillId) {
        skillService.delete(skillId);
        return ApiResponse.ok(null);
    }
}
