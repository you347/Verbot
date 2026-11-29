package com.verbot.autonomy.center.controller;

import com.verbot.autonomy.center.dto.AutonomyOverviewView;
import com.verbot.autonomy.center.dto.AutonomyPauseAllData;
import com.verbot.autonomy.center.service.AutonomyCenterService;
import com.verbot.common.api.ApiResponse;

import cn.dev33.satoken.stp.StpUtil;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * Autonomy Center 用户接口（K-02；{@code contracts/openapi/java-api.yaml} autonomy 段落）。
 *
 * <ul>
 *   <li>GET  /api/v1/autonomy/overview    目标/待审核/Outbox/策略聚合（只读）</li>
 *   <li>POST /api/v1/autonomy/pause-all   暂停全部自主能力（幂等）</li>
 *   <li>POST /api/v1/autonomy/resume-all  恢复自主能力（幂等，不补跑）</li>
 * </ul>
 *
 * <p>归属只取 JWT {@code user_id}（SaTokenConfig 已对 {@code /api/v1/**} 做登录校验）；
 * 三个端点都不接受目标 id，因此没有可枚举的越权对象——跨用户隔离由 SQL 的
 * {@code user_id} 条件保证。</p>
 */
@RestController
@RequestMapping("/api/v1/autonomy")
public class AutonomyCenterController {

    private final AutonomyCenterService centerService;

    public AutonomyCenterController(AutonomyCenterService centerService) {
        this.centerService = centerService;
    }

    @GetMapping("/overview")
    public ApiResponse<AutonomyOverviewView> overview() {
        return ApiResponse.ok(centerService.overview(currentUserId()));
    }

    @PostMapping("/pause-all")
    public ApiResponse<AutonomyPauseAllData> pauseAll() {
        return ApiResponse.ok(centerService.pauseAll(currentUserId()));
    }

    @PostMapping("/resume-all")
    public ApiResponse<AutonomyPauseAllData> resumeAll() {
        return ApiResponse.ok(centerService.resumeAll(currentUserId()));
    }

    /** 当前登录用户（SaTokenConfig 已对 /api/v1/** 做登录校验）。 */
    private static long currentUserId() {
        return StpUtil.getLoginIdAsLong();
    }
}
