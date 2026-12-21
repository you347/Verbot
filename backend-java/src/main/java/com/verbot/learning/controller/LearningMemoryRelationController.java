package com.verbot.learning.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.learning.dto.CallbackMemoryRelationsExpandRequest;
import com.verbot.learning.dto.CallbackMemoryRelationsRequest;
import com.verbot.learning.dto.MemoryRelationsData;
import com.verbot.learning.dto.MemoryRelationsExpandData;
import com.verbot.learning.service.LearningMemoryRelationService;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * LA-13 可选图谱内部回调（路径属 {@code /api/v1/callback/**}，由
 * {@code InternalKeyInterceptor} 校验 {@code X-Internal-Key}，不走 Sa-Token）。
 *
 * <ul>
 *   <li>{@code POST /api/v1/callback/learning/memory-relations}：Reflect relations 写入；</li>
 *   <li>{@code POST /api/v1/callback/learning/memory-relations/expand}：召回 1 跳扩展候选。</li>
 * </ul>
 */
@RestController
@RequestMapping("/api/v1/callback/learning/memory-relations")
public class LearningMemoryRelationController {

    private final LearningMemoryRelationService service;

    public LearningMemoryRelationController(LearningMemoryRelationService service) {
        this.service = service;
    }

    @PostMapping
    public ApiResponse<MemoryRelationsData> report(
            @RequestBody CallbackMemoryRelationsRequest request) {
        return ApiResponse.ok(service.handleRelations(request));
    }

    @PostMapping("/expand")
    public ApiResponse<MemoryRelationsExpandData> expand(
            @RequestBody CallbackMemoryRelationsExpandRequest request) {
        return ApiResponse.ok(service.expand(request));
    }
}
