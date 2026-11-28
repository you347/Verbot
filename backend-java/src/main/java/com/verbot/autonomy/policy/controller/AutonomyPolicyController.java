package com.verbot.autonomy.policy.controller;

import com.verbot.autonomy.policy.dto.AutonomyPolicyPutRequest;
import com.verbot.autonomy.policy.dto.AutonomyPolicyView;
import com.verbot.autonomy.policy.service.AutonomyPolicyService;
import com.verbot.common.api.ApiResponse;

import cn.dev33.satoken.stp.StpUtil;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * Autonomy 用户策略接口（K-J2；{@code /api/v1/autonomy/policies}）。
 *
 * <ul>
 *   <li>GET /api/v1/autonomy/policies  当前用户 user 作用域策略（未配置返回默认）</li>
 *   <li>PUT /api/v1/autonomy/policies  新建或整体替换（单行，version 可选乐观锁）</li>
 * </ul>
 *
 * <p>归属只取 JWT {@code user_id}；本卡只实现 user scope（goal/agent scope 由后续卡）。</p>
 */
@RestController
@RequestMapping("/api/v1/autonomy/policies")
public class AutonomyPolicyController {

    private final AutonomyPolicyService policyService;

    public AutonomyPolicyController(AutonomyPolicyService policyService) {
        this.policyService = policyService;
    }

    @GetMapping
    public ApiResponse<AutonomyPolicyView> get() {
        return ApiResponse.ok(policyService.get(currentUserId()));
    }

    @PutMapping
    public ApiResponse<AutonomyPolicyView> put(
            @Valid @RequestBody AutonomyPolicyPutRequest request) {
        return ApiResponse.ok(policyService.put(currentUserId(), request));
    }

    /** 当前登录用户（SaTokenConfig 已对 /api/v1/** 做登录校验）。 */
    private static long currentUserId() {
        return StpUtil.getLoginIdAsLong();
    }
}