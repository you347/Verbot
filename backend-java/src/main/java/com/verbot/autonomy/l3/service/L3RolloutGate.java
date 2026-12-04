package com.verbot.autonomy.l3.service;

import com.verbot.autonomy.goal.config.AutonomyProperties;
import com.verbot.autonomy.policy.eval.AutonomyPolicyDecision;

import org.springframework.stereotype.Component;
import org.springframework.util.StringUtils;

import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Map;

/**
 * AA-19：L3 中风险自主执行的灰度闸门（默认关闭）。
 *
 * <p>只拦 evaluator 已判定为 {@code l3_medium_risk_auto} 的 EXECUTE；L2 低风险与
 * 高风险审批路径不变。用户/目标白名单非空时必须命中；工具白名单非空时 payload
 * 携带的工具必须全部命中。任一不满足则调用方降级 PROPOSE，不执行。</p>
 */
@Component
public class L3RolloutGate {

    public static final String REASON_NOT_L3 = "not_l3_medium";
    public static final String REASON_DISABLED = "l3_rollout_disabled";
    public static final String REASON_USER = "l3_user_not_allowed";
    public static final String REASON_GOAL = "l3_goal_not_allowed";
    public static final String REASON_TOOL = "l3_tool_not_allowed";

    private final AutonomyProperties properties;

    public L3RolloutGate(AutonomyProperties properties) {
        this.properties = properties;
    }

    public record Decision(boolean allowed, String reasonCode) {
        static Decision allow(String reason) {
            return new Decision(true, reason);
        }

        static Decision deny(String reason) {
            return new Decision(false, reason);
        }
    }

    public Decision evaluate(long userId, Long goalId, AutonomyPolicyDecision decision,
                             Map<String, Object> payload) {
        if (decision == null || !"l3_medium_risk_auto".equals(decision.reasonCode())) {
            return Decision.allow(REASON_NOT_L3);
        }
        AutonomyProperties.L3 l3 = properties.getL3();
        if (l3 == null || !l3.isEnabled()) {
            return Decision.deny(REASON_DISABLED);
        }
        if (!l3.getAllowedUsers().isEmpty() && !l3.getAllowedUsers().contains(userId)) {
            return Decision.deny(REASON_USER);
        }
        if (goalId != null && !l3.getAllowedGoals().isEmpty()
                && !l3.getAllowedGoals().contains(goalId)) {
            return Decision.deny(REASON_GOAL);
        }
        List<String> allowedTools = l3.getAllowedTools();
        if (!allowedTools.isEmpty()) {
            List<String> eventTools = extractTools(payload);
            if (eventTools.stream().anyMatch(tool -> !allowedTools.contains(tool))) {
                return Decision.deny(REASON_TOOL);
            }
        }
        return Decision.allow("l3_rollout_allowed");
    }

    /** payload 里的工具名（支持 tool/tool_name/tools/tool_names；无工具时返回空）。 */
    static List<String> extractTools(Map<String, Object> payload) {
        List<String> tools = new ArrayList<>();
        if (payload == null) {
            return tools;
        }
        for (String key : List.of("tool", "tool_name")) {
            Object value = payload.get(key);
            if (value instanceof String text && StringUtils.hasText(text)) {
                tools.add(text.trim());
            }
        }
        for (String key : List.of("tools", "tool_names")) {
            Object value = payload.get(key);
            if (value instanceof Collection<?> items) {
                for (Object item : items) {
                    if (item instanceof String text && StringUtils.hasText(text)) {
                        tools.add(text.trim());
                    }
                }
            } else if (value instanceof String text && StringUtils.hasText(text)) {
                for (String part : text.split(",")) {
                    if (StringUtils.hasText(part)) {
                        tools.add(part.trim());
                    }
                }
            }
        }
        return tools;
    }
}