package com.verbot.autonomy.goal.controller;

import com.verbot.autonomy.goal.dto.AutonomyGoalCreateRequest;
import com.verbot.autonomy.goal.dto.AutonomyGoalListData;
import com.verbot.autonomy.goal.dto.AutonomyGoalPatchRequest;
import com.verbot.autonomy.goal.dto.AutonomyGoalView;
import com.verbot.autonomy.goal.service.AutonomyGoalService;
import com.verbot.common.api.ApiResponse;

import cn.dev33.satoken.stp.StpUtil;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PatchMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * Autonomy 目标用户接口（K-J1；{@code contracts/openapi/java-api.yaml} autonomy 路径）。
 *
 * <p>端点：</p>
 * <ul>
 *   <li>GET   /api/v1/autonomy/goals             当前用户目标列表</li>
 *   <li>POST  /api/v1/autonomy/goals             创建目标</li>
 *   <li>GET   /api/v1/autonomy/goals/{id}        目标详情</li>
 *   <li>PATCH /api/v1/autonomy/goals/{id}        更新（含 pause/resume/achieved/abandoned）</li>
 * </ul>
 *
 * <p>归属只取 JWT {@code user_id}；不存在/越权统一 404。路径 id、limit、cursor 以字符串
 * 接收并在服务层校验，保证非法值返回 400（而非框架类型转换 500）。</p>
 */
@RestController
@RequestMapping("/api/v1/autonomy/goals")
public class AutonomyGoalController {

    private final AutonomyGoalService goalService;

    public AutonomyGoalController(AutonomyGoalService goalService) {
        this.goalService = goalService;
    }

    @GetMapping
    public ApiResponse<AutonomyGoalListData> list(
            @RequestParam(value = "status", required = false) String status,
            @RequestParam(value = "limit", required = false) String limit,
            @RequestParam(value = "cursor", required = false) String cursor) {
        return ApiResponse.ok(goalService.list(currentUserId(), status, limit, cursor));
    }

    @PostMapping
    public ApiResponse<AutonomyGoalView> create(
            @Valid @RequestBody AutonomyGoalCreateRequest request) {
        return ApiResponse.ok(goalService.create(currentUserId(), request));
    }

    @GetMapping("/{id}")
    public ApiResponse<AutonomyGoalView> get(@PathVariable("id") String id) {
        return ApiResponse.ok(goalService.get(currentUserId(), id));
    }

    @PatchMapping("/{id}")
    public ApiResponse<AutonomyGoalView> patch(@PathVariable("id") String id,
                                               @RequestBody AutonomyGoalPatchRequest request) {
        return ApiResponse.ok(goalService.patch(currentUserId(), id, request));
    }

    /** 当前登录用户（SaTokenConfig 已对 /api/v1/** 做登录校验）。 */
    private static long currentUserId() {
        return StpUtil.getLoginIdAsLong();
    }
}