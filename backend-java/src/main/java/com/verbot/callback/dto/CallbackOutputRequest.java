package com.verbot.callback.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;

/**
 * 回调产出文件请求体。
 *
 * <p>用途：{@code POST /api/v1/callback/outputs}，Python 生成产出文件时回调，
 * 由 Java 写入 {@code outputs} 表。</p>
 *
 * <p>依据契约：{@code contracts/openapi/java-api.yaml} →
 * {@code components.schemas.CallbackOutputRequest}（文档 9.3 / 第十五节表 24）。</p>
 *
 * <p>命名说明：Java 字段 camelCase，对外 snake_case（{@code file_name} / {@code file_size} 等）。</p>
 *
 * <p>D1-2 lineage（additive）：{@code run_id} / {@code step_order} / {@code source_tool}
 * 均可空；{@code run_id} 非空时服务端校验其属于 {@code task_id}（非法 400、不落行）。
 * 旧 writer 不传三字段时按 NULL 落库（未知来源，不伪造）。</p>
 */
public class CallbackOutputRequest {

    /** 幂等键（可选）：Python 每次回调生成唯一值，Java 侧按它去重——
     * 重复投递同一 request_id 只落库一次（P2/T22，见 doc/电子规划/p2/P2落地设计.md §4.2）。 */
    private String requestId;

    /** 用户 ID。 */
    @NotNull(message = "不能为空")
    private Long userId;

    /** 来源 Agent ID。 */
    @NotNull(message = "不能为空")
    private Long agentId;

    /** 来源任务 ID（可为空）。 */
    private Long taskId;

    /** 文件名。 */
    @NotBlank(message = "不能为空")
    private String fileName;

    /** 文件类型：pdf/word/excel/txt/md/csv/json/image。 */
    @NotBlank(message = "不能为空")
    private String fileType;

    /**
     * 本地存储路径（V2-A2：必须是绝对、常规文件、非 symlink/junction，canonical 后位于
     * 绑定任务 workspace 或 {@code verbot.output.allowed-roots}；task_id 缺失时只允许
     * output 允许根。校验失败 40001/40401，不落行、不快照、不消耗幂等键）。
     */
    @NotBlank(message = "不能为空")
    private String filePath;

    /** 文件大小（字节）。 */
    private Long fileSize;

    /** 来源运行 ID（D1-2 lineage；可空，非空时必须属于 taskId）。 */
    private String runId;

    /** 产生该产物的步骤序号（D1-2 lineage；可空，与 task_steps.step_order 同口径）。 */
    private Integer stepOrder;

    /** 产生该产物的工具（D1-2 lineage；可空，如 file_write / office_docx_write）。 */
    private String sourceTool;

    public Long getUserId() {
        return userId;
    }

    public void setUserId(Long userId) {
        this.userId = userId;
    }

    public Long getAgentId() {
        return agentId;
    }

    public void setAgentId(Long agentId) {
        this.agentId = agentId;
    }

    public Long getTaskId() {
        return taskId;
    }

    public void setTaskId(Long taskId) {
        this.taskId = taskId;
    }

    public String getFileName() {
        return fileName;
    }

    public void setFileName(String fileName) {
        this.fileName = fileName;
    }

    public String getFileType() {
        return fileType;
    }

    public void setFileType(String fileType) {
        this.fileType = fileType;
    }

    public String getFilePath() {
        return filePath;
    }

    public void setFilePath(String filePath) {
        this.filePath = filePath;
    }

    public Long getFileSize() {
        return fileSize;
    }

    public void setFileSize(Long fileSize) {
        this.fileSize = fileSize;
    }

    public String getRequestId() {
        return requestId;
    }

    public void setRequestId(String requestId) {
        this.requestId = requestId;
    }

    public String getRunId() {
        return runId;
    }

    public void setRunId(String runId) {
        this.runId = runId;
    }

    public Integer getStepOrder() {
        return stepOrder;
    }

    public void setStepOrder(Integer stepOrder) {
        this.stepOrder = stepOrder;
    }

    public String getSourceTool() {
        return sourceTool;
    }

    public void setSourceTool(String sourceTool) {
        this.sourceTool = sourceTool;
    }
}