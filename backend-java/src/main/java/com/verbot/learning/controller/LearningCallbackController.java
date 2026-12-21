package com.verbot.learning.controller;

import com.verbot.common.api.ApiResponse;
import com.verbot.learning.dto.CallbackReflectProposalsRequest;
import com.verbot.learning.dto.LearningFeedbackData;
import com.verbot.learning.dto.LearningFeedbackRequest;
import com.verbot.learning.dto.ReflectProposalsData;
import com.verbot.learning.service.LearningAutonomyProposalService;
import com.verbot.learning.service.LearningFeedbackService;

import jakarta.validation.Valid;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

/**
 * 学习反馈内部回调入口（LA-1）。
 *
 * <p>{@code POST /api/v1/callback/learning/feedback}；路径属于
 * {@code /api/v1/callback/**}，由既有 {@code InternalKeyInterceptor} 校验
 * {@code X-Internal-Key}，不走 Sa-Token。</p>
 */
@RestController
@RequestMapping("/api/v1/callback/learning")
public class LearningCallbackController {

    private final LearningFeedbackService feedbackService;
    private final LearningAutonomyProposalService autonomyProposalService;

    public LearningCallbackController(LearningFeedbackService feedbackService,
                                      LearningAutonomyProposalService autonomyProposalService) {
        this.feedbackService = feedbackService;
        this.autonomyProposalService = autonomyProposalService;
    }

    @PostMapping("/feedback")
    public ApiResponse<LearningFeedbackData> feedback(
            @Valid @RequestBody LearningFeedbackRequest request) {
        return ApiResponse.ok(feedbackService.handleFeedback(request));
    }

    /** LA-14：Reflect next_actions → Autonomy Inbox 待审批提案（默认关闭）。 */
    @PostMapping("/autonomy-proposals")
    public ApiResponse<ReflectProposalsData> autonomyProposals(
            @RequestBody CallbackReflectProposalsRequest request) {
        return ApiResponse.ok(autonomyProposalService.handleProposals(request));
    }
}
