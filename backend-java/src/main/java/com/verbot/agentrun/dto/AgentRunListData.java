package com.verbot.agentrun.dto;

import java.util.List;

/**
 * AgentRun 读模型响应（WB-7 + OpenAPI {@code AgentRunListData}）。
 *
 * <p>{@code runs}：该任务自身 run + 直接子任务 runs，按「自身在前、子任务 task_id 升序、
 * 同任务 attempt_no/id 升序」稳定排序；只含有 {@code run_id} 的行（legacy 无 run 不伪造）。
 * 任务自身与全部子任务都无 run 时为空数组（200 语义，不是 404）。</p>
 */
public class AgentRunListData {

    /** AgentRun 行（只读投影；可能为空数组）。 */
    private List<AgentRunItem> runs;

    public AgentRunListData() {
    }

    public AgentRunListData(List<AgentRunItem> runs) {
        this.runs = runs;
    }

    public List<AgentRunItem> getRuns() {
        return runs;
    }

    public void setRuns(List<AgentRunItem> runs) {
        this.runs = runs;
    }
}