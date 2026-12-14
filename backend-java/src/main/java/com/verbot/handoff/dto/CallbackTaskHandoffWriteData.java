package com.verbot.handoff.dto;

/**
 * 交接契约写入结果（CLC-R1 / H1；契约 {@code CallbackTaskHandoffWriteData}）。
 *
 * <p>幂等命中时 {@code duplicate=true} 且返回已有行，不新增第二行。</p>
 */
public class CallbackTaskHandoffWriteData extends CallbackTaskHandoffData {

    /** true=同 (task_id, run_id, handoff_hash) 已存在，返回已有 id。 */
    private boolean duplicate;

    public boolean isDuplicate() {
        return duplicate;
    }

    public void setDuplicate(boolean duplicate) {
        this.duplicate = duplicate;
    }
}
