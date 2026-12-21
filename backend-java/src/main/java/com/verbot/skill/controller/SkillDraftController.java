package com.verbot.skill.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.skill.dto.response.SkillDraftItem;
import com.verbot.skill.service.SkillDraftService;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

/**
 * 技能草案审核 API（LA-3 / LA-12；需登录，owner-only）。
 *
 * <ul>
 *   <li>{@code GET /api/v1/skill-drafts?status=pending}</li>
 *   <li>{@code POST /api/v1/skill-drafts/{id}/approve} → 生成 skills + agent_skills</li>
 *   <li>{@code POST /api/v1/skill-drafts/{id}/reject} → 不生成技能</li>
 * </ul>
 */
@RestController
@RequestMapping("/api/v1/skill-drafts")
public class SkillDraftController {

    private final SkillDraftService skillDraftService;

    public SkillDraftController(SkillDraftService skillDraftService) {
        this.skillDraftService = skillDraftService;
    }

    @GetMapping
    public ApiResponse<List<SkillDraftItem>> list(
            @RequestParam(value = "status", required = false, defaultValue = "pending") String status) {
        return ApiResponse.ok(skillDraftService.listDrafts(status));
    }

    @PostMapping("/{id}/approve")
    public ApiResponse<SkillDraftItem> approve(@PathVariable("id") long id) {
        return ApiResponse.ok(skillDraftService.approve(id));
    }

    @PostMapping("/{id}/reject")
    public ApiResponse<SkillDraftItem> reject(@PathVariable("id") long id) {
        return ApiResponse.ok(skillDraftService.reject(id));
    }
}
