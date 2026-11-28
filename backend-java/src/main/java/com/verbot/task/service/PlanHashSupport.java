package com.verbot.task.service;

import com.verbot.task.dto.TaskPlanStep;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;

import tools.jackson.databind.ObjectMapper;

/**
 * 计划 hash 规范化（R-02）。
 *
 * <p><b>唯一口径</b>（与 {@code contracts/ws/events.md} §5.5 一致）：
 * {@code plan_hash = sha256(UTF-8(JSON.stringify(steps)))}，小写十六进制；
 * steps 形如 {@code [{"order":1,"description":"...","tool":"..."}]}，键按
 * order/description/tool 顺序、无多余空白、不转义非 ASCII；{@code tool} 缺失按
 * {@code none}、{@code order} 由调用方先重排为 1..N。</p>
 *
 * <p>Java 侧所有写入点（回调 reportPlan、confirm/edit、PUT plan-steps）都通过本类
 * 从**同一个序列化结果**计算 hash，保证「内容变了 hash 必变、version 与 hash 同源」。</p>
 */
public final class PlanHashSupport {

    /** 无计划时的固定占位（仅用于 canonical 事件 payload，不写入 tasks.plan_hash）。 */
    public static final String EMPTY_PLAN_HASH = "empty";

    private PlanHashSupport() {
    }

    /** SHA-256（UTF-8）→ 小写 hex；null 返回 null。 */
    public static String sha256Hex(String value) {
        if (value == null) {
            return null;
        }
        try {
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            return HexFormat.of().formatHex(digest.digest(value.getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException("SHA-256 摘要不可用", e);
        }
    }

    /**
     * 规范化计划步骤（**唯一口径**，回调/编辑/确认共用）。
     *
     * <p>规则：order 按数组顺序重排 1..N；description 去首尾空白且 1..500 字；
     * tool 去空白、缺省 {@code none}。只有规范化后的列表才允许参与 hash 计算与落库，
     * 避免「Python 省略 tool、Java 序列化成 null」造成同内容不同 hash。</p>
     *
     * @throws IllegalArgumentException 步骤为空、空项或描述不合法（调用方转 40001）
     */
    public static List<TaskPlanStep> canonicalSteps(List<TaskPlanStep> steps) {
        if (steps == null || steps.isEmpty()) {
            throw new IllegalArgumentException("计划步骤不能为空");
        }
        List<TaskPlanStep> normalized = new ArrayList<>(steps.size());
        for (int i = 0; i < steps.size(); i++) {
            TaskPlanStep step = steps.get(i);
            if (step == null) {
                throw new IllegalArgumentException("计划步骤不能为空项");
            }
            String description = step.description() == null ? "" : step.description().trim();
            if (description.isEmpty()) {
                throw new IllegalArgumentException("步骤描述不能为空");
            }
            if (description.length() > 500) {
                throw new IllegalArgumentException("步骤描述不能超过 500 字");
            }
            String tool = step.tool() == null || step.tool().isBlank() ? "none" : step.tool().trim();
            normalized.add(new TaskPlanStep(i + 1, description, tool));
        }
        return normalized;
    }

    /**
     * 按规范序列化并计算计划 hash。
     *
     * <p>调用方必须先 {@link #canonicalSteps(List)}（trim/500 字检查/tool 缺省/order 1..N），
     * 本方法不再做业务校验。序列化失败按内部错误抛出，不返回假 hash。</p>
     */
    public static String hashPlan(List<TaskPlanStep> steps, ObjectMapper objectMapper) {
        if (steps == null) {
            return null;
        }
        try {
            return sha256Hex(objectMapper.writeValueAsString(steps));
        } catch (RuntimeException e) {
            throw new IllegalStateException("计划 hash 计算失败", e);
        }
    }

    /** 计算已序列化 JSON 的 hash（调用方与落库 JSON 必须是同一字符串）。 */
    public static String hashPlanJson(String planJson) {
        return planJson == null ? null : sha256Hex(planJson);
    }

    /** hash 归一化比较：忽略大小写与首尾空白；空值不视为相等。 */
    public static boolean sameHash(String left, String right) {
        if (left == null || right == null) {
            return false;
        }
        String a = left.trim();
        String b = right.trim();
        return !a.isEmpty() && a.equalsIgnoreCase(b);
    }
}