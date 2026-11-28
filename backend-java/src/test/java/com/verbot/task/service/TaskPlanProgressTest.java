package com.verbot.task.service;

import com.verbot.task.dto.response.TaskPlanProgressData;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * R-02 计划 vs 实际对账单测（纯函数，不连 DB）。
 *
 * <p>钉住 V-7：进度按实际状态（done/skipped/failed）计算，extra 不计入计划总数、
 * 也不虚增进度；未知状态归并 pending，不伪造 done。</p>
 */
class TaskPlanProgressTest {

    private Map<String, Object> row(int order, String description, String tool,
                                    String status, Integer evidenceOrder) {
        Map<String, Object> row = new java.util.LinkedHashMap<>();
        row.put("step_order", order);
        row.put("description", description);
        row.put("tool", tool);
        row.put("status", status);
        row.put("evidence_step_order", evidenceOrder);
        return row;
    }

    @Test
    @DisplayName("2 步计划 1 done 1 skipped + 1 extra → total=2 percent=100，extra 不虚增")
    void skippedCountsAsSettledButExtraDoesNotInflate() {
        TaskPlanProgressData data = TaskServiceImpl.buildPlanProgress("run-1", List.of(
                row(1, "搜索", "file_search", "done", 2),
                row(2, "汇总", "none", "skipped", null),
                row(3, "额外读文件", "file_read", "extra", 4)));

        assertEquals("run-1", data.runId());
        assertEquals(2, data.total());
        assertEquals(1, data.done());
        assertEquals(1, data.skipped());
        assertEquals(0, data.failed());
        assertEquals(1, data.extra());
        assertEquals(100, data.percent());
        assertEquals(3, data.steps().size());
        assertEquals("extra", data.steps().get(2).status());
    }

    @Test
    @DisplayName("1 done 1 pending → 50%（不再出现 1/1 100%）")
    void pendingKeepsPercentBelowHundred() {
        TaskPlanProgressData data = TaskServiceImpl.buildPlanProgress("run-1", List.of(
                row(1, "搜索", "file_search", "done", 1),
                row(2, "写报告", "file_write", "pending", null)));

        assertEquals(2, data.total());
        assertEquals(1, data.pending());
        assertEquals(50, data.percent());
    }

    @Test
    @DisplayName("failed 计入 settled（完成闸由 Python 侧另行守卫）；未知状态归并 pending")
    void failedCountsAsSettledAndUnknownStatusIsPending() {
        TaskPlanProgressData data = TaskServiceImpl.buildPlanProgress("run-1", List.of(
                row(1, "第一步", "file_read", "failed", 1),
                row(2, "第二步", "none", "weird-status", null)));

        assertEquals(1, data.failed());
        assertEquals(0, data.done());
        assertEquals(1, data.pending());
        assertEquals(50, data.percent());
        assertEquals("pending", data.steps().get(1).status());
    }

    @Test
    @DisplayName("无行 → null（前端只展示计划，不伪造进度）")
    void emptyRowsReturnsNull() {
        assertNull(TaskServiceImpl.buildPlanProgress("run-1", List.of()));
        assertNull(TaskServiceImpl.buildPlanProgress("run-1", null));
    }

    @Test
    @DisplayName("全部 extra（计划为空）→ total=0 percent=0，不冒充完成")
    void onlyExtraRowsDoNotImplyCompletion() {
        TaskPlanProgressData data = TaskServiceImpl.buildPlanProgress("run-1", List.of(
                row(1, "计划外步骤", "shell_exec", "extra", 1)));

        assertEquals(0, data.total());
        assertEquals(0, data.percent());
        assertEquals(1, data.extra());
        assertTrue(data.steps().stream().allMatch(step -> "extra".equals(step.status())));
    }
}