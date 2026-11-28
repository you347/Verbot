package com.verbot.task.service;

import com.verbot.task.dto.TaskPlanStep;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import tools.jackson.databind.ObjectMapper;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * R-02 跨语言 hash 向量（Java 侧）。
 *
 * <p>钉住 Java {@link PlanHashSupport#canonicalSteps(List)} +
 * {@link PlanHashSupport#hashPlan(List, ObjectMapper)} 与 Python 规划器输出的
 * 规范化 JSON 逐字节一致，因此 SHA-256 也一致。向量原文（Python 侧实测）：</p>
 *
 * <pre>
 * [{"order":1,"description":"汇总要点","tool":"none"},
 *  {"order":2,"description":"读取 报告.pdf","tool":"file_read"},
 *  {"order":3,"description":"搜索 Desktop 目录下的 PDF","tool":"none"}]
 * sha256 = c6e6e5b369a909ae5dbfbb2da87ba997789687a79e97371adbc2449b193c07f2
 * </pre>
 *
 * <p>若本用例失败，说明两侧口径漂移（trim / tool 缺省 / 键序 / 非 ASCII 转义），
 * 不允许在单测里「迁就」实际值把期望改掉。</p>
 */
class PlanHashSupportVectorTest {

    /** Python 侧实测：非 ASCII + 空白 + 缺省 order + 空 tool 的混合向量。 */
    private static final String PYTHON_CANONICAL_SHA256 =
            "c6e6e5b369a909ae5dbfbb2da87ba997789687a79e97371adbc2449b193c07f2";

    private final ObjectMapper objectMapper = new ObjectMapper();

    @Test
    @DisplayName("跨语言向量：canonicalSteps 与 Python 规范化结果逐字段一致")
    void canonicalStepsMatchesPythonVector() {
        List<TaskPlanStep> input = List.of(
                new TaskPlanStep(3, "  汇总要点  ", " none "),
                new TaskPlanStep(null, "读取 报告.pdf", "file_read"),
                new TaskPlanStep(9, "  搜索 Desktop 目录下的 PDF  ", ""));

        List<TaskPlanStep> canonical = PlanHashSupport.canonicalSteps(input);

        assertEquals(3, canonical.size(), "步骤数不能变");
        assertStep(canonical.get(0), 1, "汇总要点", "none");
        assertStep(canonical.get(1), 2, "读取 报告.pdf", "file_read");
        assertStep(canonical.get(2), 3, "搜索 Desktop 目录下的 PDF", "none");
    }

    @Test
    @DisplayName("跨语言向量：hashPlan == Python sha256(c6e6...c07f2)")
    void hashPlanMatchesPythonSha256() {
        List<TaskPlanStep> canonical = PlanHashSupport.canonicalSteps(List.of(
                new TaskPlanStep(3, "  汇总要点  ", " none "),
                new TaskPlanStep(null, "读取 报告.pdf", "file_read"),
                new TaskPlanStep(9, "  搜索 Desktop 目录下的 PDF  ", "")));

        String json = objectMapper.writeValueAsString(canonical);
        String hash = PlanHashSupport.hashPlan(canonical, objectMapper);

        // 失败时把 Java 实际序列化原文/摘要带进断言消息，便于直接与 Python 对照。
        System.out.println("[R-02 vector] java json  = " + json);
        System.out.println("[R-02 vector] java hash  = " + hash);
        System.out.println("[R-02 vector] python hash= " + PYTHON_CANONICAL_SHA256);

        assertEquals(PYTHON_CANONICAL_SHA256, hash,
                "Java hash 与 Python 不一致；java json=" + json);
        assertEquals(PlanHashSupport.sha256Hex(json), hash, "hash 必须来自同一份序列化 JSON");
    }

    @Test
    @DisplayName("纯 ASCII 向量：hash 稳定、小写 64 位 hex（不硬编码未知值）")
    void asciiVectorIsStableSha256Hex() {
        List<TaskPlanStep> canonical = PlanHashSupport.canonicalSteps(
                List.of(new TaskPlanStep(1, "read file", "file_read")));

        String json = objectMapper.writeValueAsString(canonical);
        assertEquals("[{\"order\":1,\"description\":\"read file\",\"tool\":\"file_read\"}]", json,
                "纯 ASCII 向量的序列化形态（键序 order/description/tool、无多余空白）");

        String first = PlanHashSupport.hashPlan(canonical, objectMapper);
        String second = PlanHashSupport.hashPlan(canonical, objectMapper);

        assertEquals(first, second, "同一输入两次 hash 必须稳定");
        assertEquals(64, first.length(), "SHA-256 hex 长度必须是 64");
        assertTrue(first.matches("[0-9a-f]{64}"), "必须是小写 hex：" + first);
    }

    private static void assertStep(TaskPlanStep step, int order, String description, String tool) {
        assertEquals(order, step.order(), "order 必须按数组顺序重排 1..N");
        assertEquals(description, step.description(), "description 必须去首尾空白");
        assertEquals(tool, step.tool(), "tool 必须去空白/缺省 none");
    }
}