package com.verbot.autonomy.outbox.controller;

import com.verbot.autonomy.outbox.dto.AutonomyOutboxListData;
import com.verbot.autonomy.outbox.service.AutonomyOutboxService;
import com.verbot.common.api.ApiResponse;

import cn.dev33.satoken.stp.StpUtil;

import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/**
 * Autonomy 投递箱用户接口（K-J2；{@code contracts/openapi/java-api.yaml} autonomy outbox 路径）。
 *
 * <ul>
 *   <li>GET /api/v1/autonomy/outbox?status=  当前用户主动消息历史</li>
 * </ul>
 *
 * <p>归属只取 JWT {@code user_id}；公共视图不含 {@code user_id/dedupe_key} 等内部字段，
 * {@code body} 为用户本人内容可返回。路径 limit/cursor 以字符串接收并在服务层校验，
 * 保证非法值返回 400（而非框架类型转换 500）。</p>
 */
@RestController
@RequestMapping("/api/v1/autonomy/outbox")
public class AutonomyOutboxController {

    private final AutonomyOutboxService outboxService;

    public AutonomyOutboxController(AutonomyOutboxService outboxService) {
        this.outboxService = outboxService;
    }

    @GetMapping
    public ApiResponse<AutonomyOutboxListData> list(
            @RequestParam(value = "status", required = false) String status,
            @RequestParam(value = "limit", required = false) String limit,
            @RequestParam(value = "cursor", required = false) String cursor) {
        return ApiResponse.ok(outboxService.list(currentUserId(), status, limit, cursor));
    }

    /** 当前登录用户（SaTokenConfig 已对 /api/v1/** 做登录校验）。 */
    private static long currentUserId() {
        return StpUtil.getLoginIdAsLong();
    }
}