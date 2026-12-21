package com.verbot.skill.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.skill.dto.request.CallbackSkillDraftRequest;
import com.verbot.skill.service.SkillDraftService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 技能草案回调入口（LA-3 / LA-12）。
 *
 * <p>{@code POST /api/v1/callback/skill-drafts}；由既有 {@code InternalKeyInterceptor}
 * 校验 {@code X-Internal-Key}，不走 Sa-Token。响应 data 为新建草案 id（重复回调幂等返回已有 id）。</p>
 */
@RestController
@RequestMapping("/api/v1/callback/skill-drafts")
public class SkillDraftCallbackController {

    private final SkillDraftService skillDraftService;

    public SkillDraftCallbackController(SkillDraftService skillDraftService) {
        this.skillDraftService = skillDraftService;
    }

    @PostMapping
    public ApiResponse<Long> create(@Valid @RequestBody CallbackSkillDraftRequest request) {
        return ApiResponse.ok(skillDraftService.createFromCallback(request));
    }
}
